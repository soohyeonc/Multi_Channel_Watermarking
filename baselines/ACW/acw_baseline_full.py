"""
Full ACW baseline — end-to-end implementation using Sourcery + autopep8.

ACW = Apply idempotent refactorings (rules 1-45); watermarked code is already
in fixed-point form so re-applying changes nothing; non-watermarked code gets
refactored (changes visible).

Pipeline per file:
  Embed: source → sourcery --fix → AST reorderings (36-39) → autopep8 (40-44)
         → tab convert (45) → watermarked
  Detect: apply same pipeline to received code; byte-identical to input ⇒ watermarked

This adapter applies the 45-rule pipeline described below. Its external
Sourcery service and pinned upstream AST helpers are required.

Usage:
    python baselines/ACW/acw_baseline_full.py --data data/D88.json --samples 250 \
        --out run_outputs/acw --prefix acw_D88
"""
import sys, os, hashlib, json, argparse, subprocess, tempfile, shutil, time, ast
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed

# Resolve repo root (../.. from baselines/ACW/) so core/ and eval/ are importable
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT))
sys.path.insert(0, str(_REPO_ROOT / 'eval'))
sys.path.insert(0, str(_REPO_ROOT / '.external' / 'acw'))

# Reuse our attack definitions (already parameterised)
from evaluation_mc_codenet import (
    attack_rename, attack_aug_assign, attack_compare_dir, attack_equality_dir,
    attack_list_comp, attack_ternary, attack_operand_order, attack_empty_coll,
    attack_none_check,
)


def _run(cmd, cwd=None, timeout=30):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout)
        if r.returncode:
            raise RuntimeError(f'{cmd[0]} failed: {r.stderr.strip()}')
        return True
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'{cmd[0]} timed out')


def check_dependencies():
    missing = [name for name in ('sourcery', 'autopep8') if shutil.which(name) is None]
    if missing:
        raise RuntimeError('Missing CLI tools: ' + ', '.join(missing) +
                           '; install requirements-acw.txt')
    try:
        import base_ast
    except ImportError as error:
        raise RuntimeError('Run scripts/fetch_acw_helpers.py and install requirements-acw.txt') from error
    for name in ('transform_operations_add', 'transform_operations_mult',
                 'transform_comparison_LG', 'transform_comparison_LGE'):
        if not callable(getattr(base_ast, name, None)):
            raise RuntimeError(f'Missing ACW helper {name}')


def _file_hash(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        h.update(f.read())
    return h.hexdigest()


_ACW_SOURCERY_RULES = [
    "remove-unnecessary-else", "hoist-statement-from-loop", "boolean-if-exp-identity",
    "list-comprehension", "remove-unnecessary-cast", "merge-comparisons",
    "sum-comprehension", "merge-list-append", "merge-nested-ifs",
    "avoid-builtin-shadow", "inline-immediately-returned-variable",
    "for-index-underscore", "simplify-constant-sum", "simplify-len-comparison",
    "comprehension-to-generator", "use-any", "reintroduce-else", "min-max-identity",
    "merge-duplicate-blocks", "square-identity", "move-assign-in-block",
    "merge-else-if-into-elif", "use-next", "swap-if-else-branches", "switch",
    "invert-any-all", "remove-redundant-if", "use-join", "for-append-to-extend",
    "hoist-similar-statement-from-if", "identity-comprehension",
    "merge-list-appends-into-extend", "use-dict-items",
    "remove-redundant-slice-index", "assign-if-exp",
]


def acw_apply_transforms(file_path: str) -> None:
    """Apply all ACW rules (1-45) in place to file_path."""
    # Rules 1-35: Sourcery, restricted to ACW's 35 refactorings (exactly) via --enable.
    cmd = ['sourcery', 'review', '--fix']
    for rule in _ACW_SOURCERY_RULES:
        cmd += ['--enable', rule]
    cmd.append(file_path)
    _run(cmd, timeout=60)

    # Rules 36-39: AST reorderings (operand/comparison swaps) — call directly
    # (their reorder_process wrapper has a bug in signature invocation)
    from base_ast import (transform_operations_add, transform_operations_mult,
                          transform_comparison_LG, transform_comparison_LGE)
    for fn in (transform_operations_add, transform_operations_mult,
               transform_comparison_LG, transform_comparison_LGE):
        fn(file_path)

    # Rules 40-44: autopep8
    for sel in ('E225,E226,E227,E228,E241,E242,E251,E252,E231', 'E27',
                'E123', 'W292', 'E301,E302,E305,E306'):
        _run(['autopep8', '--in-place', f'--select={sel}', file_path], timeout=30)

    # Rule 45: tab convert (indentation normalization via autopep8 E101/W191)
    _run(['autopep8', '--in-place', '--select=E101,W191', file_path], timeout=15)


_MAX_EMBED_ROUNDS = 5   # iterate until hash stabilises


def _apply_until_fixed(file_path: str, max_rounds: int = _MAX_EMBED_ROUNDS) -> str:
    """Apply ACW transforms repeatedly until hash converges, return final hash."""
    last_hash = _file_hash(file_path)
    for _ in range(max_rounds):
        acw_apply_transforms(file_path)
        new_hash = _file_hash(file_path)
        if new_hash == last_hash:
            return new_hash
        last_hash = new_hash
    return last_hash


def acw_embed(source: str) -> str | None:
    """Embed ACW watermark by applying transforms until fixed point."""
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, 'src.py')
        with open(p, 'w') as f:
            f.write(source)
        try:
            _apply_until_fixed(p)
            with open(p) as f:
                return f.read()
        except RuntimeError:
            raise
        except Exception:
            return None


