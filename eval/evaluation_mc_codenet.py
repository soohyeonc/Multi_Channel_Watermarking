"""
Multi-Channel CodeNet Watermark Evaluation

Attack types:
  rename_N       — rename first N variables
  aug_assign     — expand all AugAssign back to expanded form
  compare_dir    — normalize all > / >= comparisons to < / <=
  list_comp      — convert all list(genexpr) back to [x for x in]
  ternary        — convert all if-else blocks back to ternary assigns
  struct_all     — all 5 structural attacks combined
  combine_all    — struct_all + rename_4
  llm_refactor   — send to GPT-4.1 for refactoring (cached, first run costs API)

Usage:
    python evaluation_mc_codenet.py --data data/t2.json --samples 250 --t 2

    # Compact encoding (6-bit, 3 chars = 18-bit message):
    python evaluation_mc_codenet.py --data data/codenet_all.json --samples 250 --t 2 --msg-chars 3 --bits-per-char 6

    # Skip LLM attack:
    python evaluation_mc_codenet.py --data data/t2.json --samples 250 --t 2 --no-llm
"""

import sys, ast, copy, csv, argparse, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.watermarker_mc import MultiChannelWatermarker
from core.watermarker import Watermarker
from core.ecc import experiment_key
from core.ast_utils import (
    extract_variables, rename_variables,
    extend_single_word_variables, apply_convention, Convention,
)
from core.channels import normalize_structural, extract_structural_sites
from eval.attack_llm import attack_llm_refactor


# ── Attack implementations ────────────────────────────────────────────────────

def attack_rename(wm_src: str, n: int) -> str:
    """Rename first N variables to Obf_Var_N.

    Note: `Obf_Var_N` has both underscore and uppercase, so detect_convention()
    returns None → detect() treats those sites as RS ERASURES (not errors).
    RS t corrects up to 2t symbol erasures, so rename_r is within budget
    whenever r ≤ 2t. Consequently rename_2 and rename_4 tie at t=2 (both fit
    the 4-erasure budget); the cliff is between rename_4 and rename_8.
    Caps at available variable count — callers should gate by n_vars to avoid
    saturated "rename all" measurements."""
    if n == 0:
        return wm_src
    vars_ = [v for v in extract_variables(wm_src, embeddable_only=False)
             if not v.startswith('_')]
    n = min(n, len(vars_))
    if n == 0:
        return wm_src
    return rename_variables(wm_src, {v: f'Obf_Var_{i}' for i, v in enumerate(vars_[:n])})




def attack_aug_assign(wm_src: str) -> str:
    """Expand all AugAssign (x += y) back to Assign form (x = x + y)."""
    try:
        tree = ast.parse(wm_src)
    except SyntaxError:
        return wm_src

    class Expander(ast.NodeTransformer):
        def visit_AugAssign(self, node):
            self.generic_visit(node)
            if isinstance(node.target, ast.Name):
                new = ast.Assign(
                    targets=[ast.Name(id=node.target.id, ctx=ast.Store())],
                    value=ast.BinOp(
                        left=ast.Name(id=node.target.id, ctx=ast.Load()),
                        op=copy.copy(node.op),
                        right=node.value,
                    ),
                )
                ast.copy_location(new, node)
                return new
            return node

    tree = Expander().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


def attack_compare_dir(wm_src: str) -> str:
    """Normalize all > / >= comparisons to canonical < / <= form."""
    try:
        tree = ast.parse(wm_src)
    except SyntaxError:
        return wm_src

    class CompNorm(ast.NodeTransformer):
        def visit_Compare(self, node):
            self.generic_visit(node)
            if len(node.ops) == 1 and len(node.comparators) == 1:
                op = node.ops[0]
                if isinstance(op, ast.Gt):
                    new = ast.Compare(
                        left=node.comparators[0],
                        ops=[ast.Lt()],
                        comparators=[node.left],
                    )
                    ast.copy_location(new, node)
                    return new
                elif isinstance(op, ast.GtE):
                    new = ast.Compare(
                        left=node.comparators[0],
                        ops=[ast.LtE()],
                        comparators=[node.left],
                    )
                    ast.copy_location(new, node)
                    return new
            return node

    tree = CompNorm().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


