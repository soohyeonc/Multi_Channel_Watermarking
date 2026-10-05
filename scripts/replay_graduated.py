"""Replay graduated corruption with the original RNG order and parallel files.

Pool preparation and corruption choices preserve the original evaluator's
first-250 input selection and percentage-major seeded shuffle order. Workers
call its unchanged embed_with_corruption implementation. No program is executed.
"""
import argparse
import json
import math
import random
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from eval import eval_graduated_attack as experiment
from core.ecc import experiment_key
from core.watermarker_mc import MultiChannelWatermarker

PERCENTAGES = list(range(0, 101, 10))


def watermarker():
    warnings.filterwarnings('ignore', message='Requested .*points but curve order')
    warnings.filterwarnings('ignore', category=SyntaxWarning)
    return MultiChannelWatermarker(t=2, code='compact', key=experiment_key('legacy'))


def prepare(source):
    wm = watermarker()
    try:
        canon = experiment.normalize_structural(source)
        all_vars = experiment.extract_variables(canon, embeddable_only=False)
        norm_map = {v: experiment.apply_convention(v, experiment.Convention.snake_case)
                    for v in all_vars if not v.startswith('_') and
                    experiment.apply_convention(v, experiment.Convention.snake_case) != v}
        if norm_map:
            canon = experiment.rename_variables(canon, norm_map)
        canon, _ = experiment.extend_single_word_variables(canon)
        variables = experiment.extract_variables(canon, embeddable_only=True)
        sites = [s for s in experiment.extract_structural_sites(canon) if s.channel in wm.enabled_channels]
        pool = experiment._build_unified_pool(variables, sites)
        return len(pool) if sum(s.bit_width for s in pool) >= wm.n_codeword_bits else None
    except Exception:
        # Preserve the historical capacity/preprocessing exclusions.
        return None


def check_file(job):
    source, choices = job
    wm = watermarker()
    outcomes = []
    for chosen in choices:
        try:
            marked = experiment.embed_with_corruption(wm, source, 'gpt4', chosen)
            if marked is None:
                outcomes.append(None)
                continue
            outcomes.append(int(wm.detect(marked).recovered_name == 'gpt4'))
        except Exception:
            # The original evaluator excludes failures from the tested count.
            outcomes.append(None)
    return outcomes


def replay(dataset, workers):
    data = json.loads((ROOT / f'data/{dataset}.json').read_text())
    sources = list(data.values())[:250]
    rng = random.Random(42)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        sizes = list(pool.map(prepare, sources))
        choices = [[] for _ in sources]
        # Randomness is consumed serially in the original order. Even files
        # whose embedding later fails must consume their shuffle here.
        for pct in PERCENTAGES:
            for index, size in enumerate(sizes):
                if size is not None:
                    indices = list(range(size))
                    rng.shuffle(indices)
                    choices[index].append(indices[:int(size * pct / 100)])
        jobs = [(source, choice) for source, choice, size in zip(sources, choices, sizes) if size is not None]
        outcomes = list(pool.map(check_file, jobs))
    # The original adds sites before embedding, including subsequent failures.
    total_sites = sum(size for size in sizes if size is not None)
    rows = []
    for index, pct in enumerate(PERCENTAGES):
        values = [record[index] for record in outcomes if record[index] is not None]
        tested, ok = len(values), sum(values)
        rows.append(dict(pct=pct, accuracy=100 * ok / tested if tested else 0,
                         tested=tested, avg_sites=total_sites / tested if tested else 0))
    expected_path = ROOT / f'results/ours/graduated/graduated_compact_t2_{dataset}.json'
    expected = json.loads(expected_path.read_text())
    if expected['percentages'] != PERCENTAGES or len(expected['rows']) != len(rows):
        raise ValueError('Archived graduated matrix shape changed')
    mismatches = []
    for old, new in zip(expected['rows'], rows):
        for key in ('pct', 'accuracy', 'tested', 'avg_sites'):
            if not math.isclose(old[key], new[key], rel_tol=1e-12, abs_tol=1e-12):
                mismatches.append(dict(pct=old['pct'], field=key, expected=old[key], actual=new[key]))
    return dict(status='FAIL' if mismatches else 'PASS', dataset=dataset,
                config=dict(code='compact', t=2, curve='legacy', assignment='coverage', samples=250, seed=42),
                percentages=PERCENTAGES, rows=rows, mismatches=mismatches)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset', required=True, choices=['D32', 'D40', 'D56', 'D88', 'D152'])
    p.add_argument('--workers', type=int, default=4)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    if sys.version_info[:2] != (3, 12) or args.workers < 1:
        p.error('Use Python 3.12 and a positive worker count')
    output = args.out.resolve()
    if ROOT / 'run_outputs' not in output.parents:
        p.error('--out must be under run_outputs')
    report = replay(args.dataset, args.workers)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + '\n')
    print(f"{args.dataset}: {report['status']}, {len(report['rows'])} cells, {len(report['mismatches'])} mismatches")
    if report['status'] != 'PASS':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
