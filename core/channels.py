"""
Multi-channel watermark encoding.

STATEMENT-LEVEL channels (may restructure AST body):
    AugAssignChannel   — x = x + y  ↔  x += y               (1 bit) SAFE
    NestedCondChannel  — if a and b ↔ if a: if b:            (1 bit) UNSAFE
    ElseReturnChannel  — if c: return; stmts ↔ ...else: stmts(1 bit) UNSAFE

EXPRESSION-LEVEL channels (swap within a node, no restructuring):
    CompareDirChannel  — x < y  ↔  y > x                     (1 bit) SAFE
    OperandOrderChannel — a + b  ↔  b + a                    (1 bit) SAFE

CRITICAL: All phases (extract, transform, read) use the same unified DFS
walker so counters stay synchronized.  Expression-level sites are collected
by walking all sub-expressions of each statement after the statement-level
classification.
"""

from __future__ import annotations

import ast
import copy
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional

from . import guards as _G


# ── Site descriptor ──────────────────────────────────────────────────────────

class ChannelType(Enum):
    VARIABLE      = "variable"        # 2 bits (naming convention)
    AUG_ASSIGN    = "aug_assign"      # 1 bit  — statement level
    NESTED_COND   = "nested_cond"     # 1 bit  — statement level (unsafe)
    ELSE_RETURN   = "else_return"     # 1 bit  — statement level (unsafe)
    COMPARE_DIR   = "compare_dir"     # 1 bit  — expression level
    EQUALITY_DIR  = "equality_dir"    # 1 bit  — expression level (SAFE)
    OPERAND_ORDER = "operand_order"   # 1 bit  — expression level (SAFE)
    LIST_COMP     = "list_comp"       # 1 bit  — statement level (SAFE)
    TERNARY       = "ternary"         # 1 bit  — statement level (SAFE)
    NONE_CHECK    = "none_check"      # 1 bit  — expression level (SAFE) x is None ↔ x == None
    EMPTY_COLL    = "empty_coll"      # 1 bit  — statement level (SAFE) x=[] ↔ x=list()


@dataclass
class Site:
    """One embeddable location in the source code."""
    channel:    ChannelType
    bit_width:  int          # 1 for structural
    node_index: int          # position in the DFS walk (for ordering)
    identifier: str          # human-readable ID for debugging


# ══════════════════════════════════════════════════════════════════════════════
# AST helpers
# ══════════════════════════════════════════════════════════════════════════════

_BINOP_TO_AUG = {
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv,
    ast.Mod, ast.Pow, ast.BitOr, ast.BitAnd, ast.BitXor,
    ast.LShift, ast.RShift,
}

_EXIT_TYPES = (ast.Return, ast.Break, ast.Continue, ast.Raise)

# Commutative operators for operand reordering
_COMMUTATIVE_OPS = {ast.Add, ast.Mult, ast.BitAnd, ast.BitOr, ast.BitXor}

# Flippable comparison operators (asymmetric ones)
_CMP_FLIP = {
    ast.Lt:  ast.Gt,   ast.Gt:  ast.Lt,
    ast.LtE: ast.GtE,  ast.GtE: ast.LtE,
}
# Canonical = Lt or LtE
_CMP_CANONICAL = {ast.Lt, ast.LtE}
_CMP_ALTERNATIVE = {ast.Gt, ast.GtE}


# ── AugAssign ────────────────────────────────────────────────────────────────

def _is_augmentable_assign(node: ast.AST) -> bool:
    if not isinstance(node, ast.Assign): return False
    if len(node.targets) != 1: return False
    t = node.targets[0]
    if not isinstance(t, ast.Name): return False
    v = node.value
    if not isinstance(v, ast.BinOp): return False
    if not isinstance(v.left, ast.Name): return False
    if v.left.id != t.id: return False
    if type(v.op) not in _BINOP_TO_AUG: return False
    return _G.allow_augmentable_assign(node) if _G.is_active() else True

def _is_aug_assign_node(node: ast.AST) -> bool:
    if not (isinstance(node, ast.AugAssign)
            and isinstance(node.target, ast.Name)
            and type(node.op) in _BINOP_TO_AUG):
        return False
    return _G.allow_aug_assign_node(node) if _G.is_active() else True


# ── NestedCond ───────────────────────────────────────────────────────────────

def _is_splittable_merged(node: ast.AST) -> bool:
    if not isinstance(node, ast.If): return False
    t = node.test
    if not isinstance(t, ast.BoolOp): return False
    if not isinstance(t.op, ast.And): return False
    if len(t.values) != 2: return False
    return True

def _is_mergeable_nested(node: ast.AST) -> bool:
    if _G.is_active(): return False  # disabled channel: no normalization under guards
    if not isinstance(node, ast.If): return False
    if node.orelse: return False
    if len(node.body) != 1: return False
    return isinstance(node.body[0], ast.If)


# ── ElseReturn ───────────────────────────────────────────────────────────────

def _has_exit_in_body(body: list) -> bool:
    return bool(body) and isinstance(body[-1], _EXIT_TYPES)

def _is_removable_else(node: ast.AST) -> bool:
    if _G.is_active(): return False  # disabled channel: no normalization under guards
    if not isinstance(node, ast.If): return False
    if not node.orelse: return False
    if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If): return False
    if not _has_exit_in_body(node.body): return False
    return True

def _is_addable_else(node: ast.AST, parent_body: list, idx: int) -> bool:
    if not isinstance(node, ast.If): return False
    if node.orelse: return False
    if not _has_exit_in_body(node.body): return False
    if idx + 1 >= len(parent_body): return False
    return True


# ── CompareDir ───────────────────────────────────────────────────────────────

def _is_flippable_compare(node: ast.AST) -> bool:
    """
    Check if node is a Compare with a single flippable operator (<, >, <=, >=)
    where both sides are non-constant.
    """
    if not isinstance(node, ast.Compare): return False
    if len(node.ops) != 1: return False        # no chained comparisons
    if len(node.comparators) != 1: return False
    op_type = type(node.ops[0])
    if op_type not in _CMP_FLIP: return False  # skip == and !=
    # Both sides must be non-constant to avoid unnatural "10 > x"
    left = node.left
    right = node.comparators[0]
    if isinstance(left, ast.Constant) and isinstance(right, ast.Constant):
        return False  # constant == constant, useless
    return True

