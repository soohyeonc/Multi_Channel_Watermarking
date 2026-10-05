"""Check frozen main-paper cohorts and replay the graduated corruption matrix.

The negative tests are a new validation on an explicitly reconstructed paper
cohort, not recovered historical FPR observations. No dataset code is executed.
"""
import argparse
import ast
import csv
import hashlib
import json
import math
import subprocess
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.ecc import experiment_key
from core.watermarker_mc import MultiChannelWatermarker

# Table 2's five configurations and Section 6.5's two generated-code cohorts.
COHORTS = [('D32', 2), ('D40', 4), ('D56', 8), ('D88', 2), ('D152', 2),
           ('gpt41_matched', 2), ('llama4_matched', 2)]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def negative_checks(name, t, limit=None):
    warnings.filterwarnings('ignore', message='Requested .*points but curve order')
    warnings.filterwarnings('ignore', category=SyntaxWarning)
    dataset = ROOT / 'data' / ('llm_generated' if 'matched' in name else '') / f'{name}.json'
    csv_path = ROOT / f'results/ours/attack_sweep/compact_t{t}_{name}_results.csv'
    data = json.loads(dataset.read_text())
    with csv_path.open() as stream:
        cohort = list(csv.DictReader(stream))
    if len(cohort) != 250 or len({r['file'] for r in cohort}) != 250:
        raise ValueError(f'Expected 250 unique frozen cohort rows: {csv_path}')
    cohort = cohort[:limit] if limit is not None else cohort
    wm = MultiChannelWatermarker(t=t, code='compact', key=experiment_key('legacy'), assignment='coverage')
    wrong = MultiChannelWatermarker(t=t, code='compact', key=experiment_key('legacy', 999), assignment='coverage')
    records = []
    for row in cohort:
        fid = row['file']
        source = data[fid]
        marked, manifest = wm.embed(source, 'gpt4')
        ast.parse(marked)
        clean, plain, wrong_key = wm.detect(marked), wm.detect(source), wrong.detect(marked)
        matches = lambda result: bool(result.success and result.recovered_name == 'gpt4')
        records.append(dict(file=fid, source_sha256=hashlib.sha256(source.encode()).hexdigest(),
                            marked_sha256=hashlib.sha256(marked.encode()).hexdigest(),
                            clean_target=matches(clean), ast_valid=True,
                            plain_target=matches(plain), wrong_key_target=matches(wrong_key),
                            carrier_slots=sum(manifest.votes_per_bit),
                            codeword_bits=manifest.n_codeword_bits,
                            mean_votes_per_bit=sum(manifest.votes_per_bit) / manifest.n_codeword_bits))
    totals = {key: sum(r[key] for r in records)
              for key in ('clean_target', 'ast_valid', 'plain_target', 'wrong_key_target')}
    return dict(dataset=name, code='compact', t=t, assignment='coverage', curve='legacy',
                key_scalar=7, wrong_key_scalar=999, rows=len(records), totals=totals,
                dataset_sha256=digest(dataset), cohort_csv=str(csv_path.relative_to(ROOT)),
                cohort_sha256=digest(csv_path), records=records)


def graduated_checks(name, out, workers=4):
    directory = out / name
    directory.mkdir(parents=True, exist_ok=True)
    filename = f'graduated_compact_t2_{name}.json'
    command = [sys.executable, '-S', str(ROOT / 'scripts/replay_graduated.py'),
               '--dataset', name, '--workers', str(workers), '--out', str(directory / filename)]
    with (directory / 'execution.log').open('w') as log:
        subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)
    expected_path = ROOT / 'results/ours/graduated' / filename
    expected = json.loads(expected_path.read_text())
    actual = json.loads((directory / filename).read_text())
    mismatches = []
    if actual['percentages'] != expected['percentages'] or len(actual['rows']) != len(expected['rows']):
        raise ValueError(f'Graduated matrix shape changed: {name}')
    for old, new in zip(expected['rows'], actual['rows']):
        for field in ('pct', 'tested', 'accuracy', 'avg_sites'):
            if not math.isclose(old[field], new[field], rel_tol=1e-12, abs_tol=1e-12):
                mismatches.append(dict(pct=old['pct'], field=field, expected=old[field], actual=new[field]))
    return dict(dataset=name, cells=len(actual['rows']), mismatches=mismatches,
                evidence=str(expected_path.relative_to(ROOT)), evidence_sha256=digest(expected_path),
                rows=actual['rows'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checks', nargs='+', choices=['negative', 'graduated'], default=['negative', 'graduated'])
    p.add_argument('--samples', type=int, help='limit negative checks only; omitted means all 1,750 rows')
    p.add_argument('--workers', type=int, default=4)
    p.add_argument('--graduated-workers', type=int, default=4,
                   help='file workers per graduated dataset; total CPU use can reach workers times this value')
    p.add_argument('--out', type=Path, default=ROOT / 'run_outputs/paper_checks')
    args = p.parse_args()
    if sys.version_info[:2] != (3, 12):
        p.error('Historical replay requires Python 3.12; use environment.yml')
    if args.workers < 1 or args.graduated_workers < 1 or (args.samples is not None and args.samples < 1):
        p.error('worker counts and --samples must be positive')
    args.out = args.out.resolve()
    if args.out == ROOT or ROOT / 'run_outputs' not in args.out.parents:
        p.error('--out must be a subdirectory of run_outputs to protect archived evidence')
    args.out.mkdir(parents=True, exist_ok=True)
    report = dict(schema_version=1, python=sys.version.split()[0], status='IN_PROGRESS',
                  negative_scope='New validation on Table 2 and Section 6.5 CSV cohorts; not historical FPR recovery',
                  samples_per_cohort=args.samples, negative=[], graduated=[])
    report_path = args.out / 'report.json'
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        pending = {}
        if 'negative' in args.checks:
            for name, t in COHORTS:
                pending[pool.submit(negative_checks, name, t, args.samples)] = ('negative', name)
        if 'graduated' in args.checks:
            for name, _ in COHORTS[:5]:
                pending[pool.submit(graduated_checks, name, args.out / 'graduated', args.graduated_workers)] = ('graduated', name)
        for future in as_completed(pending):
            kind, name = pending[future]
            try:
                report[kind].append(future.result())
            except Exception as error:
                report.setdefault('errors', []).append(dict(check=kind, dataset=name, error=str(error)))
            print(f'{kind}: {name} completed', flush=True)
            report_path.write_text(json.dumps(report, indent=2) + '\n')
    for kind in ('negative', 'graduated'):
        report[kind].sort(key=lambda r: r['dataset'])
    failed = bool(report.get('errors')) or any(r['mismatches'] for r in report['graduated'])
    for row in report['negative']:
        n, counts = row['rows'], row['totals']
        failed |= counts != dict(clean_target=n, ast_valid=n, plain_target=0, wrong_key_target=0)
    report['status'] = 'FAIL' if failed else 'PASS'
    report_path.write_text(json.dumps(report, indent=2) + '\n')
    print(f"{report['status']}: {report_path}")
    if failed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
