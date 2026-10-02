"""Fetch the exact ACW helper used by the historical baseline, without vendoring it."""
import hashlib
import urllib.request
from pathlib import Path

REVISION = '2236dc304478a31fe7cc7cc393527375024428db'
URL = f'https://raw.githubusercontent.com/Noelle1831-k/ACW/{REVISION}/source/base_ast.py'
SHA256 = '6dd2cbb7a3d35b9026e68a534bc9ec248ba84a097d9286d27cc7d7003cbfc7be'


def main():
    path = Path(__file__).resolve().parents[1] / '.external/acw/base_ast.py'
    content = path.read_bytes() if path.exists() else urllib.request.urlopen(URL, timeout=60).read()
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError('ACW helper checksum mismatch')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    print(f'ACW helper verified at revision {REVISION}: {path}')
    print('This upstream file is not covered by this project\'s MIT license.')


if __name__ == '__main__':
    main()