def _compare_is_canonical(node: ast.Compare) -> bool:
    """Canonical = uses < or <=."""
    return type(node.ops[0]) in _CMP_CANONICAL

def _flip_compare(node: ast.Compare) -> ast.Compare:
    """Swap left/right and flip operator."""
    old_op = node.ops[0]
    new_op_type = _CMP_FLIP[type(old_op)]
    new_cmp = ast.Compare(
        left=node.comparators[0],
        ops=[new_op_type()],
        comparators=[node.left],
    )
    ast.copy_location(new_cmp, node)
    return new_cmp


# ── EqualityDir ──────────────────────────────────────────────────────────────
# Canonical (bit=0): operands in canonical order (by AST type name, then dump)
# Alternative (bit=1): operands swapped
# Uses same ordering logic as OperandOrder: different top-level types → safe,
# Name+Name → SKIP (renaming could change order).

_EQ_OPS = {ast.Eq, ast.NotEq}

def _is_swappable_equality(node: ast.AST) -> bool:
    """Check if node is == or != with a single comparator, swappable operands."""
    if not isinstance(node, ast.Compare): return False
    if len(node.ops) != 1: return False
    if len(node.comparators) != 1: return False
    if type(node.ops[0]) not in _EQ_OPS: return False
    left = node.left
    right = node.comparators[0]
    # Both constant → useless
    if isinstance(left, ast.Constant) and isinstance(right, ast.Constant):
        return False
    # None comparisons claimed by NONE_CHECK channel
    if isinstance(right, ast.Constant) and right.value is None: return False
    if isinstance(left,  ast.Constant) and left.value  is None: return False
    # Restrict to different-type operands only (same as OperandOrder).
    # Same-type (BinOp+BinOp, etc.) uses dump comparison which can become
    # unstable after nested swaps — see _is_reorderable_binop docstring.
    left_type = type(left).__name__
    right_type = type(right).__name__
    if left_type != right_type:
        return True
    # Same type → SKIP (ordering can become unstable after nested swaps)
    return False

def _equality_is_canonical(node: ast.Compare) -> bool:
    """Canonical = left operand type name <= right operand type name."""
    left_type = type(node.left).__name__
    right_type = type(node.comparators[0]).__name__
    return left_type <= right_type

def _swap_equality(node: ast.Compare) -> ast.Compare:
    """Swap left and right operands (keep same operator)."""
    new = ast.Compare(
        left=node.comparators[0],
        ops=[copy.copy(node.ops[0])],
        comparators=[node.left],
    )
    ast.copy_location(new, node)
    return new


# ── OperandOrder ─────────────────────────────────────────────────────────────

def _is_reorderable_binop(node: ast.AST) -> bool:
    """
    Check if node is a BinOp with a commutative operator where
    swapping left/right produces a different but semantically equivalent AST.

    CRITICAL: Only include sites where the canonical ordering is
    STABLE under nested operand swaps.  When a child BinOp is swapped
    its ast.dump changes, which can flip the dump comparison of its
    parent BinOp, making detection unreliable.

    Safe criterion: different top-level AST types only (e.g., BinOp+Constant,
    Name+Constant, BinOp+Name).  Type names are invariant to child swaps,
    so the canonical ordering never changes after embedding.

    Excluded:
      - Name+Name: variable renaming changes ordering.
      - Same non-Name types (BinOp+BinOp, Call+Call, …): child-swap
        can change ast.dump, making the parent's canonical ordering unstable.
    """
    if not isinstance(node, ast.BinOp): return False
    if type(node.op) not in _COMMUTATIVE_OPS: return False
    left_type = type(node.left).__name__
    right_type = type(node.right).__name__
    # Different top-level types → safe (type name determines order, stable)
    if left_type != right_type:
        return _G.allow_binop(node) if _G.is_active() else True
    # Same type → SKIP (ordering can become unstable after nested swaps)
    return False

def _binop_is_canonical(node: ast.BinOp) -> bool:
    """
    Canonical = left operand's type name <= right operand's type name.
    Only called for reorderable BinOps (different-type operands per
    _is_reorderable_binop), so the same-type branch is never reached.
    """
    left_type = type(node.left).__name__
    right_type = type(node.right).__name__
    return left_type <= right_type

def _swap_binop(node: ast.BinOp) -> ast.BinOp:
    """Swap left and right operands."""
    new = ast.BinOp(
        left=node.right,
        op=copy.copy(node.op),
        right=node.left,
    )
    ast.copy_location(new, node)
    return new


# ── NoneCheck ────────────────────────────────────────────────────────────────
# Canonical (bit=0): x is None / x is not None   (PEP 8 preferred)
# Alternative (bit=1): x == None / x != None
# Expression-level: both forms are ast.Compare nodes → DFS-safe.
# Priority: classified BEFORE equality_dir to claim None comparisons.

_NONE_IS_OPS = {ast.Is, ast.IsNot}
_NONE_EQ_OPS = {ast.Eq, ast.NotEq}
_NONE_EQ_TO_IS = {ast.Eq: ast.Is, ast.NotEq: ast.IsNot}
_NONE_IS_TO_EQ = {ast.Is: ast.Eq, ast.IsNot: ast.NotEq}

def _is_none_check(node: ast.AST) -> bool:
    """Compare against None using is/is not/==/!=.  Right side must be None."""
    if not isinstance(node, ast.Compare): return False
    if len(node.ops) != 1 or len(node.comparators) != 1: return False
    if type(node.ops[0]) not in (_NONE_IS_OPS | _NONE_EQ_OPS): return False
    right = node.comparators[0]
    return isinstance(right, ast.Constant) and right.value is None

def _none_check_is_canonical(node: ast.Compare) -> bool:
    return type(node.ops[0]) in _NONE_IS_OPS

