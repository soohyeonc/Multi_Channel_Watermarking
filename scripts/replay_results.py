"""Replay finalized per-file observations without resampling or API calls."""
import argparse
import csv
import hashlib
import json
import sys
import warnings
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.watermarker_mc import MultiChannelWatermarker
from core.ecc import experiment_key
from eval import evaluation_mc_codenet as attacks


def replay(path, limit=None, curve='legacy', assignment='auto'):
    warnings.filterwarnings('ignore', message='Requested .*points but curve order')
    warnings.filterwarnings('ignore', category=SyntaxWarning)
    path = Path(path)
    summary = json.loads(path.read_text())
    config = summary['config']
    csv_path = path.with_name(path.name.replace('_summary.json', '_results.csv'))
    if not summary['total']:
        return {'file': str(path.relative_to(ROOT)), 'rows': 0, 'checks': 0, 'mismatches': []}
    with csv_path.open() as stream:
        rows = list(csv.DictReader(stream))
    if limit is not None:
        rows = rows[:limit]
    llm = path.parent.name == 'llm_rewriting'
    if llm:
        model = path.name.removeprefix('llm_8ch_t8_').removesuffix('_summary.json')
        dataset = ROOT / f'data/cohorts/llm_{model}.json'
        cache = json.loads((ROOT / f'artifacts/llm_rewriting/{model}.json').read_text())
    else:
        name = Path(config['data']).name
        dataset = ROOT / ('data/llm_generated' if 'matched' in name else 'data') / name
        cache = None
    data = json.loads(dataset.read_text())
    if assignment == 'auto':
        assignment = 'uniform_legacy' if llm else 'coverage'
    wm = MultiChannelWatermarker(t=config['t'], code=config.get('code', 'compact'),
                                key=experiment_key(curve), assignment=assignment)
    mismatches = []
    cache_input_differences = []
    cached_inputs_clean_decoding = {'ok': 0, 'fail': 0}
    checks = 0
    for row in rows:
        fid = row['file']
        try:
            marked, _ = wm.embed(data[fid], 'gpt4')
            if cache is not None:
                cached_marked = cache[row['file_id']]['watermarked_src']
                if cached_marked != marked:
                    cache_input_differences.append(dict(
                        file=fid, cached_sha256=hashlib.sha256(cached_marked.encode()).hexdigest(),
                        regenerated_sha256=hashlib.sha256(marked.encode()).hexdigest()))
                clean = wm.detect(cached_marked)
                cached_inputs_clean_decoding['ok' if clean.success and clean.recovered_name == 'gpt4' else 'fail'] += 1
            for column, expected in row.items():
                if not column.startswith('mc_') or expected == '':
                    continue
                attack = column[3:]
                if attack == 'no_attack':
                    transformed = marked
                elif attack.startswith('rename_'):
                    transformed = attacks.attack_rename(marked, int(attack.split('_')[1]))
                elif attack == 'combine_all':
                    transformed = attacks.attack_combine_all(marked, 4)
                elif attack == 'llm_refactor':
                    transformed = cache[row['file_id']]['refactored_src']
                else:
                    transformed = getattr(attacks, 'attack_' + attack)(marked)
                result = wm.detect(transformed)
                actual = int(result.success and result.recovered_name == 'gpt4')
                checks += 1
                if actual != int(expected):
                    mismatches.append(dict(file=fid, attack=attack, expected=int(expected), actual=actual))
        except Exception as error:
            mismatches.append(dict(file=fid, error=str(error)))
    return dict(file=str(path.relative_to(ROOT)), assignment=assignment, rows=len(rows), checks=checks, mismatches=mismatches,
                cache_input_differences=cache_input_differences,
                cached_inputs_clean_decoding=cached_inputs_clean_decoding)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', type=Path)
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--core-only', action='store_true', help='replay the core sweep matrix without LLM results')
    parser.add_argument('--llm-only', action='store_true', help='replay stored LLM observations and audit their input bindings')
    parser.add_argument('--samples', type=int, help='omit for every recorded row')
    parser.add_argument('--curve', choices=['legacy', 'secp256k1'], default='legacy')
    parser.add_argument('--assignment', choices=['auto', 'coverage', 'uniform_legacy'], default='auto',
                        help='auto selects the recorded profile for each experiment family')
    parser.add_argument('--workers', type=int, default=1, help='independent CPU workers for --all')
    parser.add_argument('--out', type=Path, default=Path('run_outputs/replay.json'))
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        parser.error('Historical replay requires Python 3.12; use environment.yml. AST output differs in other versions.')
    if args.workers < 1 or (args.samples is not None and args.samples < 1):
        parser.error('--workers and --samples must be positive')
    if args.llm_only:
        paths = sorted((ROOT / 'results/baselines/llm_rewriting').glob('*_summary.json'))
    elif args.all or args.core_only:
        paths = sorted((ROOT / 'results/ours/attack_sweep').glob('*_summary.json'))
        if args.all:
            paths += sorted((ROOT / 'results/baselines/llm_rewriting').glob('*_summary.json'))
    else:
        paths = [args.summary or ROOT / 'results/ours/attack_sweep/compact_t2_D32_summary.json']
    # Repetition is expected for the explicitly selected historical toy curve.
    warnings.filterwarnings('ignore', message='Requested .*points but curve order')
    results = []
    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        pending = {executor.submit(replay, path.resolve(), args.samples, args.curve, args.assignment): path for path in paths}
        for future in as_completed(pending):
            result = future.result()
            results.append(result)
            print(f"{pending[future].name}: {result['rows']} rows, {result['checks']} checks, "
                  f"{len(result['mismatches'])} outcome mismatches, "
                  f"{len(result.get('cache_input_differences', []))} historical cache input differences", flush=True)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(dict(status='IN_PROGRESS', curve=args.curve,
                                               completed=len(results), expected=len(paths), results=results), indent=2) + '\n')
    results.sort(key=lambda result: result['file'])
    input_differences = sum(len(r.get('cache_input_differences', [])) for r in results)
    status = 'FAIL' if any(r['mismatches'] for r in results) else 'PASS_WITH_CACHE_INPUT_DIFFERENCES' if input_differences else 'PASS'
    report = dict(python=sys.version.split()[0], curve=args.curve, status=status,
                  cache_input_differences=input_differences,
                  rows=sum(r['rows'] for r in results), checks=sum(r['checks'] for r in results), results=results)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + '\n')
    print(f"Status: {status}; report: {args.out}")
    if report['status'] == 'FAIL':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
