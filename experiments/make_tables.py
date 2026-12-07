"""Render the paper and supplement tables from the result files.

Reads results/main, results/behavior, results/srcmarker, results/stone, and results/baselines/acw,
and writes results/tables/tables.tex with one block per table, separated by
'%% <name>' markers. Every cell is exact-label recovery of the target.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / 'results'
cam = json.loads((RES / 'main' / 'cohorts.json').read_text())

T2_SETS = [('D32', 'D32'), ('D40_t2', 'D40'), ('D56_t2', 'D56'), ('D88', 'D88'), ('D152', 'D152')]
GEN_SETS = [('gpt41', 'GPT-4.1'), ('llama4', 'Llama-4')]
RENAMES = [('Rename 2', 'rename_2'), ('Rename 4', 'rename_4'), ('Rename 8', 'rename_8'), ('Rename 16', 'rename_16')]
STRUCT = [('aug\\_assign', 'aug_assign'), ('compare\\_dir', 'compare_dir'), ('equality\\_dir', 'equality_dir'),
          ('list\\_comp', 'list_comp'), ('ternary', 'ternary'), ('operand\\_order', 'operand_order'),
          ('empty\\_coll', 'empty_coll'), ('none\\_check', 'none_check')]
ACW_FILES = {'D32': 'acw_D32', 'D40': 'acw_D40', 'D56': 'acw_D56', 'D88': 'acw_D88', 'D152': 'acw_D152',
             'GPT-4.1': 'acw_gpt41_matched', 'Llama-4': 'acw_llama4_matched'}


def admitted(key):
    return [r for r in cam[key] if r['admitted']]


def cell(rows, key):
    """Exact-decoder accuracy over rows where the attack applies; returns (acc, n, n_admitted)."""
    vals = [r[key] for r in rows if r.get(key) is not None]
    return (100 * sum(vals) / len(vals) if vals else None, len(vals), len(rows))


def fmt(acc, n, n_adm, bold=False):
    if acc is None:
        return '--'
    s = f'{acc:.1f}'
    if bold:
        s = f'\\textbf{{{s}}}'
    if n < n_adm:
        s += '$^\\dagger$'
    return s


def matrix(sets, rows_spec, with_clean=True):
    """Rows of a per-attack matrix over cohort keys; bold marks the row maximum."""
    data = {k: admitted(k) for k, _ in sets}
    lines, dag = [], {}
    spec = ([('No attack', 'clean')] if with_clean else []) + rows_spec
    for label, key in spec:
        cells = [cell(data[k], key) for k, _ in sets]
        accs = [c[0] for c in cells if c[0] is not None]
        mx = max(accs) if accs else None
        out = []
        for (k, name), (acc, n, na) in zip(sets, cells):
            out.append(fmt(acc, n, na, bold=(key != 'clean' and acc is not None and acc == mx)))
            if acc is not None and n < na:
                dag.setdefault(label, []).append((name, n))
        lines.append(f'{label} & ' + ' & '.join(out) + ' \\\\')
    return data, lines, dag


def vpb(rows, bits=32):
    return sum(r['var_bits'] + r['struct_bits'] for r in rows) / len(rows) / bits


blocks = {}

# Cross-dataset analysis, t=2
data, body, dag = matrix(T2_SETS, RENAMES)
_, sbody, _ = matrix(T2_SETS, STRUCT, with_clean=False)
hdr = ' & '.join(f'${{D}}_{{{n[1:]}}}$ ({vpb(data[k]):.2f})' for k, n in T2_SETS)
ns = ', '.join(str(len(data[k])) for k, _ in T2_SETS)
dagtxt = '; '.join(f'{lab} $n{{=}}$' + ', '.join(f'{n} on ${{D}}_{{{nm[1:]}}}$' for nm, n in v) for lab, v in dag.items())
blocks['crossdataset'] = '\n'.join([
    '\\begin{tabular}{lrrrrr}', '\\toprule', f'Attack & {hdr} \\\\', '\\midrule', *body, '\\midrule', *sbody,
    '\\bottomrule', '\\end{tabular}',
    f'% n admitted per column: {ns}. Daggered cells: {dagtxt}'])

# Generated code, t=2
gdata, gbody, gdag = matrix(GEN_SETS, RENAMES)
_, gsbody, _ = matrix(GEN_SETS, STRUCT, with_clean=False)
ghdr = ' & '.join(f'{name} ({sum(r["var_bits"]+r["struct_bits"] for r in gdata[k])/len(gdata[k]):.1f} bits)' for k, name in GEN_SETS)
gdagtxt = '; '.join(f'{lab} $n{{=}}$' + ', '.join(f'{n} for {nm}' for nm, n in v) for lab, v in gdag.items())
blocks['llm_real'] = '\n'.join([
    '\\begin{tabular}{lrr}', '\\toprule', f'Attack & {ghdr} \\\\', '\\midrule', *gbody, '\\midrule', *gsbody,
    '\\bottomrule', '\\end{tabular}',
    f'% n admitted: ' + ', '.join(f'{name} {len(gdata[k])}' for k, name in GEN_SETS) + f'. Daggered: {gdagtxt}'])

# STONE table, ours column on D56 at t=8
d56 = admitted('D56')
stone_m = json.loads((RES / 'stone' / 'stone_metrics.json').read_text())
stone = {label: (f"{stone_m[key]['auroc']:.3f}", f"{stone_m[key]['tpr_at_fpr_1']:.1f}\\%", f"{stone_m[key]['tpr_at_fpr_5']:.1f}\\%")
         for label, key in [('No attack', 'no_attack')] + RENAMES[:3] + STRUCT}
lines = []
for item in [('No attack', 'clean')] + RENAMES[:3] + [None] + STRUCT:
    if item is None:
        lines.append('\\midrule')
        continue
    label, key = item
    acc, n, na = cell(d56, key)
    a, t1, t5 = stone[label]
    lines.append(f'{label} & {a} & {t1} & {t5} & {acc:.1f} \\\\')
blocks['stone'] = '\n'.join(lines) + f'\n% ours n={len(d56)} admitted D56 files at t=8'

# Graduated per-site attack
g = json.loads((RES / 'main' / 'graduated.json').read_text())
lines = []
for k, _ in [('D32', 0), ('D40', 0), ('D56', 0), ('D88', 0), ('D152', 0)]:
    rows = {r['pct']: r for r in g[k]['rows']}
    v = vpb(admitted(k if k in ('D32', 'D88', 'D152') else f'{k}_t2'))
    vals = [rows[p]['exact'] for p in (0, 10, 20, 30, 40)]
    lines.append(f'${{D}}_{{{k[1:]}}}$ & {rows[0]["tested"]} & {v:.2f} & ' + ' & '.join(f'{x:.1f}' for x in vals) + ' \\\\')
blocks['graduated'] = '\n'.join(lines)

# Dataset summary and capacity distribution, t=2 admission
import statistics as st
def pct(xs, q):
    xs = sorted(xs)
    i = (len(xs) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)
lines, dist = [], []
for k, name in T2_SETS + GEN_SETS:
    rows = admitted(k)
    tot = [r['var_bits'] + r['struct_bits'] for r in rows]
    nv = st.mean(r['var_bits'] / 2 for r in rows)
    ns_ = st.mean(r['struct_bits'] for r in rows)
    loc = st.mean(r['loc'] for r in rows)
    disp = f'${{D}}_{{{name[1:]}}}$' if name.startswith('D') else name
    lines.append(f'{disp} & {len(rows)} & {nv:.1f} & {ns_:.1f} & {st.mean(tot):.1f} & {loc:.1f} \\\\')
    dist.append(f'{disp} & {min(tot)} & {pct(tot,.25):.0f} & {st.median(tot):.0f} & {pct(tot,.75):.0f} & {max(tot)} & {st.pstdev(tot):.1f} \\\\')
blocks['datasets'] = '\n'.join(lines)
blocks['distribution'] = '\n'.join(dist)

# Timing
tm = json.loads((RES / 'main' / 'timing.json').read_text())
blocks['timing'] = '\n'.join(
    f"{v['t']} & ${{D}}_{{{k[1:]}}}$ & {v['n']} & {v['embed_ms'][0]} $\\pm$ {v['embed_ms'][1]} & {v['detect_ms'][0]} $\\pm$ {v['detect_ms'][1]} \\\\"
    for k, v in tm.items())

# LLM rewriting with behavior conditioning
rb = json.loads((RES / 'behavior' / 'behavior_rewrites_summary.json').read_text())
surv = {'gpt41': ('GPT-4.1', '0.0\\%'), 'gpt4omini': ('GPT-4o-mini', '0.4\\%'), 'qwen25': ('Qwen2.5-Coder-32B', '0.4\\%'),
        'qwen3': ('Qwen3-Coder-30B', '1.6\\%'), 'gpt35': ('GPT-3.5-turbo', '32.8\\%')}
blocks['llm_rewrite'] = '\n'.join(
    f"{name} & {s} & {rb[k]['behavior_preserved']}/{rb[k]['tested']} & {rb[k]['survival_preserved']} \\\\"
    for k, (name, s) in surv.items())

# Baseline comparison on shared files (needs run_srcmarker_admitted.py)
shared = {}
for k, name in T2_SETS + GEN_SETS:
    p = RES / 'srcmarker' / f'shared_{k}.json'
    if p.exists():
        shared[name] = json.loads(p.read_text())
acw = {name: json.loads((ROOT / f'results/baselines/acw/{f}.json').read_text())['results'] for name, f in ACW_FILES.items()}
if len(shared) == 7:
    order = ['D32', 'D40', 'D56', 'D88', 'D152', 'GPT-4.1', 'Llama-4']
    lines = []
    for name in order:
        s = shared[name]['shared_table']; a = acw[name]
        def b(x, y):
            return (f'\\textbf{{{x:.1f}}}' if x >= y else f'{x:.1f}', f'\\textbf{{{y:.1f}}}' if y >= x else f'{y:.1f}')
        sm0, o0 = b(s['no_attack']['srcmarker']['acc'], s['no_attack']['ours']['acc'])
        sm2, o2 = b(s['rename_2']['srcmarker']['acc'], s['rename_2']['ours']['acc'])
        disp = f'${{D}}_{{{name[1:]}}}$' if name.startswith('D') else name
        lines.append(f"{disp} & {shared[name]['shared']} & {100*a['no_attack']['acc']:.1f} & {sm0} & {o0} & {100*a['rename_2']['acc']:.1f} & {sm2} & {o2} \\\\")
    blocks['baseline_datasets'] = '\n'.join(lines)
    full = []
    for item in [('No attack', 'no_attack'), ('Rename 2', 'rename_2'), ('Rename 4', 'rename_4'), ('Rename 8', 'rename_8'), None] + STRUCT:
        if item is None:
            full.append('\\midrule')
            continue
        label, key = item
        acw_c = [f"{100*acw[n][key]['acc']:.1f}" for n in order[:5]]
        sm, ou = [], []
        for n in order[:5]:
            x = shared[n]['shared_table'][key]['srcmarker']['acc']; y = shared[n]['shared_table'][key]['ours']['acc']
            sm.append(f'\\textbf{{{x:.1f}}}' if x >= y else f'{x:.1f}')
            ou.append(f'\\textbf{{{y:.1f}}}' if y >= x else f'{y:.1f}')
        full.append(f'{label} & ' + ' & '.join(acw_c + sm + ou) + ' \\\\')
    blocks['baselines_full'] = '\n'.join(full) + '\n% shared n: ' + ', '.join(f"{n} {shared[n]['shared']}" for n in order)

# Paper Table 2: Table 2 redundancy settings
T2_MAIN = [('D32', 'D32'), ('D40', 'D40'), ('D56', 'D56'), ('D88', 'D88'), ('D152', 'D152')]
_, t2body, t2dag = matrix(T2_MAIN, RENAMES + [('Rename 32', 'rename_32')])
_, t2sbody, _ = matrix(T2_MAIN, STRUCT, with_clean=False)
blocks = {'paper_table2': '\n'.join(t2body + ['\\midrule'] + t2sbody) + '\n% n admitted: ' + ', '.join(
    str(len(admitted(k))) for k, _ in T2_MAIN) + '. Daggered: ' + '; '.join(
    f'{lab} ' + ', '.join(f'{nm} n={n}' for nm, n in v) for lab, v in t2dag.items()), **blocks}

# Paper Table 3: D32 shared files, ACW on its own sample
if 'D32' in shared:
    s3 = shared['D32']['shared_table']; a3 = acw['D32']
    rows3 = []
    for item in [('No attack', 'no_attack'), ('Rename 2', 'rename_2'), ('Rename 4', 'rename_4'), ('Rename 8', 'rename_8'), None] + STRUCT:
        if item is None:
            rows3.append('\\midrule')
            continue
        label, key = item
        vals = [100 * a3[key]['acc'], s3[key]['srcmarker']['acc'], s3[key]['ours']['acc']]
        mx = max(vals)
        rows3.append(f'{label} & ' + ' & '.join(f'\\textbf{{{v:.1f}}}' if v == mx else f'{v:.1f}' for v in vals) + ' \\\\')
    blocks = {'paper_table3': '\n'.join(rows3) + f"\n% shared n={shared['D32']['shared']}; ACW on its own 250-file sample", **blocks}


out = '\n\n'.join(f'%% {k}\n{v}' for k, v in blocks.items())
(RES / 'tables').mkdir(parents=True, exist_ok=True)
(RES / 'tables' / 'tables.tex').write_text(out + '\n')
print(out)