def _none_check_to_eq(node: ast.Compare) -> ast.Compare:
    """is None → == None,  is not None → != None"""
    new = ast.Compare(
        left=node.left,
        ops=[_NONE_IS_TO_EQ[type(node.ops[0])]()],
        comparators=node.comparators,
    )
    ast.copy_location(new, node)
    return new

def _none_check_to_is(node: ast.Compare) -> ast.Compare:
    """== None → is None,  != None → is not None"""
    new = ast.Compare(
        left=node.left,
        ops=[_NONE_EQ_TO_IS[type(node.ops[0])]()],
        comparators=node.comparators,
    )
    ast.copy_location(new, node)
    return new


# ── EmptyCollection ───────────────────────────────────────────────────────────
# Canonical (bit=0): x = []  /  x = {}
# Alternative (bit=1): x = list()  /  x = dict()
# Statement-level: both are ast.Assign nodes → classified at stmt level.
# Sub-expression walking is SKIPPED for both forms (different child counts).

def _is_empty_literal_assign(node: ast.AST) -> bool:
    """x = []  or  x = {}  (empty literal)."""
    if not isinstance(node, ast.Assign): return False
    if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name): return False
    v = node.value
    if isinstance(v, ast.List) and not v.elts: return True
    if isinstance(v, ast.Dict) and not v.keys: return True
    return False

def _is_empty_call_assign(node: ast.AST) -> bool:
    """x = list()  or  x = dict()  (empty call)."""
    if not isinstance(node, ast.Assign): return False
    if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name): return False
    v = node.value
    if not isinstance(v, ast.Call): return False
    if not isinstance(v.func, ast.Name): return False
    if v.func.id not in ('list', 'dict'): return False
    return not v.args and not v.keywords

def _is_empty_collection_assign(node: ast.AST) -> bool:
    return _is_empty_literal_assign(node) or _is_empty_call_assign(node)

def _empty_literal_to_call(node: ast.Assign) -> ast.Assign:
    """[] → list(),  {} → dict()"""
    fname = 'list' if isinstance(node.value, ast.List) else 'dict'
    new = ast.Assign(
        targets=node.targets,
        value=ast.Call(
            func=ast.Name(id=fname, ctx=ast.Load()),
            args=[], keywords=[],
        ),
    )
    ast.copy_location(new, node)
    ast.fix_missing_locations(new)
    return new

def _empty_call_to_literal(node: ast.Assign) -> ast.Assign:
    """list() → [],  dict() → {}"""
    fname = node.value.func.id
    new_val = ast.List(elts=[], ctx=ast.Load()) if fname == 'list' else ast.Dict(keys=[], values=[])
    new = ast.Assign(targets=node.targets, value=new_val)
    ast.copy_location(new, node)
    ast.fix_missing_locations(new)
    return new


# ── ListComp ──────────────────────────────────────────────────────────────────
# Canonical (bit=0): result = [expr for var in iter]
# Alternative (bit=1): result = list(expr for var in iter)
# Both are single-statement Assign — no body restructuring, DFS-safe.
# Sub-expression sites inside the comprehension are SKIPPED (channel owns value).

def _is_list_comp_assign(node: ast.AST) -> bool:
    """Canonical: x = [expr for var in iter]  — single generator, no filter."""
    if not isinstance(node, ast.Assign): return False
    if len(node.targets) != 1: return False
    if not isinstance(node.targets[0], ast.Name): return False
    if not isinstance(node.value, ast.ListComp): return False
    comp = node.value
    if len(comp.generators) != 1: return False
    gen = comp.generators[0]
    if gen.ifs: return False
    if not isinstance(gen.target, ast.Name): return False
    return True

def _is_list_call_assign(node: ast.AST) -> bool:
    """Alternative: x = list(expr for var in iter)."""
    if not isinstance(node, ast.Assign): return False
    if len(node.targets) != 1: return False
    if not isinstance(node.targets[0], ast.Name): return False
    val = node.value
    if not isinstance(val, ast.Call): return False
    if not isinstance(val.func, ast.Name) or val.func.id != 'list': return False
    if len(val.args) != 1 or val.keywords: return False
    if not isinstance(val.args[0], ast.GeneratorExp): return False
    gen_exp = val.args[0]
    if len(gen_exp.generators) != 1: return False
    gen = gen_exp.generators[0]
    if gen.ifs: return False
    if not isinstance(gen.target, ast.Name): return False
    return True

def _comp_to_list_call(node: ast.Assign) -> ast.Assign:
    """[expr for var in iter]  →  list(expr for var in iter)"""
    comp = node.value
    gen = comp.generators[0]
    new_gen = ast.comprehension(
        target=gen.target, iter=gen.iter, ifs=[], is_async=0)
    gen_exp = ast.GeneratorExp(elt=comp.elt, generators=[new_gen])
    new_val = ast.Call(
        func=ast.Name(id='list', ctx=ast.Load()),
        args=[gen_exp], keywords=[])
    new = ast.Assign(targets=node.targets, value=new_val)
    ast.copy_location(new, node)
    ast.fix_missing_locations(new)
    return new

def _list_call_to_comp(node: ast.Assign) -> ast.Assign:
    """list(expr for var in iter)  →  [expr for var in iter]"""
    gen_exp = node.value.args[0]
    gen = gen_exp.generators[0]
    new_gen = ast.comprehension(
        target=gen.target, iter=gen.iter, ifs=[], is_async=0)
    comp = ast.ListComp(elt=gen_exp.elt, generators=[new_gen])
    new = ast.Assign(targets=node.targets, value=comp)
    ast.copy_location(new, node)
    ast.fix_missing_locations(new)
    return new


# ── Ternary ───────────────────────────────────────────────────────────────────
# Canonical (bit=0): x = a if cond else b   (Assign with IfExp)
# Alternative (bit=1): if cond:\n    x = a\nelse:\n    x = b
# DFS-safe: sub-expressions (cond, a, b) are visited in same order in both forms.
# Excludes BoolOp(And) conditions to avoid confusion with NESTED_COND.

