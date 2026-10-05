"""Regenerate the exact-PDF result map without changing canonical observations.

--check validates the saved audit, not agreement with the paper. --strict also
fails on numerical discrepancies. Methodological limits are listed separately
in docs/AAAI_REPRODUCTION.md and are not discharged by this numeric check.
"""
import argparse
import bisect
import csv
import hashlib
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLAIMS = ROOT / 'artifacts/paper/aaai_main_new_claims.json'
REPORT = ROOT / 'artifacts/paper/aaai_audit.json'
DOCUMENT = ROOT / 'results/AAAI_PAPER_AUDIT.md'


def load(path):
    return json.loads(path.read_text())


def read_rows(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def count_outcomes(rows, column):
    """Exclude only explicitly blank observations, never missing columns."""
    values = [row[column] for row in rows]
    if any(value not in ('0', '1', '') for value in values):
        raise ValueError(f'Invalid observation in {column}')
    return values.count('1'), values.count('1') + values.count('0')


@lru_cache(maxsize=None)
def evidence(family, name):
    if family in ('mc', 'llm'):
        directory = 'ours/attack_sweep' if family == 'mc' else 'baselines/llm_rewriting'
        path = ROOT / f'results/{directory}/{name}_results.csv'
        return path, read_rows(path)
    if family == 'srcmarker':
        path = ROOT / f'results/baselines/srcmarker/{name}.csv'
        return path, read_rows(path)
    path = ROOT / f'results/baselines/acw/{name}.json'
    return path, load(path)


def counts(family, name, attack):
    path, data = evidence(family, name)
    if family == 'acw':
        record = data['results'][attack]
        ok, n = record['ok'], record['n']
    else:
        ok, n = count_outcomes(data, ('mc_' if family in ('mc', 'llm') else '') + attack)
    return path, ok, n


def stored_score_metrics(positive, negative, budget=0.01):
    if not positive or not negative:
        raise ValueError('Both score classes must be nonempty')
    neg_sorted = sorted(negative)
    auc = sum((bisect.bisect_left(neg_sorted, z) + bisect.bisect_right(neg_sorted, z)) / 2
              for z in positive) / (len(positive) * len(negative))
    positives, negatives = Counter(positive), Counter(negative)
    tp = fp = best_tp = 0
    for threshold in sorted(positives.keys() | negatives.keys(), reverse=True):
        tp += positives[threshold]
        fp += negatives[threshold]
        if fp / len(negative) <= budget:
            best_tp = tp
    return auc, best_tp, len(positive)


def build():
    claims = load(CLAIMS)
    cells = []
    source_paths = {CLAIMS}

    def add(location, config, metric, published, actual, path, ok=None, n=None, digits=1):
        source_paths.add(path)
        display = None if actual is None else round(actual, digits)
        cells.append(dict(location=location, configuration=config, metric=metric,
                          paper=published, reproduced=display, unrounded=actual,
                          numerator=ok, denominator=n, matches=display == published,
                          evidence=str(path.relative_to(ROOT))))

    for table in claims['tables']:
        for attack, values in table['percentages'].items():
            if len(values) != len(table['columns']):
                raise ValueError('Claim table has the wrong number of columns')
            for (family, name), published in zip(table['columns'], values):
                path, ok, n = counts(family, name, attack)
                add(table['location'], name, attack, published, 100 * ok / n if n else None, path, ok, n)
    for name, published in claims['llm_rewriting_percentages'].items():
        path, ok, n = counts('llm', f'llm_8ch_t8_{name}', 'llm_refactor')
        add('Section 6.6', name, 'rewrite survival (%)', published, 100 * ok / n, path, ok, n)
    for name, pct, published in claims['graduated_prose_percentages']:
        path = ROOT / f'results/ours/graduated/graduated_compact_t2_{name}.json'
        row = next(r for r in load(path)['rows'] if r['pct'] == pct)
        ok = round(row['accuracy'] * row['tested'] / 100)
        add('Section 6.2', name, f'{pct}% site corruption', published, row['accuracy'], path, ok, row['tested'])
    path = ROOT / 'baselines/STONE/results/stone_final_n5.json'
    stone = load(path)
    positive = [z for r in stone.values() for z in r['wm_z'] if z is not None]
    negative = [z for r in stone.values() for z in r['nowm_z'] if z is not None]
    auc, tp, n = stored_score_metrics(positive, negative)
    add('Section 6.4', 'STONE', 'AUROC', claims['stone']['auroc'], auc, path, digits=3)
    add('Section 6.4', 'STONE', 'TPR at FPR <= 1% (%)', claims['stone']['tpr_at_fpr_1_percent'], 100 * tp / n, path, tp, n)
    for name, published in claims['generated_capacity_bits'].items():
        path, rows = evidence('mc', f'compact_t2_{name}')
        add('Section 6.5', name, 'mean precheck capacity (bits)', published,
            sum(int(r['n_total_bits']) for r in rows) / len(rows), path, n=len(rows))
    attacks = list(claims['tables'][1]['percentages'])[4:]
    wins = 0
    for attack in attacks:
        path, ok, n = counts('srcmarker', 'srcmarker_v3_D32', attack)
        _, ours_ok, ours_n = counts('mc', 'compact_t2_D32', attack)
        wins += ok / n > ours_ok / ours_n
    add('Section 6.3', 'SrcMarker-Py / Ours on D32', 'structural attacks won',
        claims['srcmarker_structural_wins_D32'], wins, path, wins, len(attacks), digits=0)
    mismatches = sum(not cell['matches'] for cell in cells)
    return dict(schema_version=1, manuscript=claims['manuscript'],
                status='DISCREPANCIES' if mismatches else 'NUMERIC_MATCH',
                checked_cells=len(cells), matching_cells=len(cells) - mismatches,
                mismatching_cells=mismatches, cells=cells,
                evidence_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in sorted(source_paths)})


