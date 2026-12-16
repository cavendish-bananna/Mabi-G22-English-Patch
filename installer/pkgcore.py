"""Shared routines for the G22 localization patch package (builder and installer).

The package stores no original game data: every file is either brand new text/art
derived work, a zstd delta that is only meaningful against the user's own original
file, a pack-rebuild recipe, or a small exact text edit.
"""
from __future__ import annotations

import threading
import hashlib
import json
import os
import struct
import zlib
from pathlib import Path

try:
    import zstandard as zstd
except ImportError:  # the installer ships its own runtime that has it
    zstd = None

CHUNK = 8 << 20
FORMAT = 1


# --------------------------------------------------------------------------- hashing
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path, chunk: int = CHUNK) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# --------------------------------------------------------------------------- blob shards
class BlobWriter:
    """Append-only blob storage split into shards; identical blobs are stored once."""

    def __init__(self, outdir, shard_limit: int = 900 << 20):
        self.outdir = Path(outdir)
        self.outdir.mkdir(parents=True, exist_ok=True)
        self.limit = shard_limit
        self.index = 0
        self.fh = None
        self.size = 0
        self.seen: dict[str, dict] = {}
        self.total = 0
        self.lock = threading.Lock()

    def _open(self):
        if self.fh is None or self.size >= self.limit:
            if self.fh:
                self.fh.close()
            self.fh = open(self.outdir / f'blobs-{self.index:03d}.bin', 'wb')
            self.index += 1
            self.size = 0

    def add(self, data: bytes, extra: dict | None = None) -> dict:
        key = hashlib.sha256(data).hexdigest() + str(sorted((extra or {}).items()))
        with self.lock:  # builder threads share one append-only file: offset and write must be atomic
            if key in self.seen:
                return self.seen[key]
            self._open()
            ref = {'s': self.index - 1, 'o': self.size, 'n': len(data)}
            if extra:
                ref.update(extra)
            self.fh.write(data)
            self.size += len(data)
            self.total += len(data)
            self.seen[key] = ref
            return ref

    def close(self):
        if self.fh:
            self.fh.close()
            self.fh = None


class BlobReader:
    def __init__(self, indir):
        self.indir = Path(indir)
        self.files: dict[int, object] = {}
        self.lock = threading.Lock()

    def read(self, ref: dict) -> bytes:
      with self.lock:  # one shared file handle: seek+read must be atomic across worker threads
        f = self.files.get(ref['s'])
        if f is None:
            f = open(self.indir / f"blobs-{ref['s']:03d}.bin", 'rb')
            self.files[ref['s']] = f
        f.seek(ref['o'])
        data = f.read(ref['n'])
        if len(data) != ref['n']:
            raise IOError('payload shard is truncated: ' + str(ref))
        return data

    def close(self):
        for f in self.files.values():
            f.close()
        self.files = {}


# --------------------------------------------------------------------------- zstd helpers
def _window_log(*sizes: int) -> int:
    return max(10, min(31, max(max(sizes).bit_length(), 10)))


def pack_literal(data: bytes, level: int = 19) -> tuple[bytes, dict]:
    """Compress a stand-alone blob; keep raw when compression does not help."""
    if len(data) < 64:
        return data, {'c': 'raw', 'u': len(data)}
    comp = zstd.ZstdCompressor(level=level).compress(data)
    if len(comp) >= len(data):
        return data, {'c': 'raw', 'u': len(data)}
    return comp, {'c': 'z', 'u': len(data)}


def pack_delta(base: bytes, target: bytes, level: int | None = None) -> tuple[bytes, dict]:
    wl = _window_log(len(base), len(target))
    if level is None:
        level = 22 if len(base) + len(target) < (96 << 20) else 17
    d = zstd.ZstdCompressionDict(base, dict_type=zstd.DICT_TYPE_RAWCONTENT)
    params = zstd.ZstdCompressionParameters.from_level(level, window_log=wl, enable_ldm=True, ldm_hash_log=20)
    comp = zstd.ZstdCompressor(compression_params=params, dict_data=d).compress(target)
    return comp, {'c': 'd', 'u': len(target), 'w': wl}


def unpack_blob(blob: bytes, ref: dict, base: bytes | None = None) -> bytes:
    codec = ref['c']
    if codec == 'raw':
        return blob
    if codec == 'z':
        return zstd.ZstdDecompressor().decompress(blob, max_output_size=ref['u'])
    if codec == 'd':
        if base is None:
            raise ValueError('delta blob without its base file')
        d = zstd.ZstdCompressionDict(base, dict_type=zstd.DICT_TYPE_RAWCONTENT)
        return zstd.ZstdDecompressor(dict_data=d, max_window_size=1 << 31).decompress(blob, max_output_size=ref['u'])
    raise ValueError('unknown codec ' + codec)


