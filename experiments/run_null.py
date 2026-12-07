"""False matches on unwatermarked code.

Decodes every unwatermarked file in the five CodeNet buckets and both generated
sets at t = 2, 4, and 8 with the evaluation key, then counts files whose decoded
label equals the target label or any of the distinct valid labels among L
random 24-bit messages. Each file decodes to at most one label, so a
registry's false-match count is the sum of its per-label counts.

Outputs go to results/null/.
"""
import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import numpy as np

import common as C
from core.message import decode_message

L = 2000
T_VALUES = (2, 4, 8)


def random_labels(n, seed=0):
    """n distinct random 24-bit messages, as label strings."""
    vals = np.random.default_rng(seed).choice(1 << 24, size=n, replace=False)
    return [decode_message([(int(v) >> (22 - 2 * k)) & 3 for k in range(12)]) for v in vals]


def job(args):
    name, key, src, t = args
    C.quiet()
    try:
        r = C.watermarker(t).detect(src)
        return name, key, t, (r.recovered_name if r.success else None)
    except Exception as e:  # noqa: BLE001
        return name, key, t, 'error:' + type(e).__name__


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--workers', type=int, default=32)
    a = p.parse_args()
    jobs = []
    for name, path in C.POOLS.items():
        for key, src in json.loads((C.ROOT / path).read_text()).items():
            jobs += [(name, key, src, t) for t in T_VALUES]
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        recs = list(ex.map(job, jobs, chunksize=8))
    labels = {n for n in random_labels(L) if n}   # distinct labels that decode to a valid name
    summary = {'random_messages': L, 'distinct_valid_labels': len(labels)}
    for t in T_VALUES:
        decoded = [d for _, _, tt, d in recs if tt == t]
        errors = sum(isinstance(d, str) and d.startswith('error:') for d in decoded)
        names = Counter(d for d in decoded if d and not d.startswith('error:'))
        files = len(decoded)
        rand = sum(c for n, c in names.items() if n in labels)
        summary[str(t)] = {'files': files, 'errors': errors, 'decoded_any_label': sum(names.values()),
                           'target_matches': names.get(C.LABEL, 0), 'random_label_matches': rand,
                           'random_label_match_pct': round(100 * rand / files, 3),
                           'most_common': names.most_common(3)}
    C.write_json(C.RESULTS / 'null' / 'null_records.json', recs, indent=None)
    C.write_json(C.RESULTS / 'null' / 'null_summary.json', summary)
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
