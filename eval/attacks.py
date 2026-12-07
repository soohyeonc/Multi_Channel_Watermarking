"""Attacks used in the evaluation.

Rename attacks replace variables with convention-ambiguous names. Each structural
attack rewrites every site of one channel to its canonical form, and
attack_struct_all applies all eight structural attacks in turn.
"""

import ast
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.ast_utils import extract_variables, rename_variables  # noqa: E402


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