# --------------------------------------------------------------------------- pack format
# PACK header (512) | list header (32: count, list_size, blank, data_size, 16 spare) | list | blank | data.
# A list entry is: type byte [u32 length when type == 5] name[L] six u32 (seed, 0, offset, csz, dsz, comp)
# and 40 trailing bytes.  Member payloads are zlib data XOR-ed with a keystream seeded by the entry; they
# do not depend on their position, so members can be appended without touching the others.
class PackIndex:
    def __init__(self, path):
        self.path = str(path)
        with open(path, 'rb') as f:
            self.header = f.read(512)
            lh = f.read(32)
            if self.header[:4] != b'PACK':
                raise ValueError('not a PACK file: ' + str(path))
            self.lh = lh
            self.count, self.list_size, self.blank, self.data_size = struct.unpack('<4I', lh[:16])
            self.list_bytes = f.read(self.list_size)
        self.data_start = 512 + 32 + self.list_size + self.blank
        self.entries = []
        lst = self.list_bytes
        p = 0
        for _ in range(self.count):
            start = p
            t = lst[p]
            p += 1
            if t <= 3:
                L = (t + 1) * 16 - 1
            elif t == 4:
                L = 95
            elif t == 5:
                L = struct.unpack('<I', lst[p:p + 4])[0]
                p += 4
            else:
                raise ValueError('unknown pack entry type %d' % t)
            name = lst[p:p + L].split(b'\0')[0].decode('utf-8', 'replace')
            p += L
            off_pos = p + 8
            seed, zero, off, csz, dsz, comp = struct.unpack('<6I', lst[p:p + 24])
            p += 24 + 40
            self.entries.append({'name': name, 'start': start, 'end': p, 'off_pos': off_pos,
                                 'seed': seed, 'off': off, 'csz': csz, 'dsz': dsz, 'comp': comp})
        if p != len(lst):
            raise ValueError('pack list has %d trailing bytes' % (len(lst) - p))
        self.by_name = {e['name']: e for e in self.entries}

    def raw(self, fh, entry) -> bytes:
        fh.seek(self.data_start + entry['off'])
        return fh.read(entry['csz'])


def build_pack_plan(orig: PackIndex, cur: PackIndex, orig_fh, cur_fh, replace: dict | None = None):
    """Describe how to turn the original pack into the target pack.

    Members whose bytes are unchanged keep their original location.  Changed or new members are appended
    after the original data region.  replace maps member name -> (raw_bytes, dsz, comp) for members whose
    current content was altered (for example to strip a gameplay edit).
    Returns (header_bytes, appended_blobs, stats).
    """
    replace = replace or {}
    appended: list[bytes] = []
    new_list = bytearray()
    cursor = orig.data_size
    changed = 0
    for e in cur.entries:
        ent = bytearray(cur.list_bytes[e['start']:e['end']])
        o = orig.by_name.get(e['name'])
        if e['name'] in replace:
            raw, dsz, comp = replace[e['name']]
            same = False
            struct.pack_into('<I', ent, e['off_pos'] - e['start'] + 4, len(raw))      # csz
            struct.pack_into('<I', ent, e['off_pos'] - e['start'] + 8, dsz)
            struct.pack_into('<I', ent, e['off_pos'] - e['start'] + 12, comp)
        else:
            raw = None
            same = False
            if o is not None and (o['seed'], o['csz'], o['dsz'], o['comp']) == (e['seed'], e['csz'], e['dsz'], e['comp']):
                same = orig.raw(orig_fh, o) == cur.raw(cur_fh, e)
        if same:
            struct.pack_into('<I', ent, e['off_pos'] - e['start'], o['off'])
        else:
            if raw is None:
                raw = cur.raw(cur_fh, e)
            struct.pack_into('<I', ent, e['off_pos'] - e['start'], cursor)
            appended.append(raw)
            cursor += len(raw)
            changed += 1
        new_list += ent
    lh = bytearray(cur.lh)
    struct.pack_into('<4I', lh, 0, len(cur.entries), len(new_list), cur.blank, cursor)
    header = bytes(cur.header) + bytes(lh) + bytes(new_list) + b'\0' * cur.blank
    return header, appended, {'members': len(cur.entries), 'appended': changed, 'data_size': cursor}


def write_pack(orig_path, header: bytes, orig_index: PackIndex, appended_iter, out_path):
    """Create the target pack from the original file, the new header/list and the appended members."""
    with open(orig_path, 'rb') as src, open(out_path, 'wb') as dst:
        dst.write(header)
        src.seek(orig_index.data_start)
        left = orig_index.data_size
        while left:
            b = src.read(min(CHUNK, left))
            if not b:
                raise IOError('original pack is shorter than its header claims')
            dst.write(b)
            left -= len(b)
        for blob in appended_iter:
            dst.write(blob)


# --------------------------------------------------------------------------- exact text edits
def apply_text_edits(data: bytes, edits: list[dict], encoding: str) -> tuple[bytes, list[str]]:
    """Exact, idempotent byte-string edits.  An edit whose result is already present is skipped."""
    notes = []
    for e in edits:
        if e.get('skip_if') is not None and e['skip_if'].encode(encoding) in data:
            continue
        find = e['find'].encode(encoding)
        rep = e['replace'].encode(encoding)
        if e.get('append'):
            if rep in data:
                continue
            data = data + rep
        elif find in data:
            data = data.replace(find, rep, 1)
        elif rep in data:
            continue
        else:
            notes.append('edit not applicable: ' + e['find'][:60])
    return data, notes