def _is_ternary_assign(node: ast.AST) -> bool:
    """Canonical: x = a if cond else b"""
    if not isinstance(node, ast.Assign): return False
    if len(node.targets) != 1: return False
    if not isinstance(node.targets[0], ast.Name): return False
    if not isinstance(node.value, ast.IfExp): return False
    # Exclude `and` conditions — expanded form would look like NESTED_COND
    test = node.value.test
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And): return False
    return True

def _is_ternary_if(node: ast.AST) -> bool:
    """Alternative: if cond: x = a  else: x = b"""
    if not isinstance(node, ast.If): return False
    if not node.orelse: return False
    if len(node.body) != 1 or len(node.orelse) != 1: return False
    body_stmt, else_stmt = node.body[0], node.orelse[0]
    if not isinstance(body_stmt, ast.Assign): return False
    if not isinstance(else_stmt, ast.Assign): return False
    if len(body_stmt.targets) != 1 or len(else_stmt.targets) != 1: return False
    if not isinstance(body_stmt.targets[0], ast.Name): return False
    if not isinstance(else_stmt.targets[0], ast.Name): return False
    if body_stmt.targets[0].id != else_stmt.targets[0].id: return False
    # Exclude `and` conditions
    if isinstance(node.test, ast.BoolOp) and isinstance(node.test.op, ast.And): return False
    # Body must not end with exit (not confused with ELSE_RETURN)
    if _has_exit_in_body(node.body): return False
    return True

def _ternary_to_if(node: ast.Assign) -> ast.If:
    """x = a if cond else b  →  if cond: x = a  else: x = b"""
    ifexp = node.value
    target_id = node.targets[0].id
    body_assign = ast.Assign(
        targets=[ast.Name(id=target_id, ctx=ast.Store())],
        value=ifexp.body)
    else_assign = ast.Assign(
        targets=[ast.Name(id=target_id, ctx=ast.Store())],
        value=ifexp.orelse)
    new = ast.If(test=ifexp.test, body=[body_assign], orelse=[else_assign])
    ast.copy_location(new, node)
    ast.fix_missing_locations(new)
    return new

def _if_to_ternary(node: ast.If) -> ast.Assign:
    """if cond: x = a  else: x = b  →  x = a if cond else b"""
    body_stmt, else_stmt = node.body[0], node.orelse[0]
    target_id = body_stmt.targets[0].id
    ifexp = ast.IfExp(test=node.test, body=body_stmt.value, orelse=else_stmt.value)
    new = ast.Assign(
        targets=[ast.Name(id=target_id, ctx=ast.Store())],
        value=ifexp)
    ast.copy_location(new, node)
    ast.fix_missing_locations(new)
    return new


# ══════════════════════════════════════════════════════════════════════════════
# UNIFIED CLASSIFIERS
# ══════════════════════════════════════════════════════════════════════════════

def _classify_stmt(stmt, body, idx) -> Optional[ChannelType]:
    """Classify a statement into at most one STATEMENT-LEVEL channel."""
    if _is_augmentable_assign(stmt) or _is_aug_assign_node(stmt):
        return ChannelType.AUG_ASSIGN
    if _is_splittable_merged(stmt) or _is_mergeable_nested(stmt):
        return ChannelType.NESTED_COND
    if _is_removable_else(stmt) or _is_addable_else(stmt, body, idx):
        return ChannelType.ELSE_RETURN
    if _is_ternary_assign(stmt) or _is_ternary_if(stmt):
        return ChannelType.TERNARY
    if _is_list_comp_assign(stmt) or _is_list_call_assign(stmt):
        return ChannelType.LIST_COMP
    if _is_empty_collection_assign(stmt):
        return ChannelType.EMPTY_COLL
    return None

def _classify_expr(node) -> Optional[ChannelType]:
    """Classify an expression node into at most one EXPRESSION-LEVEL channel."""
    if _is_none_check(node):           # must precede equality_dir (claims == None)
        return ChannelType.NONE_CHECK
    if _is_flippable_compare(node):
        return ChannelType.COMPARE_DIR
    if _is_swappable_equality(node):
        return ChannelType.EQUALITY_DIR
    if _is_reorderable_binop(node):
        return ChannelType.OPERAND_ORDER
    return None

def _read_stmt_bit(stmt, channel) -> Optional[int]:
    """Read bit from a statement-level site."""
    if channel == ChannelType.AUG_ASSIGN:
        if _is_aug_assign_node(stmt): return 1
        if _is_augmentable_assign(stmt): return 0
        return None
    if channel == ChannelType.NESTED_COND:
        if _is_splittable_merged(stmt): return 0
        if _is_mergeable_nested(stmt): return 1
        return None
    if channel == ChannelType.ELSE_RETURN:
        if isinstance(stmt, ast.If) and _is_removable_else(stmt): return 1
        if isinstance(stmt, ast.If) and not stmt.orelse: return 0
        return None
    if channel == ChannelType.TERNARY:
        if _is_ternary_assign(stmt): return 0
        if _is_ternary_if(stmt): return 1
        return None
    if channel == ChannelType.LIST_COMP:
        if _is_list_comp_assign(stmt): return 0
        if _is_list_call_assign(stmt): return 1
        return None
    if channel == ChannelType.EMPTY_COLL:
        if _is_empty_literal_assign(stmt): return 0
        if _is_empty_call_assign(stmt): return 1
        return None
    return None

def _read_expr_bit(node, channel) -> Optional[int]:
    """Read bit from an expression-level site."""
    if channel == ChannelType.COMPARE_DIR:
        if not isinstance(node, ast.Compare): return None
        if type(node.ops[0]) in _CMP_CANONICAL: return 0
        if type(node.ops[0]) in _CMP_ALTERNATIVE: return 1
        return None
    if channel == ChannelType.EQUALITY_DIR:
        if not isinstance(node, ast.Compare): return None
        if type(node.ops[0]) not in _EQ_OPS: return None
        if _equality_is_canonical(node): return 0
        return 1
    if channel == ChannelType.OPERAND_ORDER:
        if not isinstance(node, ast.BinOp): return None
        if _binop_is_canonical(node): return 0
        return 1
    if channel == ChannelType.NONE_CHECK:
        if not isinstance(node, ast.Compare): return None
        if not _is_none_check(node): return None
        return 0 if _none_check_is_canonical(node) else 1
    return None


