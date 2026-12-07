"""Shared configuration for the paper's experiments.

Every experiment uses the evaluation configuration reported in the paper: the
guarded embedder, the exact compact decoder, the coverage assignment profile,
and the fixed evaluation key of the replay configuration (``curve='legacy'``,
scalar 7). The library default key is secp256k1; selecting it gives a
different keyed assignment and therefore different per-file outcomes.
"""
import ast
import hashlib
import json
import random
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.watermarker_mc import MultiChannelWatermarker  # noqa: E402
from core.ecc import experiment_key  # noqa: E402
from core.ast_utils import extract_variables, rename_variables, apply_convention, Convention  # noqa: E402
from eval import attacks as A  # noqa: E402

RESULTS = ROOT / 'results'
LABEL = 'gpt4'
EVAL_KEY = ('legacy', 7)
WRONG_KEYS = (11, 23, 999)

# Evaluation sets: the five CodeNet buckets at their Table 2 redundancy, the two
# t=2 variants used by the cross-dataset analysis, and the two generated sets.
SETS = json.loads((ROOT / 'data/cohorts/evaluation_sets.json').read_text())
TABLE2_SETS = ('D32', 'D40', 'D56', 'D88', 'D152', 'gpt41', 'llama4')
T2_SETS = ('D32', 'D40_t2', 'D56_t2', 'D88', 'D152', 'gpt41', 'llama4')
POOLS = {b: f'data/{b}.json' for b in ('D32', 'D40', 'D56', 'D88', 'D152')}
POOLS.update(gpt41='data/llm_generated/gpt41_matched.json', llama4='data/llm_generated/llama4_matched.json')

RENAMES = ['rename_2', 'rename_4', 'rename_8', 'rename_16', 'rename_32']
STRUCTURAL = ['aug_assign', 'compare_dir', 'equality_dir', 'list_comp', 'ternary',
              'operand_order', 'empty_coll', 'none_check']
ATTACKS = RENAMES + STRUCTURAL


def quiet():
    warnings.filterwarnings('ignore', message='Requested .*points but curve order')
    warnings.filterwarnings('ignore', category=SyntaxWarning)


def watermarker(t, scalar=EVAL_KEY[1], guards=True):
    return MultiChannelWatermarker(t=t, code='compact', key=experiment_key(EVAL_KEY[0], scalar),
                                   assignment='coverage', guards=guards)


def load_set(name):
    """Return (t, [(entry, source)]) for an evaluation set, in its frozen order."""
    spec = SETS[name]
    data = json.loads((ROOT / spec['source']).read_text())
    return spec['t'], [(e, data[e['file']]) for e in spec['files']]


def is_ok(wm, src, label=LABEL):
    r = wm.detect(src)
    return bool(r.success and r.recovered_name == label)


def apply_attack(marked, name):
    if name.startswith('rename_'):
        return A.attack_rename(marked, int(name.split('_')[1]))
    return getattr(A, 'attack_' + name)(marked)


def seeded_rng(file_key, tag):
    return random.Random(int(hashlib.sha256(f'{file_key}:{tag}'.encode()).hexdigest()[:16], 16))


def write_json(path, obj, indent=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=indent) + '\n')


# ── Keyless canonicalization and carrier-free edits ──────────────────────────

def snake_all(src):
    """Rename every variable to its snake_case form."""
    vars_ = [v for v in extract_variables(src, embeddable_only=False) if not v.startswith('_')]
    m = {v: apply_convention(v, Convention.snake_case) for v in vars_}
    m = {k: v for k, v in m.items() if k != v}
    return rename_variables(src, m) if m else src


def canon_full(src):
    """Keyless normalization of every structural site and every variable name."""
    return snake_all(A.attack_struct_all(src))


def _stmt(code):
    return ast.parse(code).body[0]


def _first_function(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return node
    return None


def _bodies(tree):
    out = []
    for node in ast.walk(tree):
        for field in ('body', 'orelse', 'finalbody'):
            b = getattr(node, field, None)
            if isinstance(b, list) and b and isinstance(b[0], ast.stmt):
                out.append(b)
    return out


def insert_at_function_start(src, code):
    """Insert one statement at the start of the first function, or of the module."""
    tree = ast.parse(src)
    fn = _first_function(tree)
    (fn.body if fn else tree.body).insert(0, _stmt(code))
    return ast.unparse(ast.fix_missing_locations(tree))


def insert_every_function(src, code):
    tree = ast.parse(src)
    tree.body.insert(0, _stmt(code))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.body.insert(0, _stmt(code))
    return ast.unparse(ast.fix_missing_locations(tree))


def insert_random(src, code, file_key, tag):
    tree = ast.parse(src)
    rng = seeded_rng(file_key, tag)
    body = rng.choice(_bodies(tree))
    body.insert(rng.randint(0, len(body)), _stmt(code))
    return ast.unparse(ast.fix_missing_locations(tree))


def prepend_module(src, code):
    tree = ast.parse(src)
    tree.body.insert(0, _stmt(code))
    return ast.unparse(ast.fix_missing_locations(tree))


def reorder_imports(src):
    """Reverse the order of top-level import statements; None if fewer than two."""
    tree = ast.parse(src)
    idx = [i for i, s in enumerate(tree.body) if isinstance(s, (ast.Import, ast.ImportFrom))]
    if len(idx) < 2:
        return None
    stmts = [tree.body[i] for i in idx]
    for i, s in zip(idx, reversed(stmts)):
        tree.body[i] = s
    return ast.unparse(tree)
