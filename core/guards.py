"""
Binding and type guards for semantic preservation (Section 3.2).

When a MultiChannelWatermarker is built with guards=True, embed, detect, and
verify run inside `enabled(True)`, and the channel and renaming helpers consult
the per-source analysis below:

  binding  never rename names bound by def or class, class-body attributes,
           global or nonlocal names, keyword-argument names, import aliases, or
           exception names; never rename in place a name whose case- and
           underscore-insensitive key collides with another identifier or a
           builtin; rename nothing when the file calls globals, locals, vars,
           or exec, or evals anything but input
  type     operand_order and aug_assign apply only to operands that a
           fixed-point numeric inference proves to be numbers, and to both
           operands when the file overloads arithmetic operators
  scope    no normalization for the disabled nested_cond and else_return channels

Protected names keep their pool position but are never renamed and cast no
vote, so protection status cannot shift the positions of other sites. Every
decision depends only on properties that watermarking leaves unchanged, so
embedding and detection agree. Outside `enabled(True)` nothing here applies.
"""
from __future__ import annotations

import ast
import builtins
import keyword
from contextlib import contextmanager
from functools import lru_cache, wraps

NUM_FUNCS = {'int', 'float', 'len', 'abs', 'round', 'ord', 'pow', 'complex'}
ARITH_DUNDERS = {f'__{p}{op}__' for op in ('add', 'mul', 'and', 'or', 'xor', 'sub', 'truediv',
                                           'floordiv', 'mod', 'pow', 'lshift', 'rshift')
                 for p in ('', 'r', 'i')}
DYNAMIC = {'globals', 'locals', 'vars', 'exec'}
BUILTIN_KEYS = {n.lower().replace('_', '') for n in set(dir(builtins)) | set(keyword.kwlist)}


def key(name: str) -> str:
    """Case- and underscore-insensitive identity shared by all four naming conventions."""
    return name.lower().replace('_', '')


def _is_num_const(e) -> bool:
    return isinstance(e, ast.Constant) and type(e.value) in (int, float, complex)


def _num_expr(e, N) -> bool:
    if _is_num_const(e):
        return True
    if isinstance(e, ast.Name):
        return e.id in N
    if isinstance(e, ast.UnaryOp) and isinstance(e.op, (ast.USub, ast.UAdd, ast.Invert)):
        return _num_expr(e.operand, N)
    if isinstance(e, ast.BinOp) and not isinstance(e.op, ast.MatMult):
        return _num_expr(e.left, N) and _num_expr(e.right, N)
    if isinstance(e, ast.Call):
        f = e.func
        if isinstance(f, ast.Name) and f.id in NUM_FUNCS:
            return True
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == 'math':
            return True
    return False


def _is_range(e) -> bool:
    return isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id == 'range'


def _is_map_num(e) -> bool:
    return (isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id == 'map'
            and e.args and isinstance(e.args[0], ast.Name) and e.args[0].id in ('int', 'float'))


