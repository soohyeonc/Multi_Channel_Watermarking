"""Behavior preservation on CodeNet test inputs.

  cohorts   original and watermarked versions of the Table 2 evaluation sets
  rewrites  original and LLM-rewritten versions of the rewriting-attack inputs,
            with label survival among behavior-preserving rewrites

Each program runs on its problem's CodeNet input with a fixed hash seed. The
original runs twice so nondeterministic programs can be excluded. The CodeNet
test data is not redistributed: pass the directory of Project CodeNet's
``derived/input_output/data`` with --codenet-io.

Outputs go to results/behavior/.
"""
import argparse
import csv
import json
import os
import re
import resource
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import common as C

PY = sys.executable
TIMEOUT = 10
REWRITERS = ('gpt35', 'gpt4omini', 'gpt41', 'qwen25', 'qwen3')
IO = None


def problem_of(key):
    m = re.search(r'p\d{5}', key)
    return m.group(0) if m else None


def _limits():
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))
    os.setsid()


def run(src, stdin_text, workdir):
    f = Path(workdir) / 'main.py'
    f.write_text(src)
    env = {'PATH': '/usr/bin:/bin', 'PYTHONHASHSEED': '0', 'HOME': workdir,
           'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1'}
    try:
        p = subprocess.run([PY, '-s', str(f)], input=stdin_text, capture_output=True, text=True,
                           timeout=TIMEOUT, cwd=workdir, env=env, preexec_fn=_limits)
        return {'rc': p.returncode, 'out': p.stdout[:200000], 'timeout': False}
    except subprocess.TimeoutExpired:
        return {'rc': None, 'out': '', 'timeout': True}
    except Exception as e:  # noqa: BLE001
        return {'rc': None, 'out': '', 'timeout': False, 'error': type(e).__name__}


def tokens_match(out, expected):
    a, b = out.split(), expected.split()
    if a == b:
        return True
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x == y:
            continue
        try:
            fx, fy = float(x), float(y)
        except ValueError:
            return False
        if abs(fx - fy) > 1e-6 * max(1.0, abs(fy)):
            return False
    return True


def same(r1, r2):
    return (not r1['timeout'] and not r2['timeout'] and r1['rc'] == r2['rc']
            and r1['out'].rstrip() == r2['out'].rstrip())


def job(args):
    io_dir, group, key, variants = args
    prob = problem_of(key)
    inp, exp = Path(io_dir) / str(prob) / 'input.txt', Path(io_dir) / str(prob) / 'output.txt'
    if not prob or not inp.exists():
        return group, {'key': key, 'no_io': True}
    stdin_text, expected = inp.read_text(errors='replace'), exp.read_text(errors='replace')
    rec = {'key': key, 'no_io': False}
    with tempfile.TemporaryDirectory() as wd:
        o1 = run(variants['original'], stdin_text, wd)
        o2 = run(variants['original'], stdin_text, wd)
        rec['deterministic'] = same(o1, o2)
        rec['orig_ok'] = not o1['timeout'] and o1['rc'] == 0
        rec['orig_pass'] = rec['orig_ok'] and tokens_match(o1['out'], expected)
        for name, src in variants.items():
            if name == 'original':
                continue
            if src is None:
                rec[name] = None
                continue
            r = run(src, stdin_text, wd)
            rec[name] = {'same': same(o1, r), 'pass': (not r['timeout'] and r['rc'] == 0
                                                       and tokens_match(r['out'], expected)),
                         'rc': r['rc'], 'timeout': r['timeout']}
    return group, rec


def watermark_job(args):
    name, t, entry, src = args
    C.quiet()
    try:
        marked, _ = C.watermarker(t).embed(src, C.LABEL)
    except ValueError:
        marked = None
    return name, entry['file'], {'original': src, 'watermarked': marked}


def tested(recs):
    return [r for r in recs if not r['no_io'] and r['deterministic'] and r['orig_ok']]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('part', choices=['cohorts', 'rewrites'])
    p.add_argument('--codenet-io', type=Path, default=os.environ.get('CODENET_IO'), required=False)
    p.add_argument('--workers', type=int, default=32)
    a = p.parse_args()
    if not a.codenet_io or not Path(a.codenet_io).is_dir():
        p.error('pass --codenet-io (or set CODENET_IO) to Project CodeNet derived/input_output/data')
    out = C.RESULTS / 'behavior'
    jobs = []
    if a.part == 'cohorts':
        prep = []
        for name in C.TABLE2_SETS:
            t, items = C.load_set(name)
            prep += [(name, t, entry, src) for entry, src in items]
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            for name, key, variants in ex.map(watermark_job, prep, chunksize=2):
                jobs.append((str(a.codenet_io), name, key, variants))
    else:
        for m in REWRITERS:
            orig = json.loads((C.ROOT / f'data/cohorts/llm_{m}.json').read_text())
            cache = json.loads((C.ROOT / f'artifacts/llm_rewriting/{m}.json').read_text())
            for v in cache.values():
                jobs.append((str(a.codenet_io), m, v['original_file'],
                             {'original': orig[v['original_file']], 'rewritten': v['refactored_src']}))
    res = {}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for group, rec in ex.map(job, jobs, chunksize=1):
            res.setdefault(group, []).append(rec)
    C.write_json(out / f'behavior_{a.part}.json', res, indent=None)

    summary = {}
    if a.part == 'cohorts':
        for g, recs in res.items():
            base = [r for r in tested(recs) if r.get('watermarked')]
            passing = [r for r in base if r['orig_pass']]
            summary[g] = {'tested': len(base), 'same_output': sum(r['watermarked']['same'] for r in base),
                          'originally_passing': len(passing),
                          'still_passing': sum(r['watermarked']['pass'] for r in passing)}
        summary['all'] = {k: sum(v[k] for v in summary.values()) for k in next(iter(summary.values()))}
    else:
        for m, recs in res.items():
            survived = {}
            with (C.ROOT / f'results/baselines/llm_rewriting/llm_8ch_t8_{m}_results.csv').open() as f:
                for row in csv.DictReader(f):
                    survived[row['file']] = row['mc_llm_refactor'] == '1'
            base = tested(recs)
            kept = [r for r in base if r['rewritten']['same']]
            summary[m] = {'tested': len(base), 'behavior_preserved': len(kept),
                          'survival_all': f"{sum(survived[r['key']] for r in base)}/{len(base)}",
                          'survival_preserved': f"{sum(survived[r['key']] for r in kept)}/{len(kept)}"}
    C.write_json(out / f'behavior_{a.part}_summary.json', summary)
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