# ══════════════════════════════════════════════════════════════════════════════
# AST transforms
# ══════════════════════════════════════════════════════════════════════════════

def _expand_aug_assign(node: ast.AugAssign) -> ast.Assign:
    t = node.target.id
    new = ast.Assign(
        targets=[ast.Name(id=t, ctx=ast.Store())],
        value=ast.BinOp(
            left=ast.Name(id=t, ctx=ast.Load()),
            op=copy.copy(node.op), right=node.value),
    )
    ast.copy_location(new, node)
    return new

def _compact_to_aug_assign(node: ast.Assign) -> ast.AugAssign:
    t = node.targets[0].id
    b = node.value
    new = ast.AugAssign(
        target=ast.Name(id=t, ctx=ast.Store()),
        op=copy.copy(b.op), value=b.right)
    ast.copy_location(new, node)
    return new

def _merge_nested(node: ast.If) -> ast.If:
    inner = node.body[0]
    m = ast.If(
        test=ast.BoolOp(op=ast.And(), values=[node.test, inner.test]),
        body=inner.body, orelse=inner.orelse)
    ast.copy_location(m, node)
    return m

def _split_to_nested(node: ast.If) -> ast.If:
    v = node.test.values
    inner = ast.If(test=v[1], body=node.body, orelse=node.orelse)
    ast.copy_location(inner, node)
    outer = ast.If(test=v[0], body=[inner], orelse=[])
    ast.copy_location(outer, node)
    return outer


# ══════════════════════════════════════════════════════════════════════════════
# Expression-level DFS walker
# ══════════════════════════════════════════════════════════════════════════════
#
# Walks all expression nodes inside a statement in deterministic order.
# Uses a custom DFS that visits children in a fixed field order.

def _expr_dfs(node):
    """
    Yield all expression sub-nodes of node in deterministic DFS order.
    STOPS at statement boundaries — does NOT recurse into child bodies
    (If.body, For.body, etc.) because those are handled by the body walker.

    INVARIANT for OPERAND_ORDER BinOps: children are always yielded in
    canonical order (left_type <= right_type) regardless of the actual
    AST order.  This ensures _collect_expr_sites produces the same site
    sequence whether a BinOp has been swapped or not, making the
    embed/detect DFS counters consistent.
    """
    # Statement nodes whose bodies should NOT be recursed into
    _STMT_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                   ast.For, ast.AsyncFor, ast.While, ast.If, ast.With,
                   ast.AsyncWith, ast.Try, ast.ExceptHandler)

    yield node

    # For expression-level channels that swap two sub-expressions, always
    # traverse in canonical child order.  This makes the DFS site sequence
    # identical whether or not the site was embedded (bit=0 or bit=1), so
    # that _collect_expr_sites produces consistent indices for both the
    # canonical and watermarked trees in read_structural_bits_parallel.

    if isinstance(node, ast.BinOp) and _is_reorderable_binop(node):
        # OPERAND_ORDER: canonical = left_type <= right_type
        if _binop_is_canonical(node):
            yield from _expr_dfs(node.left)
            yield from _expr_dfs(node.right)
        else:
            yield from _expr_dfs(node.right)   # canonical left is on the right
            yield from _expr_dfs(node.left)
        return

    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        if _is_flippable_compare(node):
            # COMPARE_DIR: canonical = Lt or LtE operator (left is canonical left)
            if _compare_is_canonical(node):
                yield from _expr_dfs(node.left)
                yield from _expr_dfs(node.ops[0])
                yield from _expr_dfs(node.comparators[0])
            else:
                # Non-canonical (Gt/GtE): comparator is canonical left
                yield from _expr_dfs(node.comparators[0])
                yield from _expr_dfs(node.ops[0])
                yield from _expr_dfs(node.left)
            return
        if _is_swappable_equality(node):
            # EQUALITY_DIR: canonical = left_type <= right_type
            if _equality_is_canonical(node):
                yield from _expr_dfs(node.left)
                yield from _expr_dfs(node.ops[0])
                yield from _expr_dfs(node.comparators[0])
            else:
                yield from _expr_dfs(node.comparators[0])
                yield from _expr_dfs(node.ops[0])
                yield from _expr_dfs(node.left)
            return

    for child in ast.iter_child_nodes(node):
        # Skip child statement bodies — the body walker handles those
        if isinstance(child, _STMT_TYPES):
            continue
        # Skip list-of-statements (body, orelse, etc.)
        if isinstance(child, list):
            continue
        yield from _expr_dfs(child)


