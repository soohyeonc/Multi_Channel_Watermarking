"""
Sanity check that switching the ECC key from the toy curve (p=127, order=101)
to secp256k1 does not change the aggregate watermark evaluation numbers.

Runs a small subset (N=50 D_32 files, t=2, selected attacks) with each curve
and compares accuracy.

Usage:
    python eval/validate_secp256k1.py
"""
import sys, ast, random, time
from pathlib import Path
import json

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.watermarker_mc import MultiChannelWatermarker
from core.ecc import toy_key, secp256k1_key
from core.ast_utils import extract_variables, rename_variables
from core.channels import normalize_structural


N_SAMPLES = 250
MSG = 'gpt4'
T_VAL = 2


def attack_rename(src, n):
    vars_ = [v for v in extract_variables(src, embeddable_only=False)
             if not v.startswith('_')]
    n = min(n, len(vars_))
    if n == 0:
        return src
    return rename_variables(src, {v: f'Obf_Var_{i}' for i, v in enumerate(vars_[:n])})


def attack_compare_dir(src):
    # Flip all > to < and >= to <= via parsing/unparsing
    tree = ast.parse(src)
    class Flip(ast.NodeTransformer):
        def visit_Compare(self, node):
            self.generic_visit(node)
            new_ops, new_comps, left = [], [], node.left
            for op, comp in zip(node.ops, node.comparators):
                if isinstance(op, ast.Gt):
                    left, comp = comp, left
                    new_ops.append(ast.Lt())
                elif isinstance(op, ast.GtE):
                    left, comp = comp, left
                    new_ops.append(ast.LtE())
                else:
                    new_ops.append(op)
                new_comps.append(comp)
            node.left = left
            node.ops = new_ops
            node.comparators = new_comps
            return node
    try:
        return ast.unparse(Flip().visit(tree))
    except Exception:
        return src


def run_pipeline(wm, src, attack_fn=None):
    """Returns 1 if detect(attack(embed(src))) == MSG, else 0."""
    try:
        wm_src, _manifest = wm.embed(src, MSG)
    except Exception:
        return None  # skip: capacity or parse failure
    if attack_fn is not None:
        attacked = attack_fn(wm_src)
    else:
        attacked = wm_src
    try:
        result = wm.detect(attacked)
    except Exception:
        return 0
    return 1 if (result.success and result.recovered_name == MSG) else 0


def evaluate(wm, samples, attacks):
    """Returns dict of attack_name -> accuracy (float in [0,1])."""
    results = {name: [] for name in attacks}
    for src in samples:
        for name, attack_fn in attacks.items():
            r = run_pipeline(wm, src, attack_fn)
            if r is not None:
                results[name].append(r)
    return {name: (sum(r) / len(r) if r else 0.0) for name, r in results.items()}


def main():
    random.seed(42)
    data = json.load(open(Path(__file__).resolve().parent.parent / 'data' / 'D32.json'))
    keys = sorted(data.keys())
    sample_keys = random.sample(keys, min(N_SAMPLES, len(keys)))
    samples = [data[k] for k in sample_keys]
    print(f'sampled {len(samples)} files from D_32')

    attacks = {
        'no_attack'    : None,
        'rename_2'     : lambda s: attack_rename(s, 2),
        'rename_4'     : lambda s: attack_rename(s, 4),
        'compare_dir'  : attack_compare_dir,
    }

    for label, key_fn in [('toy (p=127)', toy_key), ('secp256k1', secp256k1_key)]:
        print(f'\n=== {label} ===')
        t0 = time.time()
        wm = MultiChannelWatermarker(t=T_VAL, key=key_fn())
        results = evaluate(wm, samples, attacks)
        dt = time.time() - t0
        print(f'  wall time: {dt:.1f}s')
        for name, acc in results.items():
            print(f'  {name:15s}: {acc*100:5.1f}%')


if __name__ == '__main__':
    main()