def render(report):
    lines = ['# AAAI manuscript result audit', '',
             f"Audited PDF: `{report['manuscript']['filename']}`. SHA-256: `{report['manuscript']['sha256']}`.", '',
             'Generated by `python -S scripts/audit_paper.py --write`. The manuscript is unchanged. '
             'Per-file CSV observations determine the core and SrcMarker numerators and denominators. '
             'ACW has aggregate evidence only. STONE metrics are recomputed from stored scores.', '',
             f"**{report['matching_cells']}/{report['checked_cells']} mapped numerical cells match; "
             f"{report['mismatching_cells']} differ.** This is a numerical mapping, not an end-to-end reproduction verdict. "
             'See [reproduction scope and remaining discrepancies](../docs/AAAI_REPRODUCTION.md).', '',
             '## Differences', '',
             '| Location | Configuration | Metric | Paper | Reproduced | Count |',
             '|---|---|---|---|---|---|']
    for c in report['cells']:
        if not c['matches']:
            lines.append(f"| {c['location']} | {c['configuration']} | {c['metric']} | {c['paper']} | "
                         f"{c['reproduced']} | {c['numerator']}/{c['denominator']} |")
    lines += ['', '## Complete mapped evidence', '',
              'Percentages are rounded to one decimal place. The 120 mapped entries include two '
              'not-applicable table cells. `None` denotes no eligible observations. '
              'A matching percentage does not validate a caption that gives a different denominator.', '',
              '| Location | Configuration | Metric | Paper | Reproduced | Count | Evidence |',
              '|---|---|---|---|---|---|---|']
    for c in report['cells']:
        count = f"{c['numerator']}/{c['denominator']}" if c['numerator'] is not None else 'n/a'
        lines.append(f"| {c['location']} | {c['configuration']} | {c['metric']} | {c['paper']} | "
                     f"{c['reproduced']} | {count} | [source](../{c['evidence']}) |")
    return '\n'.join(lines) + '\n'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--write', action='store_true', help='maintainer action to update the saved audit')
    mode.add_argument('--check', action='store_true', help='require the saved audit to match current evidence')
    p.add_argument('--strict', action='store_true', help='also fail when the paper numbers disagree')
    p.add_argument('--pdf', type=Path, help='optionally verify the identity of a local manuscript PDF')
    args = p.parse_args()
    report = build()
    if args.pdf and hashlib.sha256(args.pdf.read_bytes()).hexdigest() != report['manuscript']['sha256']:
        p.error('This is a different PDF; the saved claims do not apply')
    output = json.dumps(report, indent=2) + '\n'
    document = render(report)
    if args.write:
        REPORT.write_text(output)
        DOCUMENT.write_text(document)
    elif args.check:
        if REPORT.read_text() != output or DOCUMENT.read_text() != document:
            raise SystemExit('Saved paper audit is stale; regenerate with --write')
    else:
        directory = ROOT / 'run_outputs/paper_audit'
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'audit.json').write_text(output)
        (directory / 'audit.md').write_text(document)
    print(f"{report['status']}: {report['matching_cells']}/{report['checked_cells']} mapped cells match; "
          f"{report['mismatching_cells']} differ")
    if args.strict and report['mismatching_cells']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
