"""Baseline comparison with SrcMarker-Py on shared files (Table 3 and the supplement).

Runs the SrcMarker-Py checkpoint (artifacts/srcmarker_v3/best.pt, seed 42, CPU) on
the files our guarded embedder admits in each t=2 evaluation set, then compares
both systems on the files that each one can mark. Requires results/main/cohorts.json.

Outputs per set in results/srcmarker/: srcmarker_<set>.{json,csv,log} and shared_<set>.json.
"""
import argparse
import ast
import csv
import json
import os
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results' / 'srcmarker'
COHORTS_FILE = ROOT / 'results' / 'main' / 'cohorts.json'
SEED = 42
ATTACKS = ['no_attack', 'rename_2', 'rename_4', 'rename_8', 'aug_assign', 'compare_dir',
           'equality_dir', 'list_comp', 'ternary', 'operand_order', 'empty_coll', 'none_check']
# cohort key in cohorts.json (t=2 admission) -> source pool
COHORTS = {
    'D32': 'data/D32.json', 'D40_t2': 'data/D40.json', 'D56_t2': 'data/D56.json',
    'D88': 'data/D88.json', 'D152': 'data/D152.json',
    'gpt41': 'data/llm_generated/gpt41_matched.json',
    'llama4': 'data/llm_generated/llama4_matched.json',
}


def run_cohort(name, cam):
    pool = json.loads((ROOT / COHORTS[name]).read_text())
    ours = {r['file']: r for r in cam[name] if r['admitted']}
    missing = [f for f in ours if f not in pool]
    assert not missing, (name, missing[:3])
    subset = {f: pool[f] for f in ours}
    data_path = OUT / f'srcmarker_{name}_input.json'
    data_path.write_text(json.dumps(subset))

    # Rebuild the script's file order: same parse filter, same seed. random.shuffle's permutation
    # depends only on list length and RNG state, so shuffling the keys reproduces file_idx order.
    keys = []
    for k, v in subset.items():
        if not v:
            continue
        try:
            ast.parse(v)
        except Exception:
            continue
        keys.append(k)
    rng = random.Random(SEED)
    rng.shuffle(keys)

    out_json = OUT / f'srcmarker_{name}.json'
    env = dict(os.environ, OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', CUDA_VISIBLE_DEVICES='')
    rel = lambda p: str(Path(p).relative_to(ROOT))   # keep local paths out of the saved outputs
    cmd = [sys.executable, 'baselines/SrcMarker/srcmarker_python_v3.py', '--mode', 'eval',
           '--ckpt', 'artifacts/srcmarker_v3/best.pt', '--data', rel(data_path),
           '--samples', str(len(keys)), '--seed', str(SEED), '--out', rel(out_json)]
    with (OUT / f'srcmarker_{name}.log').open('w') as log:
        subprocess.run(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)

    src_rows = {}
    with out_json.with_suffix('.csv').open() as f:
        for row in csv.DictReader(f):
            src_rows[keys[int(row['file_idx'])]] = row

    def our_ok(f, atk):
        return ours[f].get('clean' if atk == 'no_attack' else atk)

    def src_ok(f, atk):
        v = src_rows[f].get(atk, '')
        return None if v in ('', None) else int(v)

    def rate(files, fn, atk):
        vals = [fn(f, atk) for f in files]
        vals = [v for v in vals if v is not None]
        return dict(ok=sum(vals), n=len(vals), acc=round(100 * sum(vals) / len(vals), 1) if vals else None)

    shared = sorted(set(ours) & set(src_rows))
    report = dict(
        cohort=name,
        note='Ours: guarded embedder, exact decoder, evaluation key, t=2. SrcMarker-Py: released checkpoint.',
        admitted_ours=len(ours), srcmarker_embedded=len(src_rows), shared=len(shared),
        shared_files=shared,
        shared_table={a: dict(ours=rate(shared, our_ok, a), srcmarker=rate(shared, src_ok, a)) for a in ATTACKS},
        all_admitted_ours={a: rate(sorted(ours), our_ok, a) for a in ATTACKS},
        all_embedded_srcmarker={a: rate(sorted(src_rows), src_ok, a) for a in ATTACKS},
    )
    (OUT / f'shared_{name}.json').write_text(json.dumps(report, indent=2) + '\n')
    data_path.unlink()
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cohorts', nargs='+', choices=list(COHORTS), default=list(COHORTS))
    ap.add_argument('--workers', type=int, default=7)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cam = json.loads(COHORTS_FILE.read_text())
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        reports = list(ex.map(lambda c: run_cohort(c, cam), args.cohorts))
    for r in reports:
        print(f"\n{r['cohort']}: admitted ours {r['admitted_ours']}, SrcMarker embedded {r['srcmarker_embedded']}, shared {r['shared']}")
        for a in ATTACKS:
            t = r['shared_table'][a]
            print(f"  {a:<14} ours {t['ours']['acc']:>6}  SrcM {t['srcmarker']['acc']:>6}   n={t['ours']['n']}/{t['srcmarker']['n']}")


if __name__ == '__main__':
    main()