def acw_detect(source: str) -> bool:
    """Return True if `source` is in ACW fixed-point form (watermarked).

    Detection rule: apply one round of transforms. If hash is unchanged,
    the code was already at a fixed point ⇒ watermarked.
    """
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, 'src.py')
        with open(p, 'w') as f:
            f.write(source)
        try:
            h_before = _file_hash(p)
            acw_apply_transforms(p)
            h_after = _file_hash(p)
            return h_before == h_after
        except RuntimeError:
            raise
        except Exception:
            return False


ATTACK_FNS = {
    'rename_2':      lambda s: attack_rename(s, 2),
    'rename_4':      lambda s: attack_rename(s, 4),
    'rename_8':      lambda s: attack_rename(s, 8),
    'aug_assign':    attack_aug_assign,
    'compare_dir':   attack_compare_dir,
    'equality_dir':  attack_equality_dir,
    'list_comp':     attack_list_comp,
    'ternary':       attack_ternary,
    'operand_order': attack_operand_order,
    'empty_coll':    attack_empty_coll,
    'none_check':    attack_none_check,
}
ATTACK_ORDER = ['rename_2', 'rename_4', 'rename_8',
                'aug_assign', 'compare_dir', 'equality_dir',
                'list_comp', 'ternary', 'operand_order',
                'empty_coll', 'none_check']


def process_one_file(args):
    file_id, source = args
    out = {'file_id': file_id}
    try:
        ast.parse(source)
    except Exception:
        return None

    try:
        wm = acw_embed(source)
        if wm is None:
            return None
    except RuntimeError:
        raise
    except Exception:
        return None

    out['fp_plain'] = int(acw_detect(source))
    out['no_attack'] = int(acw_detect(wm))

    for name in ATTACK_ORDER:
        try:
            attacked = ATTACK_FNS[name](wm)
            out[name] = int(acw_detect(attacked))
        except RuntimeError:
            raise
        except Exception:
            out[name] = 0
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--data')
    p.add_argument('--check-dependencies', action='store_true')
    p.add_argument('--samples', type=int, default=250)
    p.add_argument('--out', default='run_outputs/acw')
    p.add_argument('--prefix', default=None)
    p.add_argument('--workers', type=int, default=4)
    args = p.parse_args()
    check_dependencies()
    if args.check_dependencies:
        print('ACW dependencies available. Sourcery authentication is checked when transforms run.')
        return
    if not args.data:
        p.error('--data is required for evaluation')

    data_path = Path(args.data)
    ds_name = data_path.stem
    prefix = args.prefix or f'acw_{ds_name}'
    out_dir = Path(args.out); out_dir.mkdir(parents=True, exist_ok=True)

    with open(data_path) as f:
        data = json.load(f)

    items = list(data.items())[:args.samples]
    print(f'ACW baseline on {data_path}: {len(items)} files, {args.workers} workers', flush=True)

    tasks = [(fid, src) for fid, src in items if src]
    rows = []
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(process_one_file, t): t[0] for t in tasks}
        for i, fut in enumerate(as_completed(futs)):
            r = fut.result()
            if r is not None:
                rows.append(r)
            if (i + 1) % 25 == 0:
                elapsed = time.time() - t0
                eta = elapsed / (i+1) * (len(futs) - i - 1)
                print(f'  processed {i+1}/{len(futs)}  elapsed {elapsed:.0f}s  eta {eta:.0f}s', flush=True)

    # Aggregate
    N = len(rows)
    if not N:
        raise RuntimeError('No examples completed ACW embedding; verify Sourcery access and diagnostics')
    attack_keys = ['no_attack'] + ATTACK_ORDER
    agg = {k: sum(r[k] for r in rows) for k in attack_keys}
    fp_plain_total = sum(r.get('fp_plain', 0) for r in rows)

    result = {
        'dataset': str(data_path), 'n': N, 'n_attempted': len(items), 'n_skipped': len(items) - N,
        'fp_plain': fp_plain_total,
        'fp_plain_rate': fp_plain_total / N if N else 0,
        'results': {k: {'ok': agg[k], 'n': N, 'acc': agg[k] / N if N else 0}
                    for k in attack_keys},
        'total_seconds': time.time() - t0,
    }
    (out_dir / f'{prefix}.json').write_text(json.dumps(result, indent=2))
    print(f"\n=== ACW results — {ds_name} ({N} files) ===")
    for k in attack_keys:
        print(f'  {k:<15} {agg[k]:>4}/{N} = {agg[k]/N*100 if N else 0:>5.1f}%')
    print(f'  fp_plain         {fp_plain_total:>4}/{N} = {fp_plain_total/N*100 if N else 0:>5.1f}%')
    print(f'\nsaved → {out_dir / f"{prefix}.json"}')


if __name__ == '__main__':
    main()
