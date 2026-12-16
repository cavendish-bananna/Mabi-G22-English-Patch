"""Create a localized copy of the original Chinese Mabinogi G22 client and server.

Reads your original client/server folders (never modifies them), copies them to a new folder and applies the
localization payload there.  Everything the payload changes is verified with SHA-256.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pkgcore  # noqa: E402

REPORT = 'G22-localization-install.json'


class Fail(Exception):
    pass


def log(msg: str):
    print(time.strftime('%H:%M:%S ') + msg, flush=True)


def bytes_h(n: int) -> str:
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return '%.1f %s' % (n, unit)
        n /= 1024


class Installer:
    def __init__(self, a):
        self.client = Path(a.client)
        self.server = Path(a.server)
        self.out = Path(a.out)
        self.payload = Path(a.payload)
        self.overlay = Path(a.overlay) if a.overlay else None
        self.threads = a.threads
        self.skip_hash = a.fast
        self.resume = a.resume
        raw = pkgcore.zstd.ZstdDecompressor().decompress((self.payload / 'manifest.json.zst').read_bytes(), max_output_size=1 << 31)
        self.m = json.loads(raw)
        self.ops = {o['path']: o for o in self.m['ops']}
        self.blobs = pkgcore.BlobReader(self.payload)
        self.warnings: list[str] = []

    # ---- locations
    def src(self, path: str) -> Path:
        top, rest = path.split('/', 1)
        return (self.client if top == 'Mabinogi' else self.server) / rest.replace('/', os.sep)

    def dst(self, path: str) -> Path:
        return self.out.joinpath(*path.split('/'))

    # ---- checks
    def preflight(self):
        log('Checking your original files ...')
        if not (self.client / 'Client.exe').is_file():
            raise Fail('Client folder does not contain Client.exe: %s' % self.client)
        if not (self.server / 'GameServer64_ch1').is_dir():
            raise Fail('Server folder does not contain GameServer64_ch1: %s' % self.server)
        for p, want in self.m['anchors'].items():
            f = self.src(p)
            if not f.is_file():
                raise Fail('Missing original file: %s' % f)
            got = pkgcore.sha256_file(f)
            if got != want:
                raise Fail('%s is not the expected original (sha256 %s...). This patch was made for the unmodified leaked G22 client/server.' % (p, got[:12]))
        # one directory walk (os.scandir returns sizes without a stat call per file; far faster than per-file checks)
        self.sizes = {}
        need = 0
        for top, root in (('Mabinogi', self.client), ('server', self.server)):
            stack = [(str(root), top)]
            while stack:
                d, rel = stack.pop()
                with os.scandir(d) as it:
                    for e in it:
                        if e.is_dir(follow_symlinks=False):
                            stack.append((e.path, rel + '/' + e.name))
                        else:
                            sz = e.stat().st_size
                            self.sizes[rel + '/' + e.name] = sz
                            need += sz
        need += 3 << 30
        longest = max(max(map(len, self.sizes)), max(map(len, self.ops)))
        room = 259 - 1 - longest
        if len(os.path.abspath(str(self.out))) > room:
            raise Fail('The output folder path is too long for Windows: use one of at most %d characters, such as C:\\MabiG22.' % room)
        missing = [p for p, o in self.ops.items() if o['op'] in ('delta', 'pack', 'edit') and p not in self.sizes]
        if missing:
            raise Fail('%d files the patch needs are missing from your originals, e.g. %s' % (len(missing), missing[:3]))
        wrong = [p for p, o in self.ops.items() if o['op'] in ('delta', 'pack') and self.sizes[p] != o['base_size']]
        if wrong:
            raise Fail('%d original files have an unexpected size (modified or different version), e.g. %s' % (len(wrong), wrong[:3]))
        free = shutil.disk_usage(self.out.anchor or '.').free
        log('Originals: %s; free space on target drive: %s' % (bytes_h(need), bytes_h(free)))
        if free < need:
            raise Fail('Not enough free disk space on %s: need about %s' % (self.out.anchor, bytes_h(need)))

    # ---- copy
    def copy_tree(self):
        log('Copying original files to %s (this takes a while) ...' % self.out)
        jobs = []
        for top, root in (('Mabinogi', self.client), ('server', self.server)):
            for dp, dn, fn in os.walk(root):
                rel_dir = Path(dp).relative_to(root)
                for f in fn:
                    rel = '/'.join((top,) + rel_dir.parts + (f,))
                    op = self.ops.get(rel)
                    if op and op['op'] in ('delta', 'pack', 'omit', 'edit') or (op and op['op'] == 'new' and op.get('replace')):
                        continue
                    jobs.append((Path(dp) / f, self.dst(rel)))
        total = sum(1 for _ in jobs)
        done = [0]

        def cp(job):
            s, d = job
            d.parent.mkdir(parents=True, exist_ok=True)
            if self.resume and d.is_file() and d.stat().st_size == s.stat().st_size:
                done[0] += 1
                return
            shutil.copyfile(s, d)
            done[0] += 1
            if done[0] % 5000 == 0:
                log('  copied %d / %d files' % (done[0], total))

        with ThreadPoolExecutor(self.threads) as ex:
            list(ex.map(cp, jobs))
        log('Copied %d files.' % total)

    # ---- apply
    def check(self, path: str, data: bytes, op: dict):
        if not self.skip_hash and pkgcore.sha256_bytes(data) != op['sha256']:
            raise Fail('Verification failed for %s' % path)

    def apply_one(self, op: dict):
        kind, path = op['op'], op['path']
        d = self.dst(path)
        d.parent.mkdir(parents=True, exist_ok=True)
        if kind == 'new':
            data = pkgcore.unpack_blob(self.blobs.read(op['blob']), op['blob'])
            self.check(path, data, op)
            d.write_bytes(data)
        elif kind == 'delta':
            base = self.src(path).read_bytes()
            data = pkgcore.unpack_blob(self.blobs.read(op['blob']), op['blob'], base)
            self.check(path, data, op)
            d.write_bytes(data)
        elif kind == 'edit':
            base = self.src(path).read_bytes()
            data, notes = pkgcore.apply_text_edits(base, op['edits'], op['encoding'])
            for n in notes:
                self.warnings.append('%s: %s (your file differs from the original; edit skipped)' % (path, n))
            d.write_bytes(data)
        elif kind == 'pack':
            src = self.src(path)
            idx = pkgcore.PackIndex(src)
            header = pkgcore.unpack_blob(self.blobs.read(op['header']), op['header'])
            h = __import__('hashlib').sha256()
            with open(src, 'rb') as sf, open(d, 'wb') as df:
                def put(b):
                    h.update(b)
                    df.write(b)
                put(header)
                sf.seek(idx.data_start)
                left = idx.data_size
                while left:
                    b = sf.read(min(pkgcore.CHUNK, left))
                    if not b:
                        raise Fail('Original pack is shorter than expected: %s' % path)
                    put(b)
                    left -= len(b)
                for ref in op['appended']:
                    put(pkgcore.unpack_blob(self.blobs.read(ref), ref))
            if not self.skip_hash and h.hexdigest() != op['sha256']:
                raise Fail('Verification failed for %s' % path)

    def apply_all(self):
        order = [o for o in self.m['ops'] if o['op'] in ('new', 'delta', 'edit')]
        packs = [o for o in self.m['ops'] if o['op'] == 'pack']
        log('Applying %d file patches ...' % len(order))
        done = [0]

        def run(op):
            self.apply_one(op)
            done[0] += 1
            if done[0] % 5000 == 0:
                log('  patched %d / %d' % (done[0], len(order)))

        with ThreadPoolExecutor(self.threads) as ex:
            list(ex.map(run, order))
        for op in packs:
            log('Rebuilding %s ...' % op['path'])
            self.apply_one(op)

    # ---- overlay
    def install_overlay(self):
        if not self.overlay or not self.overlay.is_dir():
            return
        log('Installing launcher, hooks and runtime ...')
        for dp, dn, fn in os.walk(self.overlay):
            rel = Path(dp).relative_to(self.overlay)
            for f in fn:
                d = self.out / rel / f
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(Path(dp) / f, d)

    def run(self):
        t0 = time.time()
        self.out.mkdir(parents=True, exist_ok=True)
        if any(self.out.iterdir()) and not self.resume:
            raise Fail('Output folder is not empty: %s (use --resume to continue an interrupted run)' % self.out)
        self.preflight()
        self.copy_tree()
        self.apply_all()
        self.install_overlay()
        report = {'built': self.m.get('built'), 'finished': time.strftime('%Y-%m-%d %H:%M:%S'), 'seconds': round(time.time() - t0),
                  'client_source': str(self.client), 'server_source': str(self.server), 'warnings': self.warnings,
                  'ops': len(self.m['ops'])}
        (self.out / REPORT).write_text(json.dumps(report, indent=1), encoding='utf-8')
        log('Done in %d s. %d warnings.' % (time.time() - t0, len(self.warnings)))
        for w in self.warnings[:20]:
            log('  warning: ' + w)
        return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--client', required=True, help='original Chinese client folder (contains Client.exe)')
    ap.add_argument('--server', required=True, help='original Chinese server folder (contains GameServer64_ch1)')
    ap.add_argument('--out', required=True, help='new folder that will hold the localized client + server (must be empty)')
    ap.add_argument('--payload', default=str(HERE.parent / 'payload'))
    ap.add_argument('--overlay', default=str(HERE.parent / 'overlay'))
    ap.add_argument('--threads', type=int, default=4)
    ap.add_argument('--resume', action='store_true', help='continue an interrupted run in a non-empty output folder (already copied files are kept)')
    ap.add_argument('--fast', action='store_true', help='skip SHA-256 verification of produced files')
    a = ap.parse_args(argv)
    try:
        return Installer(a).run()
    except Fail as e:
        log('STOPPED: ' + str(e))
        return 2
    except OSError as e:
        log('STOPPED: could not read or write %s (%s).' % (getattr(e, 'filename', None) or 'a file', e))
        log('If Windows Security / antivirus quarantined or blocked a game file (for example GameServer(x64).exe is commonly')
        log('flagged in the original leak), add an exclusion for your original server folder and the output folder, restore the')
        log('file, and run the patcher again. Nothing in your original folders was changed.')
        return 3
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == '__main__':
    sys.exit(main())