def attack_equality_dir(wm_src: str) -> str:
    """Normalize all == / != comparisons to canonical operand order."""
    try:
        tree = ast.parse(wm_src)
    except SyntaxError:
        return wm_src

    class EqNorm(ast.NodeTransformer):
        def visit_Compare(self, node):
            self.generic_visit(node)
            if (len(node.ops) == 1 and len(node.comparators) == 1
                    and isinstance(node.ops[0], (ast.Eq, ast.NotEq))):
                left = node.left
                right = node.comparators[0]
                # Swap to put constant/simpler on left (canonical)
                lt = type(left).__name__
                rt = type(right).__name__
                if lt > rt or (lt == rt and lt != 'Name'
                               and ast.dump(left) > ast.dump(right)):
                    new = ast.Compare(
                        left=right,
                        ops=[copy.copy(node.ops[0])],
                        comparators=[left],
                    )
                    ast.copy_location(new, node)
                    return new
            return node

    tree = EqNorm().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


def attack_list_comp(wm_src: str) -> str:
    """Convert all list(genexpr) back to list comprehension [x for x in]."""
    try:
        tree = ast.parse(wm_src)
    except SyntaxError:
        return wm_src

    class ListNorm(ast.NodeTransformer):
        def visit_Call(self, node):
            self.generic_visit(node)
            if (isinstance(node.func, ast.Name) and node.func.id == 'list'
                    and len(node.args) == 1 and not node.keywords
                    and isinstance(node.args[0], ast.GeneratorExp)):
                gen = node.args[0]
                new = ast.ListComp(elt=gen.elt, generators=gen.generators)
                ast.copy_location(new, node)
                return new
            return node

    tree = ListNorm().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


def attack_ternary(wm_src: str) -> str:
    """Convert if-else blocks matching ternary pattern back to ternary assigns."""
    try:
        tree = ast.parse(wm_src)
    except SyntaxError:
        return wm_src

    def _try_ternary(node):
        if not isinstance(node, ast.If):
            return None
        if len(node.body) != 1 or len(node.orelse) != 1:
            return None
        body_s, else_s = node.body[0], node.orelse[0]
        if not (isinstance(body_s, ast.Assign) and isinstance(else_s, ast.Assign)):
            return None
        if len(body_s.targets) != 1 or len(else_s.targets) != 1:
            return None
        if not (isinstance(body_s.targets[0], ast.Name) and
                isinstance(else_s.targets[0], ast.Name)):
            return None
        if body_s.targets[0].id != else_s.targets[0].id:
            return None
        new = ast.Assign(
            targets=[ast.Name(id=body_s.targets[0].id, ctx=ast.Store())],
            value=ast.IfExp(test=node.test, body=body_s.value, orelse=else_s.value),
        )
        ast.copy_location(new, node)
        ast.fix_missing_locations(new)
        return new

    def _process_body(stmts):
        return [_try_ternary(s) or s for s in stmts]

    class TernaryNorm(ast.NodeTransformer):
        def visit_FunctionDef(self, node):
            self.generic_visit(node)
            node.body = _process_body(node.body)
            return node
        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_If(self, node):
            self.generic_visit(node)
            node.body   = _process_body(node.body)
            node.orelse = _process_body(node.orelse)
            return node

        def visit_For(self, node):
            self.generic_visit(node)
            node.body = _process_body(node.body)
            return node

        def visit_While(self, node):
            self.generic_visit(node)
            node.body = _process_body(node.body)
            return node

    tree = TernaryNorm().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


