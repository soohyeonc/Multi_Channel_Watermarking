"""Run the released SrcMarker checkpoint and compare finalized per-file outcomes."""
import argparse
import csv
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ['D32', 'D40', 'D56', 'D88', 'D152', 'gpt41_matched', 'llama4_matched']


def replay(dataset, out, samples):
    data = ROOT / ('data/llm_generated' if 'matched' in dataset else 'data') / (dataset + '.json')
    output = out / (dataset + '.json')
    env = dict(os.environ, OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', PYTHONDONTWRITEBYTECODE='1')
    command = [sys.executable, str(ROOT / 'baselines/SrcMarker/srcmarker_python_v3.py'),
               '--mode', 'eval', '--ckpt', str(ROOT / 'artifacts/srcmarker_v3/best.pt'),
               '--data', str(data), '--samples', str(samples), '--seed', '42', '--out', str(output)]
    with (out / (dataset + '.log')).open('w') as log:
        subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    with (ROOT / f'results/baselines/srcmarker/srcmarker_v3_{dataset}.csv').open() as stream:
        expected = [row for row in csv.DictReader(stream) if int(row['file_idx']) < samples]
    with output.with_suffix('.csv').open() as stream:
        actual = list(csv.DictReader(stream))
    expected_by_id = {r['file_idx']: r for r in expected}
    actual_by_id = {r['file_idx']: r for r in actual}
    mismatches = []
    checks = 0
    for identifier in sorted(set(expected_by_id) | set(actual_by_id), key=int):
        left, right = expected_by_id.get(identifier), actual_by_id.get(identifier)
        if left is None or right is None:
            mismatches.append(dict(file_idx=identifier, error='cohort membership differs'))
            continue
        for attack in left:
            if attack == 'file_idx':
                continue
            checks += 1
            if left[attack] != right.get(attack):
                mismatches.append(dict(file_idx=identifier, attack=attack,
                                       expected=left[attack], actual=right.get(attack)))
    print(f'{dataset}: {len(actual)} embedded rows, {checks} checks, {len(mismatches)} mismatches', flush=True)
    return dict(dataset=dataset, attempted=samples, rows=len(actual), checks=checks, mismatches=mismatches)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--datasets', nargs='+', choices=DATASETS, default=DATASETS)
    parser.add_argument('--samples', type=int, default=250)
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--out', type=Path, default=Path('run_outputs/srcmarker_replay'))
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        parser.error('Historical checkpoint replay requires Python 3.12; use environment.yml.')
    if not 1 <= args.samples <= 250 or args.workers < 1:
        parser.error('--samples must be 1..250 and --workers must be positive')
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(lambda dataset: replay(dataset, args.out, args.samples), args.datasets))
    report = dict(python=sys.version.split()[0], status='PASS' if all(not r['mismatches'] for r in results) else 'FAIL',
                  rows=sum(r['rows'] for r in results), checks=sum(r['checks'] for r in results), results=results)
    (args.out / 'replay_report.json').write_text(json.dumps(report, indent=2) + '\n')
    if report['status'] != 'PASS':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
