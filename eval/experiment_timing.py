"""Timing experiment — embed/detect ms across (code, t, dataset) configs."""
import sys, json, time, statistics, argparse
from pathlib import Path
sys.path.insert(0, '.')

from core.watermarker_mc import MultiChannelWatermarker
from core.ast_utils import extract_variables, extend_single_word_variables
from core.channels import normalize_structural, extract_structural_sites


def measure(data_path: Path, t: int, code: str, samples: int) -> dict:
    wm = MultiChannelWatermarker(t=t, code=code)
    with open(data_path) as f:
        data = json.load(f)

    embed_t, detect_t = [], []
    n_skip = 0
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
            embed_t.append((time.perf_counter() - t0) * 1000)

            t0 = time.perf_counter()
            wm.detect(wm_src)
            detect_t.append((time.perf_counter() - t0) * 1000)
        except Exception:
            pass

    return {
        'dataset': str(data_path), 'code': code, 't': t,
        'n': len(embed_t), 'n_skipped': n_skip,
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
    p.add_argument('--out', default='results/sweep')
    args = p.parse_args()

    configs = [
        ('data_reranged/D32.json',  'compact', 2),
        ('data_reranged/D40.json',  'compact', 4),
        ('data_reranged/D40.json',  'rs16',    2),
        ('data_reranged/D56.json',  'compact', 4),
        ('data_reranged/D56.json',  'compact', 8),
        ('data_reranged/D56.json',  'rs16',    4),
        ('data_reranged/D88.json',  'compact', 4),
        ('data_reranged/D88.json',  'compact', 8),
        ('data_reranged/D88.json',  'rs16',    4),
        ('data_reranged/D152.json', 'compact', 4),
        ('data_reranged/D152.json', 'compact', 8),
        ('data_reranged/D152.json', 'rs16',    4),
    ]

    print(f'{"Dataset":<26} {"Code":<8} {"t":>3}  {"Embed (ms)":>16}  {"Detect (ms)":>16}')
    print('-' * 80)
    results = []
    for data_file, code, t in configs:
        path = Path(data_file)
        if not path.exists():
            print(f'  skip {data_file}')
            continue
        r = measure(path, t, code, args.samples)
        results.append(r)
        e = r['embed_ms']; d = r['detect_ms']
        print(f'{path.stem:<26} {code:<8} {t:>3}  '
              f'{e["mean"]:>6.1f} ± {e["std"]:>5.1f}  '
              f'{d["mean"]:>6.1f} ± {d["std"]:>5.1f}')

    out = Path(args.out) / 'timing.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2))
    print(f'\nsaved → {out}')


if __name__ == '__main__':
    main()
