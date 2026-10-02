"""
Fidelity Experiment — AST validity (1.2) only.

Per CCS spec: run on the FULL dataset (no `--samples` cap), skip the output-
equivalence subprocess test. Reports the fraction of watermarked files that
parse cleanly (`ast.parse`) and the embed-error rate.

Usage:
    python experiment_fidelity.py --data data_reranged/D40.json --t 2 --code rs16
"""

import sys, ast, json, argparse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.watermarker_mc import MultiChannelWatermarker
from core.ecc import experiment_key
from core.ast_utils import extract_variables, extend_single_word_variables
from core.channels import normalize_structural, extract_structural_sites


def run(args):
    data_path = Path(args.data)
    wm = MultiChannelWatermarker(t=args.t, msg_chars=args.msg_chars,
                                 bits_per_char=args.bits_per_char,
                                 code=args.code, key=experiment_key(args.curve))

    print('=' * 64)
    print('  Fidelity (AST validity) — full dataset')
    print('=' * 64)
    print(f'  Dataset : {data_path}')
    print(f'  Code    : {args.code}')
    print(f'  t       : {args.t}  (codeword = {wm.n_codeword_bits} bits)')
    print()

    with open(data_path) as f:
        dataset = json.load(f)
    print(f'  Total files in dataset: {len(dataset)}')

    n_total = n_skipped = n_embed_err = n_input_invalid = 0
    n_ast_ok = n_ast_fail = 0

    for i, (file_key, source) in enumerate(dataset.items()):
        if not source:
            n_input_invalid += 1
            continue

        # Reject non-parsing source up-front (don't blame us for upstream junk)
        try:
            ast.parse(source)
        except SyntaxError:
            n_input_invalid += 1
            continue

        # Capacity check
        try:
            norm = normalize_structural(source)
            ext, _ = extend_single_word_variables(norm)
            n_vars = len(extract_variables(ext, embeddable_only=True))
            n_struct = len([s for s in extract_structural_sites(ext)
                            if s.channel in wm.enabled_channels])
            if n_vars * 2 + n_struct < wm.n_codeword_bits:
                n_skipped += 1
                continue
        except Exception:
            n_skipped += 1
            continue

        # Embed
        try:
            wm_src, _ = wm.embed(source, 'gpt4')
        except Exception:
            n_embed_err += 1
            continue

        n_total += 1

        # AST validity of watermarked code
        try:
            ast.parse(wm_src)
            n_ast_ok += 1
        except SyntaxError:
            n_ast_fail += 1

        if (i + 1) % 1000 == 0:
            print(f'  scanned {i+1}/{len(dataset)}  watermarked {n_total}  '
                  f'AST ok {n_ast_ok}/{n_total}', flush=True)

    print()
    print('=' * 64)
    print('  RESULTS')
    print('=' * 64)
    print(f'  Total files in dataset    : {len(dataset)}')
    print(f'  Input parse errors        : {n_input_invalid}')
    print(f'  Skipped (below capacity)  : {n_skipped}')
    print(f'  Embed errors              : {n_embed_err}')
    print(f'  Watermarked successfully  : {n_total}')
    print()
    rate = n_ast_ok / n_total if n_total else 0
    print(f'  AST validity (watermarked code parses):')
    print(f'      {n_ast_ok}/{n_total} = {rate:.4%}  (fail: {n_ast_fail})')

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = {
        'config': vars(args),
        'dataset_size': len(dataset),
        'input_invalid': n_input_invalid,
        'capacity_skipped': n_skipped,
        'embed_errors': n_embed_err,
        'watermarked': n_total,
        'ast_validity': {
            'ok': n_ast_ok,
            'fail': n_ast_fail,
            'rate': rate,
        },
    }
    prefix = args.prefix or f'fidelity_{args.code}_t{args.t}_{data_path.stem}'
    out_path = out_dir / f'{prefix}.json'
    out_path.write_text(json.dumps(results, indent=2))
    print()
    print(f'  Saved → {out_path}')


def main():
    p = argparse.ArgumentParser(
        description='Fidelity (AST validity only) on full dataset',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument('--data',    default='data/D40.json')
    p.add_argument('--curve', choices=['legacy', 'secp256k1'], default='legacy')
    p.add_argument('--t',       type=int, default=2)
    p.add_argument('--code',    choices=['compact', 'rs16'], default='rs16')
    p.add_argument('--out',     default='run_outputs/fidelity')
    p.add_argument('--prefix',  default=None)
    p.add_argument('--msg-chars',     type=int, default=4)
    p.add_argument('--bits-per-char', type=int, default=6)
    args = p.parse_args()
    run(args)


if __name__ == '__main__':
    main()