def attack_none_check(wm_src: str) -> str:
    """Normalize all == None / != None back to is None / is not None."""
    try:
        tree = ast.parse(wm_src)
    except SyntaxError:
        return wm_src

    class NoneNorm(ast.NodeTransformer):
        def visit_Compare(self, node):
            self.generic_visit(node)
            if (len(node.ops) == 1 and len(node.comparators) == 1
                    and isinstance(node.comparators[0], ast.Constant)
                    and node.comparators[0].value is None):
                op = type(node.ops[0])
                if op == ast.Eq:
                    return ast.Compare(left=node.left, ops=[ast.Is()],
                                       comparators=node.comparators)
                if op == ast.NotEq:
                    return ast.Compare(left=node.left, ops=[ast.IsNot()],
                                       comparators=node.comparators)
            return node

    tree = NoneNorm().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


def attack_empty_coll(wm_src: str) -> str:
    """Normalize all list() / dict() back to [] / {} literal form."""
    try:
        tree = ast.parse(wm_src)
    except SyntaxError:
        return wm_src

    class EmptyNorm(ast.NodeTransformer):
        def visit_Assign(self, node):
            self.generic_visit(node)
            if (len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name)
                    and node.value.func.id in ('list', 'dict')
                    and not node.value.args and not node.value.keywords):
                fname = node.value.func.id
                new_val = (ast.List(elts=[], ctx=ast.Load()) if fname == 'list'
                           else ast.Dict(keys=[], values=[]))
                new = ast.Assign(targets=node.targets, value=new_val)
                ast.copy_location(new, node)
                ast.fix_missing_locations(new)
                return new
            return node

    tree = EmptyNorm().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


def attack_operand_order(wm_src: str) -> str:
    """Normalize all reordered BinOps back to canonical (type-sorted) form."""
    try:
        tree = ast.parse(wm_src)
    except SyntaxError:
        return wm_src

    _COMM = {ast.Add, ast.Mult, ast.BitAnd, ast.BitOr, ast.BitXor}

    class BinOpNorm(ast.NodeTransformer):
        def visit_BinOp(self, node):
            self.generic_visit(node)
            if type(node.op) not in _COMM:
                return node
            lt = type(node.left).__name__
            rt = type(node.right).__name__
            if lt == rt == 'Name':
                return node  # skip Name+Name (rename-sensitive)
            if lt != rt:
                canonical = lt <= rt
            else:
                canonical = ast.dump(node.left) <= ast.dump(node.right)
            if not canonical:
                new = ast.BinOp(left=node.right, op=node.op, right=node.left)
                ast.copy_location(new, node)
                return new
            return node

    tree = BinOpNorm().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


def attack_struct_all(wm_src: str) -> str:
    """Normalize ALL structural channels back to canonical form."""
    src = attack_aug_assign(wm_src)
    src = attack_compare_dir(src)
    src = attack_equality_dir(src)
    src = attack_list_comp(src)
    src = attack_ternary(src)
    src = attack_none_check(src)
    src = attack_empty_coll(src)
    src = attack_operand_order(src)
    return src


def attack_combine_all(wm_src: str, n: int) -> str:
    """All structural channels normalized + rename N variables."""
    return attack_rename(attack_struct_all(wm_src), n)


# ── Dataset loader ────────────────────────────────────────────────────────────

def _load_dataset(data_path: Path):
    """Load dataset from a single JSON file.

    JSON format: {"problem/submission_id": "source code", ...}
    Returns entries round-robin across problems to avoid near-identical samples.
    Each yielded item is (file_id, source_code).
    """
    with open(data_path) as f:
        dataset = json.load(f)

    # Group by problem (key format: "p00012/s142326194")
    problems = {}
    for key, src in dataset.items():
        prob = key.split('/')[0]
        if prob not in problems:
            problems[prob] = []
        problems[prob].append((key, src))

    # Sort within each problem, sort problems by name
    for prob in problems:
        problems[prob].sort()
    sorted_probs = [problems[k] for k in sorted(problems)]

    if not sorted_probs:
        return

    # Round-robin: first submission from each problem, then second, etc.
    max_depth = max(len(subs) for subs in sorted_probs)
    for depth in range(max_depth):
        for subs in sorted_probs:
            if depth < len(subs):
                yield subs[depth]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _tally(results, key, success):
    if success:
        results[key]['ok'] += 1
    else:
        results[key]['fail'] += 1


