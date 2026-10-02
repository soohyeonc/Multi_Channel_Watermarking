"""Validate frozen artifacts, finalized result counters, and offline entry points."""
import argparse
import ast
import bisect
import csv
import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'artifacts/manifest.json'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files():
    result = []
    for directory in ('data', 'artifacts', 'results', 'core', 'eval', 'baselines', 'scripts', 'tests', 'LICENSES', '.github'):
        result.extend(p for p in (ROOT / directory).rglob('*') if p.is_file()
                      and p != MANIFEST and p.suffix in ('.json', '.csv', '.gz', '.pt', '.py', '.txt', '.yml'))
    result.extend(ROOT.glob('requirements*.txt'))
    result.extend([ROOT / 'environment.yml', ROOT / 'LICENSE'])
    return sorted(set(result))


def validate():
    manifest = json.loads(MANIFEST.read_text())
    actual = {str(p.relative_to(ROOT)) for p in files()}
    expected = set(manifest['files'])
    if actual != expected:
        raise ValueError(f'Manifest file set changed: added={sorted(actual-expected)}, missing={sorted(expected-actual)}')
    for name, entry in manifest['files'].items():
        path = ROOT / name
        if digest(path) != entry['sha256']:
            raise ValueError(f'Checksum mismatch: {name}')
        if path.suffix == '.json':
            json.loads(path.read_text())
        elif path.suffix == '.gz':
            json.loads(gzip.decompress(path.read_bytes()))
        elif path.suffix == '.py':
            ast.parse(path.read_text(), filename=name)
    datasets = {p.name: json.loads(p.read_text()) for p in (ROOT / 'data').glob('D*.json')}
    seen = set()
    for name, data in datasets.items():
        if seen.intersection(data):
            raise ValueError(f'Duplicate CodeNet bucket IDs: {name}')
        seen.update(data)
    pairs = rows_checked = 0
    for directory in ('results/ours/attack_sweep', 'results/baselines/llm_rewriting'):
        for path in sorted((ROOT / directory).glob('*_summary.json')):
            summary = json.loads(path.read_text())
            if not summary['total']:
                if any(counts['ok'] or counts['fail']
                       for group in ('mc_results', 'orig_results')
                       for counts in summary[group].values()):
                    raise ValueError(f'Zero-row configuration has nonzero counters: {path.name}')
                continue
            csvpath = path.with_name(path.name.replace('_summary.json', '_results.csv'))
            with csvpath.open() as stream:
                rows = list(csv.DictReader(stream))
            if len(rows) != summary['total'] or len({r['file'] for r in rows}) != len(rows):
                raise ValueError(f'Invalid row count or duplicate IDs: {path.name}')
            for field, prefix in [('mc_results', 'mc_'), ('orig_results', 'orig_')]:
                for attack, counts in summary[field].items():
                    values = [r.get(prefix + attack, '') for r in rows]
                    if any(v not in ('', '0', '1') for v in values):
                        raise ValueError(f'Invalid outcome in {csvpath.name}')
                    reconstructed = {'ok': values.count('1'), 'fail': values.count('0')}
                    if reconstructed != counts:
                        raise ValueError(f'Aggregate mismatch: {path.name} {field} {attack}')
            pairs += 1
            rows_checked += len(rows)
    for path in (ROOT / 'data/cohorts').glob('llm_*.json'):
        model = path.stem.removeprefix('llm_')
        cohort = json.loads(path.read_text())
        cache = json.loads((ROOT / f'artifacts/llm_rewriting/{model}.json').read_text())
        if {fid.split('/')[-1] for fid in cohort} != set(cache):
            raise ValueError(f'Cache/cohort ID mismatch: {model}')
    baseline_pairs = baseline_rows = 0
    for path in sorted((ROOT / 'results/baselines/srcmarker').glob('*.json')):
        summary = json.loads(path.read_text())
        with path.with_suffix('.csv').open() as stream:
            rows = list(csv.DictReader(stream))
        if len(rows) != summary['n_embedded'] or len({r['file_idx'] for r in rows}) != len(rows):
            raise ValueError(f'Invalid SrcMarker cohort: {path.name}')
        for attack, counts in summary['results'].items():
            values = [r[attack] for r in rows]
            if any(v not in ('', '0', '1') for v in values):
                raise ValueError(f'Invalid SrcMarker outcome: {path.name} {attack}')
            if values.count('1') != counts['ok'] or values.count('1') + values.count('0') != counts['n']:
                raise ValueError(f'SrcMarker aggregate mismatch: {path.name} {attack}')
        baseline_pairs += 1
        baseline_rows += len(rows)
    provenance = json.loads((ROOT / 'artifacts/srcmarker_v3/training_provenance.json').read_text())
    for split, entry in provenance['splits'].items():
        path = ROOT / f'artifacts/srcmarker_v3/{split}.json.gz'
        if digest(path) != entry['snapshot_sha256'] or len(json.loads(gzip.decompress(path.read_bytes()))) != entry['selected_records']:
            raise ValueError(f'SrcMarker training snapshot mismatch: {split}')
    stone = json.loads((ROOT / 'baselines/STONE/results/stone_final_n5.json').read_text())
    positive = [z for r in stone.values() for z in r['wm_z'] if z is not None]
    negative = sorted(z for r in stone.values() for z in r['nowm_z'] if z is not None)
    auc = sum((bisect.bisect_left(negative, z) + bisect.bisect_right(negative, z)) / 2
              for z in positive) / (len(positive) * len(negative))
    if round(auc, 4) != 0.8691:
        raise ValueError('STONE stored-score aggregation changed')
    return dict(status='PASS', artifacts=len(expected), attack_pairs=pairs,
                attack_rows=rows_checked, srcmarker_pairs=baseline_pairs, srcmarker_rows=baseline_rows,
                codenet_records=len(seen), stone_positive_scores=len(positive),
                stone_negative_scores=len(negative), stone_auroc=auc)