def _collect_expr_sites(stmt):
    """
    Walk expressions inside a SINGLE statement and yield (node, channel)
    for each expression-level site.

    For compound statements (if, for, while...), only walks the expression
    parts (test, iter, etc.), NOT the body — bodies are handled separately.

    SKIP rules to avoid conflicts with statement-level channels:
    1. Skip the top-level BinOp of augmentable assigns (already aug_assign site)
    2. Skip BinOps in Assign where swapping would create/destroy augmentable
       pattern (target matches one operand → swapping toggles aug_assign)
    """
    expr_roots = []

    if isinstance(stmt, ast.Assign):
        # LIST_COMP and EMPTY_COLL own the entire value — skip sub-expression
        # walking to keep DFS counters aligned (forms have different AST shapes).
        if not (_is_list_comp_assign(stmt) or _is_list_call_assign(stmt)
                or _is_empty_collection_assign(stmt)):
            if _is_ternary_assign(stmt):
                # Only walk the IfExp's test — body/orelse are in sub-bodies
                # of the If-else alternative form and not accessible there.
                # Walking them here would create sites unreachable in detect.
                expr_roots.append(stmt.value.test)
            else:
                expr_roots.append(stmt.value)
        for t in stmt.targets:
            expr_roots.append(t)
    elif isinstance(stmt, ast.AugAssign):
        expr_roots.append(stmt.value)
        expr_roots.append(stmt.target)
    elif isinstance(stmt, ast.Return) and stmt.value:
        expr_roots.append(stmt.value)
    elif isinstance(stmt, ast.If):
        expr_roots.append(stmt.test)
    elif isinstance(stmt, ast.While):
        expr_roots.append(stmt.test)
    elif isinstance(stmt, ast.For):
        expr_roots.append(stmt.target)
        expr_roots.append(stmt.iter)
    elif isinstance(stmt, ast.Expr):
        expr_roots.append(stmt.value)
    elif isinstance(stmt, ast.Assert):
        expr_roots.append(stmt.test)
        if stmt.msg: expr_roots.append(stmt.msg)
    elif isinstance(stmt, ast.Delete):
        expr_roots.extend(stmt.targets)
    elif isinstance(stmt, ast.Raise):
        if stmt.exc: expr_roots.append(stmt.exc)
    elif isinstance(stmt, ast.AnnAssign):
        if stmt.value: expr_roots.append(stmt.value)

    # Identify BinOps to skip:
    # 1. Already augmentable: skip the value BinOp
    # 2. Could BECOME augmentable after swap: skip the value BinOp if
    #    the target name matches either operand of a commutative BinOp
    skip_nodes = set()

    if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
        target = stmt.targets[0]
        val = stmt.value
        if isinstance(target, ast.Name) and isinstance(val, ast.BinOp):
            target_id = target.id
            # Skip if already augmentable (target matches left operand)
            if isinstance(val.left, ast.Name) and val.left.id == target_id:
                skip_nodes.add(id(val))
            # Skip if swap WOULD make it augmentable (target matches right operand)
            elif isinstance(val.right, ast.Name) and val.right.id == target_id:
                if type(val.op) in _COMMUTATIVE_OPS:
                    skip_nodes.add(id(val))

    for root in expr_roots:
        for node in _expr_dfs(root):
            if id(node) in skip_nodes:
                continue
            ch = _classify_expr(node)
            if ch is not None:
                yield node, ch


# ══════════════════════════════════════════════════════════════════════════════
# Normalizer
# ══════════════════════════════════════════════════════════════════════════════

class _ExprNormalizer(ast.NodeTransformer):
    """Normalize expression-level channels to canonical form.
    
    CRITICAL: Skip BinOps inside augmentable assigns — reordering
    operands would break the aug_assign pattern (target must match left).
    """

    def __init__(self):
        self._skip_binops = set()

    def visit_Assign(self, node):
        # Mark BinOp values of augmentable assigns as skip
        if _is_augmentable_assign(node):
            self._skip_binops.add(id(node.value))
        # Also mark BinOps where swapping WOULD create an augmentable pattern
        elif (len(node.targets) == 1
              and isinstance(node.targets[0], ast.Name)
              and isinstance(node.value, ast.BinOp)):
            target_id = node.targets[0].id
            val = node.value
            if (isinstance(val.right, ast.Name) and val.right.id == target_id
                    and type(val.op) in _COMMUTATIVE_OPS):
                self._skip_binops.add(id(val))
        self.generic_visit(node)
        return node

    def visit_Compare(self, node):
        self.generic_visit(node)
        # NONE_CHECK: == None / != None → is None / is not None (canonical)
        if _is_none_check(node) and not _none_check_is_canonical(node):
            return _none_check_to_is(node)
        if _is_flippable_compare(node) and not _compare_is_canonical(node):
            return _flip_compare(node)
        if _is_swappable_equality(node) and not _equality_is_canonical(node):
            return _swap_equality(node)
        return node

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if id(node) in self._skip_binops:
            return node  # protected — don't reorder
        if _is_reorderable_binop(node) and not _binop_is_canonical(node):
            return _swap_binop(node)
        return node


class _StmtNormalizer(ast.NodeTransformer):
    """Normalize statement-level channels to canonical form."""

    def visit_AugAssign(self, node):
        self.generic_visit(node)
        if _is_aug_assign_node(node):
            return _expand_aug_assign(node)
        return node

    def visit_Assign(self, node):
        self.generic_visit(node)
        # EMPTY_COLL: list() / dict() → [] / {} (canonical)
        if _is_empty_call_assign(node):
            return _empty_call_to_literal(node)
        # list(genexpr) → list comprehension (canonical)
        if _is_list_call_assign(node):
            return _list_call_to_comp(node)
        return node

    def _normalize_body(self, body: list) -> list:
        new_body = []
        i = 0
        while i < len(body):
            stmt = body[i]
            if isinstance(stmt, ast.If) and _is_removable_else(stmt):
                new_if = ast.If(test=stmt.test, body=stmt.body, orelse=[])
                ast.copy_location(new_if, stmt)
                new_body.append(new_if)
                new_body.extend(stmt.orelse)
                i += 1
                continue
            if _is_mergeable_nested(stmt):
                new_body.append(_merge_nested(stmt))
                i += 1
                continue
            # if cond: x = a  else: x = b  →  x = a if cond else b (canonical)
            if _is_ternary_if(stmt):
                new_body.append(_if_to_ternary(stmt))
                i += 1
                continue
            new_body.append(stmt)
            i += 1
        return new_body

    def visit_Module(self, node):
        self.generic_visit(node); node.body = self._normalize_body(node.body); return node
    def visit_FunctionDef(self, node):
        self.generic_visit(node); node.body = self._normalize_body(node.body); return node
    def visit_AsyncFunctionDef(self, node):
        self.generic_visit(node); node.body = self._normalize_body(node.body); return node
    def visit_For(self, node):
        self.generic_visit(node); node.body = self._normalize_body(node.body)
        if node.orelse: node.orelse = self._normalize_body(node.orelse)
        return node
    def visit_While(self, node):
        self.generic_visit(node); node.body = self._normalize_body(node.body)
        if node.orelse: node.orelse = self._normalize_body(node.orelse)
        return node
    def visit_If(self, node):
        self.generic_visit(node); node.body = self._normalize_body(node.body)
        if node.orelse: node.orelse = self._normalize_body(node.orelse)
        return node
    def visit_With(self, node):
        self.generic_visit(node); node.body = self._normalize_body(node.body); return node
    def visit_Try(self, node):
        self.generic_visit(node); node.body = self._normalize_body(node.body)
        for h in node.handlers: h.body = self._normalize_body(h.body)
        if node.orelse: node.orelse = self._normalize_body(node.orelse)
        if node.finalbody: node.finalbody = self._normalize_body(node.finalbody)
        return node


