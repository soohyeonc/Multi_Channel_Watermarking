"""Keyless canonicalization and carrier-free edits on the Table 2 evaluation sets.

  canon_full                  normalize every structural site and variable name
                              (Corollary 1: no label survives)
  noncarrier_function_start   insert a carrier-free statement at the first function's start
  noncarrier_every_function   insert it at the start of the module and of every function
  noncarrier_random           insert it at a seeded random position
  import_top                  prepend ``import os``
  reorder_imports             reverse the top-level imports (files with at least two)

Outputs go to results/edits/.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor

import common as C

NONCARRIER = "print(end='')"   # no assigned name, comparison, or binary operation

EDITS = {
    'canon_full': lambda m, k: C.canon_full(m),
    'noncarrier_function_start': lambda m, k: C.insert_at_function_start(m, NONCARRIER),
    'noncarrier_every_function': lambda m, k: C.insert_every_function(m, NONCARRIER),
    'noncarrier_random': lambda m, k: C.insert_random(m, NONCARRIER, k, 'nc'),
    'import_top': lambda m, k: C.prepend_module(m, 'import os'),
    'reorder_imports': lambda m, k: C.reorder_imports(m),
}


def work(args):
    name, t, entry, src = args
    C.quiet()
    wm = C.watermarker(t)
    rec = {'file': entry['file']}
    try:
        marked, _ = wm.embed(src, C.LABEL)
    except ValueError:
        rec['admitted'] = False
        return name, rec
    rec['admitted'] = True
    for edit, fn in EDITS.items():
        try:
            edited = fn(marked, entry['file'])
            rec[edit] = None if edited is None else int(C.is_ok(wm, edited))
        except Exception:  # noqa: BLE001  an edit that breaks the file counts as a loss
            rec[edit] = 0
    return name, rec


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--workers', type=int, default=32)
    a = p.parse_args()
    jobs = []
    for name in C.TABLE2_SETS:
        t, items = C.load_set(name)
        jobs += [(name, t, entry, src) for entry, src in items]
    per = {name: [] for name in C.TABLE2_SETS}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for name, rec in ex.map(work, jobs, chunksize=1):
            per[name].append(rec)
    summary = {}
    for name, recs in per.items():
        adm = [r for r in recs if r['admitted']]
        summary[name] = {'admitted': len(adm)}
        for edit in EDITS:
            vals = [r[edit] for r in adm if r[edit] is not None]
            summary[name][edit] = {'ok': sum(vals), 'n': len(vals), 'acc': round(100 * sum(vals) / len(vals), 1)}
    C.write_json(C.RESULTS / 'edits' / 'edits_perfile.json', per, indent=None)
    C.write_json(C.RESULTS / 'edits' / 'edits_summary.json', summary)
    for name, s in summary.items():
        print(name, {k: v['acc'] for k, v in s.items() if k != 'admitted'})


if __name__ == '__main__':
    main()