def smoke():
    env = os.environ.copy()
    for name in ('OPENAI_API_KEY', 'PYTHONPATH', 'PYTHONHOME'):
        env.pop(name, None)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    data = json.loads((ROOT / 'data/D32.json').read_text())
    with tempfile.TemporaryDirectory(prefix='mcw-smoke-') as directory:
        temp = Path(directory)
        subset = temp / 'input.json'
        subset.write_text(json.dumps(dict(list(data.items())[:20])))
        commands = [
            ('evaluation_mc_codenet.py', ['--samples', '2', '--no-llm']),
            ('eval_graduated_attack.py', ['--samples', '3']),
            ('experiment_false_positive.py', ['--samples', '3']),
            ('experiment_fidelity.py', []),
            ('experiment_timing.py', ['--samples', '2']),
        ]
        for script, extra in commands:
            command = [sys.executable, '-S', str(ROOT / 'eval' / script), '--data', str(subset),
                       '--code', 'compact', '--t', '2', '--curve', 'legacy',
                       '--out', str(temp / script.removesuffix('.py')), *extra]
            result = subprocess.run(command, cwd=temp, env=env, text=True, capture_output=True, timeout=120)
            if result.returncode:
                raise RuntimeError(f'{script} failed\n{result.stdout}\n{result.stderr}')
        for script in ('eval/attack_llm.py', 'baselines/ACW/acw_baseline_full.py'):
            subprocess.run([sys.executable, '-S', str(ROOT / script), '--help'],
                           cwd=temp, env=env, capture_output=True, check=True, timeout=20)
    return len(commands) + 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-manifest', action='store_true', help='maintainer action after intentional artifact changes')
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    if args.write_manifest:
        record = dict(schema_version=1, release_date='2026-10-02', historical_curve='legacy',
                      python='3.12.14', assignment_profiles={'core_sweeps': 'coverage', 'llm_sweeps': 'uniform_legacy'},
                      payload='gpt4', files={str(p.relative_to(ROOT)): dict(sha256=digest(p), bytes=p.stat().st_size) for p in files()})
        MANIFEST.write_text(json.dumps(record, indent=2) + '\n')
    result = validate()
    if args.smoke:
        result['offline_smoke_commands'] = smoke()
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