class Ctx:
    """Binding roles, key collisions, and numeric names of one source."""

    def __init__(self, src: str) -> None:
        try:
            tree = ast.parse(src)
        except SyntaxError:
            tree = None
        self.excluded: set = set()   # intrinsic binding roles: never rename
        self.collide: set = set()    # key collisions: never rename in place, may still be extended
        self.all_excluded = False
        self.numeric: set = set()
        self.arith_dunder = False
        self.identifiers: set = set()
        if tree is not None:
            self._analyze(tree)

    def _analyze(self, tree) -> None:
        bind: dict = {}   # name -> list of expr | 'NUM' | 'NON'

        def add(name, b):
            bind.setdefault(name, []).append(b)

        def bind_target(t, value):
            if isinstance(t, ast.Name):
                add(t.id, value if value is not None else 'NON')
            elif isinstance(t, (ast.Tuple, ast.List)):
                if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(t.elts):
                    for a, b in zip(t.elts, value.elts):
                        bind_target(a, b)
                else:
                    for a in t.elts:
                        bind_target(a, 'NUM' if (value is not None and not isinstance(value, str)
                                                 and _is_map_num(value)) else None)
            elif isinstance(t, ast.Starred):
                bind_target(t.value, None)

        ids = self.identifiers
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                ids.add(node.id)
            elif isinstance(node, ast.arg):
                ids.add(node.arg)
                add(node.arg, 'NON')
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                ids.add(node.name)
                self.excluded.add(node.name)
                if node.name in ARITH_DUNDERS:
                    self.arith_dunder = True
                if isinstance(node, ast.ClassDef):
                    for s in node.body:
                        for t in (s.targets if isinstance(s, ast.Assign) else
                                  [s.target] if isinstance(s, (ast.AnnAssign, ast.AugAssign)) else []):
                            for n in ast.walk(t):
                                if isinstance(n, ast.Name):
                                    self.excluded.add(n.id)
            elif isinstance(node, ast.alias):
                nm = node.asname or node.name.split('.')[0]
                ids.add(nm)
                self.excluded.add(nm)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                self.excluded.update(node.names)
            elif isinstance(node, ast.keyword) and node.arg:
                self.excluded.add(node.arg)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                self.excluded.add(node.name)
                ids.add(node.name)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in DYNAMIC:
                    self.all_excluded = True
                elif node.func.id == 'eval' and not any(
                        isinstance(n, ast.Call) and isinstance(n.func, (ast.Name, ast.Attribute))
                        and getattr(n.func, 'id', getattr(n.func, 'attr', '')) in ('input', 'readline')
                        for a in node.args for n in ast.walk(a)):
                    self.all_excluded = True
            # numeric bindings
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    bind_target(t, node.value)
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                bind_target(node.target, node.value)
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                add(node.target.id, ast.BinOp(left=ast.Name(id=node.target.id, ctx=ast.Load()),
                                              op=node.op, right=node.value))
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                if isinstance(node.target, ast.Name):
                    add(node.target.id, 'NUM' if _is_range(node.iter) else 'NON')
                else:
                    bind_target(node.target, None)
            elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
                add(node.target.id, node.value)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for it in node.items:
                    if it.optional_vars is not None:
                        bind_target(it.optional_vars, None)
        # greatest fixed point of numeric names
        N = {n for n, bs in bind.items() if all(b != 'NON' for b in bs)}
        while True:
            keep = {n for n in N if all(b == 'NUM' or (not isinstance(b, str) and _num_expr(b, N))
                                        for b in bind[n])}
            if keep == N:
                break
            N = keep
        self.numeric = N
        by_key: dict = {}
        for n in ids:
            by_key.setdefault(key(n), set()).add(n)
        for k, names in by_key.items():
            if len(names) > 1 or k in BUILTIN_KEYS:
                self.collide.update(names)

    def blocks(self, name: str) -> bool:
        """Frozen: never renamed, casts no vote."""
        return self.all_excluded or name in self.excluded or name in self.collide

    def blocks_extension(self, name: str) -> bool:
        return self.all_excluded or name in self.excluded


@lru_cache(maxsize=8192)
def ctx_of(src: str) -> Ctx:
    return Ctx(src)


# ── Activation state ─────────────────────────────────────────────────────────

_ACTIVE = [False]
_CUR = [Ctx('')]


def is_active() -> bool:
    return _ACTIVE[0]


@contextmanager
def enabled(flag: bool = True):
    prev = _ACTIVE[0]
    _ACTIVE[0] = flag
    try:
        yield
    finally:
        _ACTIVE[0] = prev


def source_ctx(fn):
    """While guards are active, expose the analysis of fn's source argument to the channel predicates."""
    @wraps(fn)
    def wrapped(source, *a, **k):
        if not _ACTIVE[0]:
            return fn(source, *a, **k)
        prev = _CUR[0]
        _CUR[0] = ctx_of(source)
        try:
            return fn(source, *a, **k)
        finally:
            _CUR[0] = prev
    return wrapped


# ── Channel predicates (called only after the unguarded checks pass) ─────────

def allow_binop(node) -> bool:
    c = _CUR[0]
    both = _num_expr(node.left, c.numeric) and _num_expr(node.right, c.numeric)
    if c.arith_dunder:
        return both
    return both or _is_num_const(node.left) or _is_num_const(node.right)


def allow_augmentable_assign(node) -> bool:
    N = _CUR[0].numeric
    return node.targets[0].id in N and _num_expr(node.value.right, N)


def allow_aug_assign_node(node) -> bool:
    N = _CUR[0].numeric
    return node.target.id in N and _num_expr(node.value, N)
