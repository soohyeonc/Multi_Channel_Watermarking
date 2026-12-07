"""Main evaluation: Table 2, Table 3 (ours), correctness, wrong keys, corruption, timing.

  cohorts    every evaluation set: admission, AST validity, clean recovery,
             carrier counts, three wrong keys, and the rename and per-channel
             attacks (Table 2, Table 3, supplement cross-dataset tables)
  graduated  random per-site corruption on the first 250 files of each bucket
  timing     embedding and detection latency, single process

Outputs go to results/main/. Every cell is exact-label recovery of the target.
"""
import argparse
import ast
import json
import random
import statistics
import time
from concurrent.futures import ProcessPoolExecutor

import common as C
from core import guards as G
from eval import corruption as GA

OUT = C.RESULTS / 'main'
PCTS = [0, 10, 20, 30, 40, 50]


def cohort_job(args):
    name, t, entry, src = args
    C.quiet()
    wm = C.watermarker(t)
    rec = {'file': entry['file'], 'loc': len(src.splitlines()), 'plain': int(C.is_ok(wm, src))}
    try:
        marked, _ = wm.embed(src, C.LABEL)   # raises unless the guarded embedding round-trips
    except ValueError:
        rec['admitted'] = False
        return name, rec
    rec['admitted'] = True
    try:
        ast.parse(marked)
        rec['ast_ok'] = True
    except SyntaxError:
        rec['ast_ok'] = False
    clean = wm.detect(marked)
    rec['clean'] = int(bool(clean.success and clean.recovered_name == C.LABEL))
    rec['var_bits'], rec['struct_bits'] = clean.n_var_bits_ok, clean.n_struct_bits_ok
    rec['wrong_key'] = {str(s): int(C.is_ok(C.watermarker(t, scalar=s), marked)) for s in C.WRONG_KEYS}
    for a in C.ATTACKS:
        if a in entry['ineligible']:
            continue
        rec[a] = int(C.is_ok(wm, C.apply_attack(marked, a)))
    return name, rec


def run_cohorts(workers):
    jobs = []
    for name in C.SETS:
        t, items = C.load_set(name)
        jobs += [(name, t, entry, src) for entry, src in items]
    res = {name: [] for name in C.SETS}
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for name, rec in ex.map(cohort_job, jobs, chunksize=1):
            res[name].append(rec)
    C.write_json(OUT / 'cohorts.json', res, indent=None)
    print('admitted', {k: sum(r['admitted'] for r in v) for k, v in res.items()}, flush=True)


# ── Graduated per-site corruption ────────────────────────────────────────────

def grad_prepare(source):
    """Pool size for files whose guarded embedding round-trips, else None."""
    C.quiet()
    wm = C.watermarker(2)
    try:
        wm.embed(source, C.LABEL)
    except Exception:  # noqa: BLE001
        return None
    with G.enabled(True):
        canon = GA.normalize_structural(source)
        vs = GA.extract_variables(canon, embeddable_only=False)
        m = {v: GA.apply_convention(v, GA.Convention.snake_case) for v in vs
             if not v.startswith('_') and GA.apply_convention(v, GA.Convention.snake_case) != v}
        if m:
            canon = GA.rename_variables(canon, m)
        canon, _ = GA.extend_single_word_variables(canon)
        variables = GA.extract_variables(canon, embeddable_only=True)
        sites = [s for s in GA.extract_structural_sites(canon) if s.channel in wm.enabled_channels]
        return len(GA._build_unified_pool(variables, sites))


def grad_check(job):
    source, choices = job
    C.quiet()
    wm = C.watermarker(2)
    out = []
    for chosen in choices:
        with G.enabled(True):
            marked = GA.embed_with_corruption(wm, source, C.LABEL, chosen)
        out.append(None if marked is None else int(C.is_ok(wm, marked)))
    return out


def run_graduated(workers):
    res = {}
    for b in ('D32', 'D40', 'D56', 'D88', 'D152'):
        sources = list(json.loads((C.ROOT / C.POOLS[b]).read_text()).values())[:250]
        rng = random.Random(42)
        with ProcessPoolExecutor(max_workers=workers) as ex:
            sizes = list(ex.map(grad_prepare, sources))
            choices = [[] for _ in sources]
            for pct in PCTS:          # percentage-major RNG order
                for i, size in enumerate(sizes):
                    if size is not None:
                        idx = list(range(size))
                        rng.shuffle(idx)
                        choices[i].append(set(idx[:int(size * pct / 100)]))
            jobs = [(s, c) for s, c, z in zip(sources, choices, sizes) if z is not None]
            outcomes = list(ex.map(grad_check, jobs, chunksize=1))
        rows = []
        for k, pct in enumerate(PCTS):
            vals = [o[k] for o in outcomes if o[k] is not None]
            rows.append({'pct': pct, 'tested': len(vals), 'exact': round(100 * sum(vals) / len(vals), 1)})
        res[b] = {'admitted': sum(z is not None for z in sizes), 'rows': rows}
        print('graduated', b, res[b]['admitted'], [(r['pct'], r['exact']) for r in rows], flush=True)
    C.write_json(OUT / 'graduated.json', res)


# ── Timing ───────────────────────────────────────────────────────────────────

def run_timing(n):
    C.quiet()
    res = {}
    for name in ('D32', 'D40', 'D56'):
        t, items = C.load_set(name)
        wm = C.watermarker(t)
        emb, det = [], []
        for _, src in items:
            if len(emb) >= n:
                break
            t0 = time.perf_counter()
            try:
                marked, _ = wm.embed(src, C.LABEL)   # includes the guarded round-trip check
            except ValueError:
                continue
            t1 = time.perf_counter()
            wm.detect(marked)
            t2 = time.perf_counter()
            emb.append(1000 * (t1 - t0))
            det.append(1000 * (t2 - t1))
        res[name] = {'t': t, 'n': len(emb),
                     'embed_ms': (round(statistics.mean(emb)), round(statistics.stdev(emb))),
                     'detect_ms': (round(statistics.mean(det)), round(statistics.stdev(det)))}
        print('timing', name, res[name], flush=True)
    C.write_json(OUT / 'timing.json', res)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('part', choices=['cohorts', 'graduated', 'timing', 'all'])
    p.add_argument('--workers', type=int, default=32)
    p.add_argument('--timing-n', type=int, default=100)
    a = p.parse_args()
    if a.part in ('cohorts', 'all'):
        run_cohorts(a.workers)
    if a.part in ('graduated', 'all'):
        run_graduated(a.workers)
    if a.part in ('timing', 'all'):
        run_timing(a.timing_n)


if __name__ == '__main__':
    main()
