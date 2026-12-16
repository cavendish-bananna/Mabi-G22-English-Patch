"""Point the localized server's SQL logins at the user's own SQL Server.

Rewrites password="..." in DB_XMLServer\\Config.xml and Authenticator\\Config.xml of the new server copy and saves them as
UTF-8 with BOM (the form the localized servers are run with). The password is read from the environment variable
G22_SQL_PASSWORD so it never appears on a command line, and is never written anywhere else.
Usage: python set_sql_password.py <localized server folder>
"""
import os
import re
import sys
from pathlib import Path

FILES = ('DB_XMLServer/Config.xml', 'Authenticator/Config.xml')


def decode(b: bytes) -> str:
    if b[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return b.decode('utf-16')
    return b.decode('utf-8-sig')


def main() -> int:
    server = Path(sys.argv[1])
    pw = os.environ.get('G22_SQL_PASSWORD', '')
    if not pw or '"' in pw or '<' in pw or '&' in pw:
        print('No usable SQL password given (empty, or contains " < &); configuration left unchanged.')
        return 1
    for rel in FILES:
        p = server / rel
        text = decode(p.read_bytes())
        text = re.sub(r'(?i)(password\s*=\s*")[^"]*(")', lambda m: m.group(1) + pw + m.group(2), text)
        text = re.sub(r'(?i)encoding="utf-16"', 'encoding="UTF-8"', text, count=1)
        p.write_bytes(('\ufeff' + text.lstrip('\ufeff')).encode('utf-8'))
        print('updated', rel)
    return 0


if __name__ == '__main__':
    sys.exit(main())
