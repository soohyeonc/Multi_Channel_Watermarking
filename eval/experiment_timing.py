"""Timing experiment — embed/detect ms across (code, t, dataset) configs."""
import sys, json, time, statistics, argparse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.ecc import experiment_key

from core.watermarker_mc import MultiChannelWatermarker
from core.ast_utils import extract_variables, extend_single_word_variables
from core.channels import normalize_structural, extract_structural_sites


def measure(data_path: Path, t: int, code: str, samples: int, curve: str = 'legacy') -> dict:
    wm = MultiChannelWatermarker(t=t, code=code, key=experiment_key(curve))
    with open(data_path) as f:
        data = json.load(f)

    embed_t, detect_t = [], []
    n_skip = n_errors = 0
    for src in data.values():
        if len(embed_t) >= samples:
            break
        if not src:
            continue
        try:
            norm = normalize_structural(src)
            ext, _ = extend_single_word_variables(norm)
            n_vars = len(extract_variables(ext, embeddable_only=True))
            n_struct = len([s for s in extract_structural_sites(ext)
                            if s.channel in wm.enabled_channels])
            if n_vars * 2 + n_struct < wm.n_codeword_bits:
                n_skip += 1
                continue
        except Exception:
            n_skip += 1
            continue

        try:
            t0 = time.perf_counter()
            wm_src, _ = wm.embed(src, 'gpt4')
            elapsed_embed = (time.perf_counter() - t0) * 1000

            t0 = time.perf_counter()
            wm.detect(wm_src)
            elapsed_detect = (time.perf_counter() - t0) * 1000
            embed_t.append(elapsed_embed)
            detect_t.append(elapsed_detect)
        except Exception:
            n_errors += 1

    return {
        'dataset': str(data_path), 'code': code, 't': t, 'curve': curve,
        'n': len(embed_t), 'n_skipped': n_skip, 'n_errors': n_errors,
        'embed_ms':  {'mean': round(statistics.mean(embed_t), 2) if embed_t else 0,
                      'std':  round(statistics.stdev(embed_t), 2) if len(embed_t) > 1 else 0,
                      'p50':  round(statistics.median(embed_t), 2) if embed_t else 0},
        'detect_ms': {'mean': round(statistics.mean(detect_t), 2) if detect_t else 0,
                      'std':  round(statistics.stdev(detect_t), 2) if len(detect_t) > 1 else 0,
                      'p50':  round(statistics.median(detect_t), 2) if detect_t else 0},
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--samples', type=int, default=250)
    p.add_argument('--out', default='run_outputs/timing')
    p.add_argument('--data')
    p.add_argument('--t', type=int, default=2)
    p.add_argument('--code', choices=['compact', 'rs16'], default='compact')
    p.add_argument('--curve', choices=['legacy', 'secp256k1'], default='legacy')
    args = p.parse_args()

    configs = [
        ('data/D32.json',  'compact', 2),
        ('data/D40.json',  'compact', 4),
        ('data/D40.json',  'rs16',    2),
        ('data/D56.json',  'compact', 4),
        ('data/D56.json',  'compact', 8),
        ('data/D56.json',  'rs16',    4),
        ('data/D88.json',  'compact', 4),
        ('data/D88.json',  'compact', 8),
        ('data/D88.json',  'rs16',    4),
        ('data/D152.json', 'compact', 4),
        ('data/D152.json', 'compact', 8),
        ('data/D152.json', 'rs16',    4),
    ]

    if args.data:
        configs = [(args.data, args.code, args.t)]

    print(f'{"Dataset":<26} {"Code":<8} {"t":>3}  {"Embed (ms)":>16}  {"Detect (ms)":>16}')
    print('-' * 80)
    results = []
    for data_file, code, t in configs:
        path = Path(data_file)
        if not path.exists():
            raise FileNotFoundError(path)
        r = measure(path, t, code, args.samples, args.curve)
        results.append(r)
        e = r['embed_ms']; d = r['detect_ms']
        print(f'{path.stem:<26} {code:<8} {t:>3}  '
              f'{e["mean"]:>6.1f} ± {e["std"]:>5.1f}  '
              f'{d["mean"]:>6.1f} ± {d["std"]:>5.1f}')

    if not results or any(r['n'] == 0 for r in results):
        raise ValueError('No eligible examples in a requested timing configuration')
    out = Path(args.out) / 'timing.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2))
    print(f'\nsaved → {out}')


if __name__ == '__main__':
    main()
