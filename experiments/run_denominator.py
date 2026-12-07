"""How representative the CodeNet buckets are: the denominator behind the 35,015-file pool.

The buckets were built by scanning CodeNet problems in sorted order, and files in
sorted order, until D152 held 300 files. The last released file therefore marks
where that scan ended. Over that range this script counts files below 200 bytes,
which the build skipped, and files that do not parse as Python 3. Neither count
depends on the watermark, so 35,015 over the parseable count is the eligibility
rate reported in the paper. Pass Project CodeNet's ``data`` directory with --codenet.

Output: results/denominator/denominator.json.
"""
import argparse
import ast
import json
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REL = Path(__file__).resolve().parents[1]
BUCKETS = ('D32', 'D40', 'D56', 'D88', 'D152')


def problem_files(prob_dir):
    py_dir = Path(prob_dir) / 'Python'
    if not py_dir.exists():
        return []
    return [(f'{Path(prob_dir).name}/{p.stem}', str(p)) for p in sorted(py_dir.glob('*.py'))]


def status(path):
    p = Path(path)
    if p.stat().st_size < 200:
        return 'small'
    src = p.read_text(errors='replace').strip()
    if not src:
        return 'empty'
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        try:
            ast.parse(src)
        except (SyntaxError, ValueError):
            return 'unparseable'
    return 'parseable'


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--codenet', type=Path, required=True, help='Project CodeNet data directory')
    p.add_argument('--workers', type=int, default=32)
    a = p.parse_args()
    released = {}
    for b in BUCKETS:
        for fid in json.loads((REL / f'data/{b}.json').read_text()):
            released[fid] = b
    probs = sorted(str(p) for p in a.codenet.iterdir())
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        order = [f for fs in ex.map(problem_files, probs, chunksize=8) for f in fs]
    index = {fid: i for i, (fid, _) in enumerate(order)}
    missing = [fid for fid in released if fid not in index]
    stop = max(index[fid] for fid in released if fid in index)
    scanned = order[:stop + 1]
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        st = list(ex.map(status, [p for _, p in scanned], chunksize=64))
    counts = {k: st.count(k) for k in ('small', 'empty', 'unparseable', 'parseable')}
    in_range = [fid for fid, _ in scanned]
    released_status = {k: 0 for k in counts}
    for (fid, _), s in zip(scanned, st):
        if fid in released:
            released_status[s] += 1
    checked = counts['unparseable'] + counts['parseable']
    report = {
        'stop_file': scanned[-1][0], 'stop_bucket': released.get(scanned[-1][0]),
        'problems_total': len(probs), 'problems_scanned': len({f.split('/')[0] for f in in_range}),
        'files_in_range': len(scanned), 'files_total_python': len(order), **counts,
        'checked_ge_200_bytes': checked, 'released': len(released), 'released_missing_from_order': len(missing),
        'released_by_status': released_status,
        'pct_released_of_parseable': round(100 * len(released) / counts['parseable'], 2),
        'pct_released_of_checked': round(100 * len(released) / checked, 2),
        'pct_released_of_all_in_range': round(100 * len(released) / len(scanned), 2),
        'pct_unparseable_of_checked': round(100 * counts['unparseable'] / checked, 2),
    }
    out = REL / 'results' / 'denominator'
    out.mkdir(parents=True, exist_ok=True)
    (out / 'denominator.json').write_text(json.dumps(report, indent=1) + '\n')
    print(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
