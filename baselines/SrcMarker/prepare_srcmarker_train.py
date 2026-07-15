"""
Prepare SrcMarker-Py training data from CodeSearchNet Python.

Downloads the Python split of CodeSearchNet from HuggingFace, filters for
parseable Python with sufficient structural sites for the 4-bit slot config
(COMPARE_DIR + AUG_ASSIGN + naming), and writes:
    data/srcmarker_train.json   — 90% split (≤ MAX_TRAIN samples)
    data/srcmarker_val.json     — 10% split (≤ MAX_VAL samples)

These files are SEPARATE from data_reranged/*.json and data/*.json
(evaluation datasets are never mixed into training).

Usage:
    python3 prepare_srcmarker_train.py
    python3 prepare_srcmarker_train.py --max_train 150000 --min_sites 1
"""
import argparse, ast, json, random, sys
from pathlib import Path

# Resolve repo root (../.. from baselines/SrcMarker/) so core/ is importable
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT))
from core.channels import extract_structural_sites, ChannelType

TRAIN_JSON = Path('data/srcmarker_train.json')
VAL_JSON   = Path('data/srcmarker_val.json')

# Slots used by 4-bit config (srcmarker slot_config(4))
USED_CHANNELS = {ChannelType.COMPARE_DIR, ChannelType.AUG_ASSIGN}


def has_capacity(src: str, min_sites: int) -> bool:
    """Return True if src has ≥ min_sites in the two structural slots used."""
    try:
        sites = extract_structural_sites(src)
        n = sum(1 for s in sites if s.channel in USED_CHANNELS)
        return n >= min_sites
    except Exception:
        return False


def extract_code_field(row: dict) -> str:
    """Try multiple HuggingFace field names for the raw code."""
    for field in ('whole_func_string', 'func_code_string', 'code',
                  'original_string', 'content'):
        v = row.get(field, '')
        if v and isinstance(v, str) and len(v) > 20:
            return v
    return ''


def parseable(src: str) -> bool:
    try:
        ast.parse(src)
        return True
    except Exception:
        return False


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--max_train', type=int, default=120000)
    p.add_argument('--max_val',   type=int, default=10000)
    p.add_argument('--min_sites', type=int, default=1,
                   help='min COMPARE_DIR+AUG_ASSIGN sites per file')
    p.add_argument('--seed',      type=int, default=42)
    p.add_argument('--hf_dataset', default='sentence-transformers/codesearchnet',
                   help='HuggingFace dataset id')
    p.add_argument('--hf_lang',    default='python')
    args = p.parse_args()

    Path('data').mkdir(exist_ok=True)

    print(f'Downloading {args.hf_dataset} ({args.hf_lang})…', flush=True)
    from datasets import load_dataset
    # sentence-transformers/codesearchnet has config names like "python"
    try:
        ds = load_dataset(args.hf_dataset, args.hf_lang,
                          split='train', trust_remote_code=True)
    except Exception:
        # Fall back: no language config
        ds = load_dataset(args.hf_dataset, split='train', trust_remote_code=True)
    print(f'  raw rows: {len(ds):,}', flush=True)

    # Shuffle deterministically
    random.seed(args.seed)
    indices = list(range(len(ds)))
    random.shuffle(indices)

    accepted: list[str] = []
    n_tried = 0
    need = args.max_train + args.max_val

    print('Filtering (parseable + structural capacity)…', flush=True)
    for idx in indices:
        row = ds[idx]
        src = extract_code_field(row)
        if not src:
            continue
        n_tried += 1
        if not parseable(src):
            continue
        if not has_capacity(src, args.min_sites):
            continue
        accepted.append(src)
        if len(accepted) % 5000 == 0:
            print(f'  {len(accepted):,} accepted / {n_tried:,} tried', flush=True)
        if len(accepted) >= need:
            break

    print(f'\nAccepted {len(accepted):,} / {n_tried:,} tried', flush=True)
    if len(accepted) < 1000:
        print('WARNING: very few samples — check HF field names or increase --min_sites 0')

    random.shuffle(accepted)
    val_size   = min(args.max_val, len(accepted) // 10)
    train_size = min(args.max_train, len(accepted) - val_size)

    train_srcs = accepted[:train_size]
    val_srcs   = accepted[train_size:train_size + val_size]

    # Save as {str(i): code} dicts — same format as data_reranged/*.json
    train_dict = {str(i): s for i, s in enumerate(train_srcs)}
    val_dict   = {str(i): s for i, s in enumerate(val_srcs)}

    TRAIN_JSON.write_text(json.dumps(train_dict, ensure_ascii=False))
    VAL_JSON.write_text(json.dumps(val_dict, ensure_ascii=False))
    print(f'Saved: {TRAIN_JSON}  ({len(train_dict):,} files)')
    print(f'Saved: {VAL_JSON}   ({len(val_dict):,} files)')


if __name__ == '__main__':
    main()