@_G.source_ctx
def normalize_statements(source: str) -> str:
    """Normalize only STATEMENT-level channels (aug_assign, nested_cond, else_return)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    tree = _StmtNormalizer().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


@_G.source_ctx
def normalize_expressions(source: str) -> str:
    """Normalize only EXPRESSION-level channels (compare_dir, operand_order)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    tree = _ExprNormalizer().visit(tree)
    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


@_G.source_ctx
def normalize_structural(source: str) -> str:
    """Normalize all channels: statements first, then expressions."""
    source = normalize_statements(source)
    source = normalize_expressions(source)
    return source


# ══════════════════════════════════════════════════════════════════════════════
# UNIFIED DFS WALKER — used by extract, transform, read
# ══════════════════════════════════════════════════════════════════════════════

def _dfs_walk_sites(tree: ast.AST, on_stmt_site, on_expr_site):
    """
    DFS walk all statements AND their sub-expressions.

    Calls on_stmt_site(body, idx, stmt, channel, counter) for statement sites.
    Calls on_expr_site(node, channel, counter) for expression sites.

    Expression sites within a statement are visited in deterministic
    _expr_dfs order, AFTER the statement-level classification.
    """
    counter = [0]

    def _walk_body(body: list):
        for idx, stmt in enumerate(body):
            # Statement-level
            s_ch = _classify_stmt(stmt, body, idx)
            if s_ch is not None:
                on_stmt_site(body, idx, stmt, s_ch, counter[0])
                counter[0] += 1

            # Expression-level within this statement
            for node, e_ch in _collect_expr_sites(stmt):
                on_expr_site(node, e_ch, counter[0])
                counter[0] += 1

            # Recurse into compound sub-bodies
            _recurse_into(stmt)

    def _recurse_into(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _walk_body(node.body)
        elif isinstance(node, (ast.For, ast.While)):
            _walk_body(node.body)
            if node.orelse: _walk_body(node.orelse)
        elif isinstance(node, ast.If):
            _walk_body(node.body)
            if node.orelse: _walk_body(node.orelse)
        elif isinstance(node, ast.With):
            _walk_body(node.body)
        elif isinstance(node, ast.Try):
            _walk_body(node.body)
            for h in node.handlers: _walk_body(h.body)
            if node.orelse: _walk_body(node.orelse)
            if node.finalbody: _walk_body(node.finalbody)

    if isinstance(tree, ast.Module):
        _walk_body(tree.body)
    else:
        _recurse_into(tree)


# ══════════════════════════════════════════════════════════════════════════════
# Site extraction
# ══════════════════════════════════════════════════════════════════════════════

@_G.source_ctx
def extract_structural_sites(source: str) -> List[Site]:
    """
    Extract all structural + expression-level sites from CANONICAL source.
    Source must already be normalized via normalize_structural().
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    sites: List[Site] = []

    def on_stmt(body, idx, stmt, channel, cnt):
        if channel == ChannelType.AUG_ASSIGN:
            t = stmt.targets[0].id if isinstance(stmt, ast.Assign) else stmt.target.id
            ident = f"{t}_augassign"
        elif channel == ChannelType.NESTED_COND:
            ident = f"nested_cond_{cnt}"
        elif channel == ChannelType.ELSE_RETURN:
            ident = f"else_return_{cnt}"
        elif channel == ChannelType.TERNARY:
            t = stmt.targets[0].id if isinstance(stmt, ast.Assign) else stmt.body[0].targets[0].id
            ident = f"{t}_ternary_{cnt}"
        elif channel == ChannelType.LIST_COMP:
            t = stmt.targets[0].id if isinstance(stmt, ast.Assign) else '?'
            ident = f"{t}_listcomp_{cnt}"
        elif channel == ChannelType.EMPTY_COLL:
            t = stmt.targets[0].id if isinstance(stmt, ast.Assign) else '?'
            ident = f"{t}_emptycoll_{cnt}"
        else:
            ident = f"stmt_{cnt}"
        sites.append(Site(channel=channel, bit_width=1, node_index=cnt, identifier=ident))

    def on_expr(node, channel, cnt):
        if channel == ChannelType.COMPARE_DIR:
            ident = f"cmp_{ast.dump(node.left)[:20]}_{cnt}"
        elif channel == ChannelType.EQUALITY_DIR:
            ident = f"eq_{ast.dump(node.left)[:20]}_{cnt}"
        elif channel == ChannelType.NONE_CHECK:
            ident = f"none_chk_{ast.dump(node.left)[:20]}_{cnt}"
        elif channel == ChannelType.OPERAND_ORDER:
            ident = f"binop_{type(node.op).__name__}_{cnt}"
        else:
            ident = f"expr_{cnt}"
        sites.append(Site(channel=channel, bit_width=1, node_index=cnt, identifier=ident))

    _dfs_walk_sites(tree, on_stmt, on_expr)
    return sites


# ══════════════════════════════════════════════════════════════════════════════
# Apply transforms (embed)
# ══════════════════════════════════════════════════════════════════════════════

@_G.source_ctx
def apply_structural_transforms(source: str, assignments: dict) -> str:
    """
    Apply bit assignments to all sites (statement + expression level).

    Args:
        source: canonical (normalized) source code
        assignments: {dfs_counter: (ChannelType, bit_value)}
    """
    if not assignments:
        return source
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source

    # ── Collect statement-level transforms ────────────────────────────
    body_map = {}
    for child in ast.walk(tree):
        for attr in ('body', 'orelse', 'finalbody', 'handlers'):
            obj = getattr(child, attr, None)
            if isinstance(obj, list):
                body_map[id(obj)] = obj
                if attr == 'handlers':
                    for h in obj:
                        if hasattr(h, 'body'):
                            body_map[id(h.body)] = h.body

    stmt_transforms = []   # (body_id, idx, channel)
    expr_transforms = {}   # node_id → (channel, bit)

    def on_stmt(body, idx, stmt, channel, cnt):
        if cnt in assignments:
            ch, bit = assignments[cnt]
            if ch == channel and bit == 1:
                stmt_transforms.append((id(body), idx, channel))

    def on_expr(node, channel, cnt):
        if cnt in assignments:
            ch, bit = assignments[cnt]
            if ch == channel and bit == 1:
                expr_transforms[id(node)] = (channel, 1)

    _dfs_walk_sites(tree, on_stmt, on_expr)

    # ── Apply expression-level transforms (safe, no body restructuring) ──
    class _ExprApplier(ast.NodeTransformer):
        def visit_Compare(self, node):
            self.generic_visit(node)
            if id(node) in expr_transforms:
                ch, _ = expr_transforms[id(node)]
                if ch == ChannelType.COMPARE_DIR:
                    return _flip_compare(node)
                if ch == ChannelType.EQUALITY_DIR:
                    return _swap_equality(node)
                if ch == ChannelType.NONE_CHECK:
                    return _none_check_to_eq(node)
            return node

        def visit_BinOp(self, node):
            self.generic_visit(node)
            if id(node) in expr_transforms:
                ch, _ = expr_transforms[id(node)]
                if ch == ChannelType.OPERAND_ORDER:
                    return _swap_binop(node)
            return node

    if expr_transforms:
        tree = _ExprApplier().visit(tree)

    # ── Apply statement-level transforms (may restructure bodies) ────
    from collections import defaultdict
    by_body = defaultdict(list)
    for body_id, idx, channel in stmt_transforms:
        by_body[body_id].append((idx, channel))

    for body_id, items in by_body.items():
        if body_id not in body_map: continue
        body = body_map[body_id]
        items.sort(key=lambda x: x[0], reverse=True)
        for idx, channel in items:
            stmt = body[idx]
            if channel == ChannelType.AUG_ASSIGN:
                body[idx] = _compact_to_aug_assign(stmt)
            elif channel == ChannelType.NESTED_COND:
                body[idx] = _split_to_nested(stmt)
            elif channel == ChannelType.ELSE_RETURN:
                remaining = body[idx + 1:]
                new_if = ast.If(test=stmt.test, body=stmt.body, orelse=remaining)
                ast.copy_location(new_if, stmt)
                body[idx:] = [new_if]
            elif channel == ChannelType.TERNARY:
                body[idx] = _ternary_to_if(stmt)
            elif channel == ChannelType.LIST_COMP:
                body[idx] = _comp_to_list_call(stmt)
            elif channel == ChannelType.EMPTY_COLL:
                body[idx] = _empty_literal_to_call(stmt)

    ast.fix_missing_locations(tree)
    return ast.unparse(tree)


# ══════════════════════════════════════════════════════════════════════════════
# Read bits (detect)
# ══════════════════════════════════════════════════════════════════════════════

@_G.source_ctx
def read_structural_bits(source: str) -> List[Optional[int]]:
    """
    Read current bit values from all sites in source.
    Operates on WATERMARKED source (not normalized).
    NOTE: This is a FALLBACK for backward compat. Prefer
    read_structural_bits_parallel for accurate detection.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    values: List[Optional[int]] = []

    def on_stmt(body, idx, stmt, channel, cnt):
        values.append(_read_stmt_bit(stmt, channel))

    def on_expr(node, channel, cnt):
        values.append(_read_expr_bit(node, channel))

    _dfs_walk_sites(tree, on_stmt, on_expr)
    return values


@_G.source_ctx
def read_structural_bits_parallel(canonical_source: str,
                                   watermarked_source: str) -> List[Optional[int]]:
    """
    Read structural bits by walking the CANONICAL tree (for site identification)
    and reading bit values from the WATERMARKED tree (for actual forms).

    Both sources must have the same statement structure (same after statement
    normalization + variable normalization).  The canonical source has
    expression-level channels normalized; the watermarked source does not.

    Returns bits in the same DFS order as extract_structural_sites(canonical).
    """
    try:
        canon_tree = ast.parse(canonical_source)
        wm_tree = ast.parse(watermarked_source)
    except SyntaxError:
        return []

    values: List[Optional[int]] = []

    def _walk_parallel(canon_body, wm_body):
        for idx in range(min(len(canon_body), len(wm_body))):
            c_stmt = canon_body[idx]
            w_stmt = wm_body[idx]

            # Statement-level: classify from canonical, read from watermarked
            s_ch = _classify_stmt(c_stmt, canon_body, idx)
            if s_ch is not None:
                values.append(_read_stmt_bit(w_stmt, s_ch))

            # Expression-level: collect sites from BOTH trees, match by index
            c_sites = list(_collect_expr_sites(c_stmt))
            w_sites = list(_collect_expr_sites(w_stmt))

            for i, (c_node, c_ch) in enumerate(c_sites):
                if i < len(w_sites):
                    w_node, _ = w_sites[i]
                    values.append(_read_expr_bit(w_node, c_ch))
                else:
                    values.append(None)

            # Recurse into sub-bodies
            _recurse_parallel(c_stmt, w_stmt)

    def _recurse_parallel(c_node, w_node):
        c_bodies = _get_bodies(c_node)
        w_bodies = _get_bodies(w_node)
        for c_body, w_body in zip(c_bodies, w_bodies):
            _walk_parallel(c_body, w_body)

    def _get_bodies(node):
        bodies = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bodies.append(node.body)
        elif isinstance(node, (ast.For, ast.While)):
            bodies.append(node.body)
            if node.orelse: bodies.append(node.orelse)
        elif isinstance(node, ast.If):
            bodies.append(node.body)
            if node.orelse: bodies.append(node.orelse)
        elif isinstance(node, ast.With):
            bodies.append(node.body)
        elif isinstance(node, ast.Try):
            bodies.append(node.body)
            for h in node.handlers: bodies.append(h.body)
            if node.orelse: bodies.append(node.orelse)
            if node.finalbody: bodies.append(node.finalbody)
        return bodies

    if isinstance(canon_tree, ast.Module) and isinstance(wm_tree, ast.Module):
        _walk_parallel(canon_tree.body, wm_tree.body)

    return values
