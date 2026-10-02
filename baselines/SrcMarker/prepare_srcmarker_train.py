"""Materialize the frozen SrcMarker training inputs without network access."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out-dir', type=Path, default=Path('run_outputs/srcmarker_data'))
    args = parser.parse_args()
    provenance = json.loads((ROOT / 'artifacts/srcmarker_v3/training_provenance.json').read_text())
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for split in ('train', 'val'):
        path = ROOT / f'artifacts/srcmarker_v3/{split}.json.gz'
        raw = path.read_bytes()
        expected = provenance['splits'][split]
        if hashlib.sha256(raw).hexdigest() != expected['snapshot_sha256']:
            raise ValueError(f'Frozen {split} snapshot checksum mismatch')
        data = json.loads(gzip.decompress(raw))
        if len(data) != expected['selected_records']:
            raise ValueError(f'Frozen {split} row count mismatch')
        output = args.out_dir / f'srcmarker_{split}.json'
        if output.exists():
            raise FileExistsError(f'Refusing to overwrite {output}')
        output.write_text(json.dumps(data, ensure_ascii=False) + '\n')
        print(f'{split}: {len(data)} frozen examples -> {output}')


if __name__ == '__main__':
    main()
