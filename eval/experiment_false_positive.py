"""
False Positive Rate Experiment (Experiments 2.4 and 4.2.2)

2.4  — Run detection on non-watermarked programs with the correct key.
       Expect ~0% detection (false positive rate).

4.2.2 — Also test wrong-key detection: embed with K1, detect with K2.
        Expect ~0% detection.

Usage:
    python experiment_false_positive.py --data data/t8.json --samples 1000 --t 8
"""

import sys, json, argparse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.watermarker_mc import MultiChannelWatermarker
from core.ecc import experiment_key
from core.ast_utils import extract_variables, extend_single_word_variables
from core.channels import normalize_structural, extract_structural_sites


def run(args):
    data_path = Path(args.data)
    t = args.t
    samples = args.samples

    wm = MultiChannelWatermarker(t=t, msg_chars=args.msg_chars,
                                 bits_per_char=args.bits_per_char,
                                 code=args.code, key=experiment_key(args.curve))

    # A second key for wrong-key test
    wrong_key = experiment_key(args.curve, args.wrong_key_seed)
    wm_wrong = MultiChannelWatermarker(t=t, msg_chars=args.msg_chars,
                                       bits_per_char=args.bits_per_char,
                                       code=args.code,
                                       key=wrong_key)

    print('=' * 64)
    print('  False Positive Rate Experiment')
    print('=' * 64)
    print(f'  Dataset  : {data_path}')
    print(f'  t        : {t}')
    print(f'  Samples  : {samples}')
    print(f'  Wrong key seed: {args.wrong_key_seed}')
    print()

    with open(data_path) as f:
        dataset = json.load(f)

    # Counters
    fp_plain   = 0   # detect on plain (non-watermarked) code
    fp_wrongkey = 0  # detect watermarked code with wrong key
    n_plain = n_wrongkey = 0
    n_skipped = 0

    for file_key, source in dataset.items():
        if n_plain >= samples:
            break
        if not source:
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

        # Try embed first — skip file entirely if it fails
        try:
            wm_src, _ = wm.embed(source, 'gpt4')
        except Exception:
            n_skipped += 1
            continue

        # 2.4: Detect on plain (non-watermarked) source
        # False positive = detector incorrectly claims 'gpt4' watermark is present
        try:
            r = wm.detect(source)
            if r.success and r.recovered_name == 'gpt4':
                fp_plain += 1
            n_plain += 1
        except Exception:
            pass

        # 4.2.2: Embed with correct key, detect with wrong key
        # False positive = wrong key incorrectly recovers the watermark
        try:
            r_wrong = wm_wrong.detect(wm_src)
            if r_wrong.success and r_wrong.recovered_name == 'gpt4':
                fp_wrongkey += 1
            n_wrongkey += 1
        except Exception:
            pass

        if n_plain % 100 == 0 and n_plain > 0:
            print(f'  [{n_plain}/{samples}] plain FP={fp_plain}  wrong-key FP={fp_wrongkey}',
                  flush=True)

    print()
    print('=' * 64)
    print('  RESULTS')
    print('=' * 64)
    print(f'  Skipped (capacity, preprocessing, or embedding): {n_skipped}')
    print()
    print(f'  2.4  Plain code detection (false positive rate):')
    if not n_plain or not n_wrongkey:
        raise ValueError('No eligible examples completed detection')
    print(f'       {fp_plain}/{n_plain} = {fp_plain/n_plain:.4%}')
    print()
    print(f'  4.2.2 Wrong-key detection:')
    print(f'       {fp_wrongkey}/{n_wrongkey} = {fp_wrongkey/n_wrongkey:.4%}')

    # Save results
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = {
        'config': vars(args),
        'n_skipped': n_skipped,
        'false_positive_plain': {
            'n': n_plain,
            'fp': fp_plain,
            'rate': fp_plain / n_plain if n_plain else 0,
        },
        'false_positive_wrong_key': {
            'n': n_wrongkey,
            'fp': fp_wrongkey,
            'rate': fp_wrongkey / n_wrongkey if n_wrongkey else 0,
        },
    }
    prefix = args.prefix or f'fpr_{args.code}_t{t}_{data_path.stem}'
    out_path = out_dir / f'{prefix}.json'
    out_path.write_text(json.dumps(results, indent=2))
    print()
    print(f'  Saved → {out_path}')


def main():
    parser = argparse.ArgumentParser(
        description='False positive rate experiment (2.4 + 4.2.2)',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument('--data',    default='data/D40.json')
    parser.add_argument('--curve', choices=['legacy', 'secp256k1'], default='legacy')
    parser.add_argument('--t',       type=int, default=2)
    parser.add_argument('--code',    choices=['compact', 'rs16'], default='rs16')
    parser.add_argument('--samples', type=int, default=10**9,
                        help='Cap on samples (default: process whole dataset)')
    parser.add_argument('--out',     default='run_outputs/fpr')
    parser.add_argument('--prefix',  default=None)
    parser.add_argument('--msg-chars',     type=int, default=4)
    parser.add_argument('--bits-per-char', type=int, default=6)
    parser.add_argument('--wrong-key-seed', type=int, default=999,
                        help='Seed for the wrong key (must differ from default key)')
    args = parser.parse_args()
    run(args)


if __name__ == '__main__':
    main()