def _acc(d, key):
    ok, fail = d[key]['ok'], d[key]['fail']
    tot = ok + fail
    return ok / tot if tot > 0 else 0.0


# ── Main evaluation ───────────────────────────────────────────────────────────

def evaluate(args):
    t_val       = args.t
    max_samples = args.samples
    data_path   = Path(args.data)
    use_llm     = not args.no_llm
    msg_chars   = args.msg_chars
    bits_per_char = args.bits_per_char
    llm_model   = getattr(args, 'llm_model', 'gpt-4.1')

    # Optional channel restriction for ablation studies
    enabled_channels = None
    if getattr(args, 'channels', None):
        from core.channels import ChannelType
        name_map = {ct.value: ct for ct in ChannelType if ct != ChannelType.VARIABLE}
        enabled_channels = {name_map[c] for c in args.channels if c in name_map}

    fixed_capacity = getattr(args, 'fixed_capacity', False)

    mc_wm   = MultiChannelWatermarker(t=t_val, msg_chars=msg_chars, bits_per_char=bits_per_char,
                                      enabled_channels=enabled_channels,
                                      fixed_capacity=fixed_capacity,
                                      code=getattr(args, 'code', 'compact'),
                                      key=experiment_key(args.curve),
                                      assignment=getattr(args, 'assignment', 'coverage'))
    orig_wm = Watermarker(t=t_val, key=experiment_key(args.curve))

    # LLM cache file (single JSON)
    llm_cache_path = Path(args.llm_cache) if args.llm_cache else Path(f'data/LLM/t{t_val}.json')

    print('=' * 72)
    print('  Multi-Channel Watermark Evaluation on CodeNet')
    print('=' * 72)
    msg_bits = msg_chars * bits_per_char
    enc_label = f'{msg_chars}c/{bits_per_char}b'
    print(f'  Dataset   : {data_path}')
    print(f'  Code      : {args.code}, t={t_val}, curve={args.curve}')
    print(f'  Encoding  : {enc_label} ({msg_bits}-bit message, {mc_wm.n_codeword_bits}-bit codeword)')
    print(f'  MC bits   : {mc_wm.n_codeword_bits}  |  Orig vars: {orig_wm.n_symbols}')
    print(f'  Samples   : {max_samples}')
    if use_llm:
        print(f'  LLM cache : {llm_cache_path}')
    else:
        print(f'  LLM       : disabled (--no-llm)')
    print()

    # ── Result counters ───────────────────────────────────────────────────
    ATTACKS = [
        'no_attack',
        'rename_2', 'rename_4', 'rename_8', 'rename_16', 'rename_32',
        'aug_assign', 'compare_dir', 'equality_dir', 'list_comp', 'ternary',
        'operand_order', 'empty_coll', 'none_check',
    ]
    if getattr(args, 'extended_attacks', False):
        ATTACKS.extend(['struct_all', 'combine_all'])
    if use_llm:
        ATTACKS.append('llm_refactor')

    ORIG_ATTACKS = ['no_attack', 'rename_2', 'rename_4', 'rename_8']

    mc_results   = {k: {'ok': 0, 'fail': 0} for k in ATTACKS}
    orig_results = {k: {'ok': 0, 'fail': 0} for k in ORIG_ATTACKS}

    # Per-channel names for CSV columns
    CHANNEL_NAMES = ['aug_assign', 'compare_dir', 'equality_dir',
                     'list_comp', 'ternary', 'operand_order', 'empty_coll', 'none_check']

    # Per-file rows for CSV
    csv_rows = []
    code_store = {}  # file_id → {original_src, watermarked_src}

    total = mc_skipped = orig_skipped = errors = no_attack_skipped = 0
    mc_capacity_bits   = []
    orig_capacity_vars = []

    for file_key, source in _load_dataset(data_path):
        if total >= max_samples:
            break
        file_id = file_key.split('/')[-1]  # e.g. "s142326194"
        try:
            if not source:
                continue

            # ── Capacity pre-check ────────────────────────────────────
            norm_src   = normalize_structural(source)
            ext_src, _ = extend_single_word_variables(norm_src)
            n_vars     = len(extract_variables(ext_src, embeddable_only=True))
            sites      = [s for s in extract_structural_sites(ext_src)
                          if s.channel in mc_wm.enabled_channels]
            n_struct   = len(sites)
            mc_bits    = n_vars * 2 + n_struct

            mc_capacity_bits.append(mc_bits)
            orig_capacity_vars.append(n_vars)

            if mc_bits < mc_wm.n_codeword_bits:
                mc_skipped += 1
                if n_vars < orig_wm.n_symbols:
                    orig_skipped += 1
                continue

            # Per-channel site counts
            ch_counts = {}
            for ch_name in CHANNEL_NAMES:
                ch_counts[ch_name] = sum(1 for s in sites if s.channel.value == ch_name)

            # ── Embed (MC) ────────────────────────────────────────────
            mc_src, manifest = mc_wm.embed(source, 'gpt4')

            def mc_run(attacked):
                r = mc_wm.detect(attacked)
                return r.success and r.recovered_name == 'gpt4'

            # No-attack precondition: skip files that can't round-trip cleanly.
            # Keep sampling until we have `max_samples` successes.
            if not mc_run(mc_src):
                no_attack_skipped += 1
                continue

            # All attacks — collect per-file results
            row = {
                'file': file_key,
                'file_id': file_id,
                'n_vars': n_vars,
                'n_struct': n_struct,
                'n_total_bits': mc_bits,
            }
            for ch_name in CHANNEL_NAMES:
                row[f'n_{ch_name}'] = ch_counts[ch_name]

            for atk in ATTACKS:
                # Rename attacks saturate when `n > n_vars` (attack_rename caps at
                # len(vars_)). Mark N/A so a file with only 12 vars doesn't silently
                # count toward rename_16 / rename_32 accuracy.
                if atk in ('rename_16', 'rename_32'):
                    need = int(atk.split('_')[1])
                    if n_vars < need:
                        row[f'mc_{atk}'] = ''
                        continue

                if atk == 'no_attack':
                    ok = mc_run(mc_src)
                elif atk == 'rename_2':
                    ok = mc_run(attack_rename(mc_src, 2))
                elif atk == 'rename_4':
                    ok = mc_run(attack_rename(mc_src, 4))
                elif atk == 'rename_8':
                    ok = mc_run(attack_rename(mc_src, 8))
                elif atk == 'rename_16':
                    ok = mc_run(attack_rename(mc_src, 16))
                elif atk == 'rename_32':
                    ok = mc_run(attack_rename(mc_src, 32))
                elif atk == 'aug_assign':
                    ok = mc_run(attack_aug_assign(mc_src))
                elif atk == 'compare_dir':
                    ok = mc_run(attack_compare_dir(mc_src))
                elif atk == 'equality_dir':
                    ok = mc_run(attack_equality_dir(mc_src))
                elif atk == 'list_comp':
                    ok = mc_run(attack_list_comp(mc_src))
                elif atk == 'ternary':
                    ok = mc_run(attack_ternary(mc_src))
                elif atk == 'operand_order':
                    ok = mc_run(attack_operand_order(mc_src))
                elif atk == 'empty_coll':
                    ok = mc_run(attack_empty_coll(mc_src))
                elif atk == 'none_check':
                    ok = mc_run(attack_none_check(mc_src))
                elif atk == 'struct_all':
                    ok = mc_run(attack_struct_all(mc_src))
                elif atk == 'combine_all':
                    ok = mc_run(attack_combine_all(mc_src, 4))
                elif atk == 'llm_refactor':
                    try:
                        attacked_llm = attack_llm_refactor(
                            mc_src, file_id=file_id, cache_path=llm_cache_path,
                            original_file=file_key, model=llm_model,
                            allow_api=args.allow_api)
                    except Exception as error:
                        raise SystemExit(f'LLM attack failed for {file_key}: {error}') from error
                    ok = mc_run(attacked_llm)
                else:
                    ok = False

                row[f'mc_{atk}'] = int(ok)

            # ── Embed (Original) ──────────────────────────────────────
            if n_vars >= orig_wm.n_symbols:
                orig_src, _ = orig_wm.embed(source, 'gpt4')
                for atk in ORIG_ATTACKS:
                    if atk == 'no_attack':
                        ok = orig_wm.detect(orig_src).success
                    elif atk == 'rename_2':
                        ok = orig_wm.detect(attack_rename(orig_src, 2)).success
                    elif atk == 'rename_4':
                        ok = orig_wm.detect(attack_rename(orig_src, 4)).success
                    elif atk == 'rename_8':
                        ok = orig_wm.detect(attack_rename(orig_src, 8)).success
                    else:
                        ok = False
                    row[f'orig_{atk}'] = int(ok)
            else:
                orig_skipped += 1
                for atk in ORIG_ATTACKS:
                    row[f'orig_{atk}'] = ''

            csv_rows.append(row)
            # Commit counters only after the entire row completed successfully.
            for atk in ATTACKS:
                if row.get(f'mc_{atk}') in (0, 1):
                    _tally(mc_results, atk, row[f'mc_{atk}'])
            for atk in ORIG_ATTACKS:
                if row.get(f'orig_{atk}') in (0, 1):
                    _tally(orig_results, atk, row[f'orig_{atk}'])

            # Store source code separately
            code_store[file_id] = {
                'original_src': source,
                'watermarked_src': mc_src,
            }

            total += 1
            if total % 50 == 0:
                print(f'  processed {total}/{max_samples}...', flush=True)

        except KeyboardInterrupt:
            print('  interrupted.')
            break
        except Exception as e:
            errors += 1
            if errors <= 3:
                print(f'  error: {e}')

    # ── Print results ─────────────────────────────────────────────────────
    print()
    print('=' * 72)
    print(f'  RESULTS  (t={t_val}, {total} files, {errors} errors, {no_attack_skipped} no-attack skipped)')
    print('=' * 72)
    print()

    # Sample integrity + n_vars distribution (relevant to rename_N saturation)
    if csv_rows:
        nv = sorted(r['n_vars'] for r in csv_rows)
        nv_min, nv_med, nv_max = nv[0], nv[len(nv)//2], nv[-1]
        n_scan_total = len(mc_capacity_bits) if mc_capacity_bits else 0
        print(f'  Sampled         : {total} successful / {n_scan_total} scanned / '
              f'{no_attack_skipped} no-attack resampled / {errors} errors')
        print(f'  Variables/file  : min={nv_min}  median={nv_med}  max={nv_max}')
        print()

    # Coverage
    if mc_capacity_bits:
        n_scan   = len(mc_capacity_bits)
        mc_cov   = sum(1 for b in mc_capacity_bits if b >= mc_wm.n_codeword_bits)
        orig_cov = sum(1 for v in orig_capacity_vars if v >= orig_wm.n_symbols)
        print(f'  Coverage ({n_scan} files scanned):')
        print(f'    MC   ({mc_wm.n_codeword_bits} bits) : {mc_cov}/{n_scan} ({mc_cov/n_scan:.1%})')
        print(f'    Orig ({orig_wm.n_symbols} vars)  : {orig_cov}/{n_scan} ({orig_cov/n_scan:.1%})')
        print(f'    Advantage : +{mc_cov - orig_cov} files ({(mc_cov-orig_cov)/n_scan:.1%})')
        print()

    # Attack results table
    W = 20
    print(f'  {"Attack":<{W}}  {"MC":>8}  {"n":>4}  {"Orig":>8}')
    print(f'  {"-"*(W+26)}')

    for key in ATTACKS:
        mc_n  = mc_results[key]['ok'] + mc_results[key]['fail']
        label = key.replace('_', ' ')
        mc_str = f'{_acc(mc_results, key):>7.1%}' if mc_n > 0 else f'{"N/A":>8}'

        if key in orig_results:
            orig_n = orig_results[key]['ok'] + orig_results[key]['fail']
            orig_a = _acc(orig_results, key) if orig_n > 0 else 0.0
            delta  = _acc(mc_results, key) - orig_a
            sign   = '+' if delta >= 0 else ''
            print(f'  {label:<{W}}  {mc_str}  {mc_n:>4}  {orig_a:>7.1%}  ({sign}{delta:.1%})')
        else:
            print(f'  {label:<{W}}  {mc_str}  {mc_n:>4}')

    print()

    # Compute averages from embedded files (csv_rows)
    avg_vars = avg_struct = avg_total_bits = 0.0
    avg_ch = {ch: 0.0 for ch in CHANNEL_NAMES}
    if csv_rows:
        avg_vars       = sum(r['n_vars']       for r in csv_rows) / len(csv_rows)
        avg_struct     = sum(r['n_struct']      for r in csv_rows) / len(csv_rows)
        avg_total_bits = sum(r['n_total_bits']  for r in csv_rows) / len(csv_rows)
        for ch in CHANNEL_NAMES:
            avg_ch[ch] = sum(r[f'n_{ch}'] for r in csv_rows) / len(csv_rows)

    print(f'  Avg vars: {avg_vars:.1f}  Avg struct: {avg_struct:.1f}  '
          f'Avg total bits: {avg_total_bits:.1f}')
    for ch in CHANNEL_NAMES:
        print(f'    {ch}: {avg_ch[ch]:.1f}', end='')
    print()

    # Save CSV (per-file results) + code JSON (source code)
    prefix = args.prefix or f't{t_val}'

    if args.out:
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)

        # CSV with per-file details
        csv_path = out_dir / f'{prefix}_results.csv'
        if csv_rows:
            fieldnames = list(csv_rows[0].keys())
            with open(csv_path, 'w', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(csv_rows)
            print(f'  CSV   → {csv_path}  ({len(csv_rows)} rows)')

        # Source code JSON (original + watermarked per file)
        code_path = out_dir / f'{prefix}_code.json'
        with open(code_path, 'w') as f:
            json.dump(code_store, f, indent=2)
        print(f'  Code  → {code_path}')

        # Summary JSON (aggregate results)
        n_scan   = len(mc_capacity_bits) if mc_capacity_bits else 0
        mc_cov   = sum(1 for b in mc_capacity_bits if b >= mc_wm.n_codeword_bits)
        orig_cov = sum(1 for v in orig_capacity_vars if v >= orig_wm.n_symbols)

        summary_data = {
            'config':       vars(args),
            'total':        total,
            'errors':       errors,
            'no_attack_skipped': no_attack_skipped,
            'n_scanned':    n_scan,
            'coverage_mc':  mc_cov / n_scan if n_scan else 0,
            'coverage_orig': orig_cov / n_scan if n_scan else 0,
            'advantage':    (mc_cov - orig_cov) / n_scan if n_scan else 0,
            'avg_vars':     round(avg_vars, 1),
            'avg_struct':   round(avg_struct, 1),
            'avg_total_bits': round(avg_total_bits, 1),
            'avg_per_channel': {ch: round(avg_ch[ch], 1) for ch in CHANNEL_NAMES},
            'mc_results':   mc_results,
            'orig_results': orig_results,
        }

        summary_path = out_dir / f'{prefix}_summary.json'
        with open(summary_path, 'w') as f:
            json.dump(summary_data, f, indent=2)
        print(f'  Summary → {summary_path}')

        # Append row to combined summary CSV
        summary_csv_path = out_dir / f't{t_val}_summary_all.csv'
        summary_row = {
            'dataset': str(data_path),
            'prefix': prefix,
            'n_samples': total,
            'n_errors': errors,
            'avg_vars': round(avg_vars, 1),
            'avg_struct': round(avg_struct, 1),
            'avg_total_bits': round(avg_total_bits, 1),
        }
        for ch in CHANNEL_NAMES:
            summary_row[f'avg_{ch}'] = round(avg_ch[ch], 1)
        summary_row['coverage_mc'] = round(mc_cov / n_scan * 100, 1) if n_scan else 0
        summary_row['coverage_orig'] = round(orig_cov / n_scan * 100, 1) if n_scan else 0
        summary_row['advantage'] = round((mc_cov - orig_cov) / n_scan * 100, 1) if n_scan else 0
        for atk in ATTACKS:
            summary_row[f'mc_{atk}'] = round(_acc(mc_results, atk) * 100, 1)
        for atk in ORIG_ATTACKS:
            summary_row[f'orig_{atk}'] = round(_acc(orig_results, atk) * 100, 1)

        write_header = not summary_csv_path.exists()
        with open(summary_csv_path, 'a', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(summary_row.keys()))
            if write_header:
                writer.writeheader()
            writer.writerow(summary_row)
        print(f'  Summary CSV → {summary_csv_path}  (appended)')

    if not total:
        raise SystemExit('No examples completed evaluation; inspect capacity, skips, and errors above.')


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description='Multi-channel watermark evaluation on CodeNet',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument('--data',      default='data/D32.json',
                        help='Path to dataset JSON file')
    parser.add_argument('--t',         type=int, default=2,
                        help='Redundancy parameter for the selected code')
    parser.add_argument('--samples',   type=int, default=250,
                        help='Max files to process')
    parser.add_argument('--out',       default='run_outputs/attack_sweep',
                        help='Output directory for CSV + JSON results')
    parser.add_argument('--prefix',    default=None,
                        help='Output file prefix (default: t{t})')
    parser.add_argument('--no-llm',    action='store_true',
                        help='Skip LLM refactoring attack')
    parser.add_argument('--allow-api', action='store_true',
                        help='Explicitly permit fresh API generation on cache misses')
    parser.add_argument('--extended-attacks', action='store_true',
                        help='Include struct_all and combine_all, as in archived LLM sweeps')
    parser.add_argument('--curve', choices=['legacy', 'secp256k1'], default='legacy',
                        help='legacy reproduces archived experiments; secp256k1 is a new configuration')
    parser.add_argument('--assignment', choices=['coverage', 'uniform_legacy'], default='coverage',
                        help='coverage for main sweeps; uniform_legacy for archived LLM sweeps')
    parser.add_argument('--llm-cache', default=None,
                        help='LLM cache JSON file (default: data/LLM/t{t}.json)')
    parser.add_argument('--llm-model', default='gpt-4.1',
                        help='LLM model for refactoring attack (default: gpt-4.1; use qwen2.5-coder:32b for Ollama)')
    parser.add_argument('--msg-chars', type=int, default=4,
                        help='Number of characters in message (3 or 4)')
    parser.add_argument('--bits-per-char', type=int, default=6,
                        help='Bits per character (6=compact, 8=ASCII)')
    parser.add_argument('--channels', nargs='+', default=None,
                        help='Restrict to specific structural channels for ablation '
                             '(e.g. --channels aug_assign compare_dir equality_dir list_comp ternary)')
    parser.add_argument('--fixed-capacity', action='store_true',
                        help='Use exactly n_codeword_bits sites (1 vote/bit) instead of all-site spread-spectrum')
    parser.add_argument('--code', choices=['compact', 'rs16'], default='compact',
                        help='Error-correction code: "compact" = random binary linear (4t check bits, ~2t-1 erasures); '
                             '"rs16" = Reed-Solomon over GF(16) (8t check bits, provable 2t erasures, t in {2,4})')
    args = parser.parse_args()
    evaluate(args)


if __name__ == '__main__':
    main()
