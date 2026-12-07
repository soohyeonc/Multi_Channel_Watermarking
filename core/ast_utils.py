"""
AST analysis utilities.

Responsibilities:
  1. Extract ordered list of user-defined variables from a code snippet
     (excluding builtins, loop vars in comprehensions, and short loop counters)
  2. Detect naming convention of a given identifier
  3. Apply a naming convention to an identifier
  4. Rename variables in source code via AST-level transformation
"""

from __future__ import annotations

import ast
import re
from enum import IntEnum
from typing import Dict, List, Optional

from . import guards as _G


# ── Convention enum ───────────────────────────────────────────────────────────

class Convention(IntEnum):
    snake_case  = 0
    camelCase   = 1
    PascalCase  = 2
    ALL_CAPS    = 3

    def __str__(self) -> str:
        return self.name


# ── Name splitting / joining ──────────────────────────────────────────────────

def _split_words(name: str) -> List[str]:
    """
    Split an identifier into its component words regardless of convention.
    Digits are treated as part of the preceding word token.

    Standalone digit-only parts (from underscore splitting) are merged with
    the preceding word to ensure consistent splitting across all conventions.
    E.g. obf_var_0 → ['obf', 'var0'] (not ['obf', 'var', '0']).

    Examples:
        total_count   → ['total', 'count']
        totalCount    → ['total', 'count']
        TotalCount    → ['total', 'count']
        TOTAL_COUNT   → ['total', 'count']
        ans2_min      → ['ans2', 'min']
        ans2Min       → ['ans2', 'min']
        ANS2_MIN      → ['ans2', 'min']
        var_0         → ['var0']
        k             → ['k']
    """
    # ALL_CAPS or snake_case: split on underscore
    if '_' in name:
        raw = [w.lower() for w in name.split('_') if w]
        # Merge digit-only parts with preceding word
        merged = []
        for part in raw:
            if part.isdigit() and merged:
                merged[-1] = merged[-1] + part
            else:
                merged.append(part)
        return merged
    # camelCase / PascalCase: split on capital letters, keep digits with preceding word
    parts = re.findall(r'[A-Z]?[a-z0-9]+|[A-Z]+(?=[A-Z]|$)', name)
    if parts:
        return [p.lower() for p in parts]
    # Single char or pure caps with no underscore
    return [name.lower()]


def apply_convention(name: str, conv: Convention) -> str:
    """
    Rename *name* according to *conv*.

    Special cases:
      - Single-char names (k, v, x, i, j, n, …) keep their form
        for snake/camel/Pascal; ALL_CAPS uppercases them.
    """
    words = _split_words(name)
    if not words:
        return name

    # Single-character variable — only ALL_CAPS changes it
    if len(words) == 1 and len(words[0]) == 1:
        if conv == Convention.ALL_CAPS:
            return words[0].upper()
        return words[0]

    if conv == Convention.snake_case:
        return '_'.join(w.lower() for w in words)
    if conv == Convention.camelCase:
        return words[0].lower() + ''.join(w.capitalize() for w in words[1:])
    if conv == Convention.PascalCase:
        return ''.join(w.capitalize() for w in words)
    if conv == Convention.ALL_CAPS:
        return '_'.join(w.upper() for w in words)
    raise ValueError(f"Unknown convention: {conv}")


def detect_convention(name: str) -> Optional[Convention]:
    """
    Infer the Convention of an existing identifier.

    Returns None if the name is ambiguous / unrecognisable.
    The pipeline treats None as an erasure.

    NOTE: single-word names cannot distinguish camelCase from snake_case
    (both are all-lowercase, e.g. 'num'). Use is_embeddable() to screen
    variables before embedding.
    """
    # Single-char
    if len(name) == 1:
        if name.isupper():
            return Convention.ALL_CAPS   # 'K' → ALL_CAPS
        return Convention.snake_case     # 'k', 'x', 'v' → snake

    if '_' in name:
        if name == name.upper():
            return Convention.ALL_CAPS       # MEAN_VALUE
        if name == name.lower():
            return Convention.snake_case     # mean_value
        return None   # mixed e.g. Mean_Value → ambiguous / attacker rename

    # No underscores
    if name[0].isupper():
        if name == name.upper():
            return Convention.ALL_CAPS   # "NUMBERS" → ALL_CAPS
        return Convention.PascalCase     # "MeanValue"
    if any(c.isupper() for c in name):
        return Convention.camelCase      # "meanValue"
    # all lowercase, no underscores → snake_case (single word or already snake)
    return Convention.snake_case


def is_embeddable(name: str) -> bool:
    """
    Return True if all 4 conventions produce DISTINCT names for this identifier
    AND each convention round-trips correctly back to the original snake_case.

    Checks:
      1. At least 2 words (camelCase == snake_case for single-word)
      2. All 4 renderings are distinct
      3. For each rendering r: apply_convention(r, snake_case) == original_snake
         This catches cases like q_v → PascalCase → QV → snake_case → qv ≠ q_v
    """
    words = _split_words(name)
    n_words = sum(1 for w in words if w)
    if n_words < 2:
        return False
    # Verify all 4 renderings are distinct
    renderings = {apply_convention(name, c) for c in Convention}
    if len(renderings) != 4:
        return False
    # Verify round-trip: each rendering normalises back to original snake_case
    snake = apply_convention(name, Convention.snake_case)
    for c in Convention:
        rendered = apply_convention(name, c)
        back = apply_convention(rendered, Convention.snake_case)
        if back != snake:
            return False
    return True


# ── Python builtins / keywords to exclude ────────────────────────────────────

import builtins
import keyword

_BUILTINS = set(dir(builtins))
_KEYWORDS = set(keyword.kwlist)
_EXCLUDE  = _BUILTINS | _KEYWORDS | {
    # common stdlib names that appear as targets
    'self', 'cls', 'args', 'kwargs',
    # loop variables that are single chars and carry no real info
    # (we still watermark them if selected, just noting they're in the pool)
}



# ── Dynamic single-word extension ────────────────────────────────────────────
#
# Single-word variables (i, n, cnt, res...) cannot carry a 2-bit signal because
# camelCase and snake_case produce identical strings.
# We infer a natural suffix from the variable's context in the AST, then
# extend it to a two-word form so all 4 conventions are distinguishable.


def _infer_suffix(name: str, tree: ast.AST) -> str:
    """
    Infer a natural suffix for a single-word variable by examining
    how it is used in the AST.

    Priority order:
      1. Loop variable in range()         → _idx
      2. Loop variable (general)          → _item
      3. Assigned from len()              → _count
      4. Assigned from range()            → _range
      5. Assigned [] / list()             → _list
      6. Assigned {} / dict()             → _map
      7. Assigned set()                   → _set
      8. Assigned "" / str literal        → _str
      9. Assigned 0 / 0.0 (accumulator)  → _count  if name looks like counter
                                          → _val    otherwise
      10. Used as return value            → _result
      11. Used as function argument       → _arg
      12. Fallback                        → _var
    """
    # Rule 1: for <name> in range(...)
    for node in ast.walk(tree):
        if isinstance(node, ast.For):
            if isinstance(node.target, ast.Name) and node.target.id == name:
                if isinstance(node.iter, ast.Call):
                    func = node.iter.func
                    if isinstance(func, ast.Name) and func.id == 'range':
                        return '_idx'

    # Rule 2: for <name> in <something else>
    for node in ast.walk(tree):
        if isinstance(node, ast.For):
            if isinstance(node.target, ast.Name) and node.target.id == name:
                return '_item'

    # Rule 3 & 4: check what the variable is assigned FROM
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    val = node.value
                    # assigned from a function call
                    if isinstance(val, ast.Call):
                        func = val.func
                        fname = ''
                        if isinstance(func, ast.Name):
                            fname = func.id
                        elif isinstance(func, ast.Attribute):
                            fname = func.attr
                        if fname == 'len':              return '_count'
                        if fname == 'range':            return '_range'
                        if fname in ('sorted', 'list'): return '_list'
                        if fname in ('dict', 'zip'):   return '_map'
                        if fname == 'set':              return '_set'
                        if fname in ('str', 'input'):  return '_str'
                        if fname in ('int', 'float'):  return '_val'
                        if fname == 'sum':              return '_total'
                        if fname == 'max':              return '_max'
                        if fname == 'min':              return '_min'
                    # assigned from a literal
                    if isinstance(val, ast.List):      return '_list'
                    if isinstance(val, ast.Dict):      return '_map'
                    if isinstance(val, ast.Set):       return '_set'
                    if isinstance(val, ast.Constant):
                        if isinstance(val.value, str):   return '_str'
                        if isinstance(val.value, bool):  return '_flag'
                        if isinstance(val.value, float): return '_val'
                        if isinstance(val.value, int):
                            # 0 could be a counter or accumulator
                            if name in ('cnt', 'count', 'num', 'total',
                                        'c', 'k', 'n', 'm'):
                                return '_count'
                            return '_val'

    # Rule 10: used as return value
    for node in ast.walk(tree):
        if isinstance(node, ast.Return):
            if isinstance(node.value, ast.Name) and node.value.id == name:
                return '_result'

    # Rule 11: used as a function argument
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for arg in node.args:
                if isinstance(arg, ast.Name) and arg.id == name:
                    return '_arg'

    return '_var'   # fallback


def extend_single_word_variables(source: str):
    """
    Pre-process source by dynamically extending single-word variables
    to natural two-word forms using AST context inference.

    Examples (context-dependent):
        i  (in range loop)     → i_idx
        n  (from len())        → n_count
        res (returned)         → res_result
        arr (assigned [])      → arr_list
        cnt (assigned 0)       → cnt_count

    This makes previously un-embeddable variables embeddable so all 4
    naming conventions produce distinct strings.

    Returns:
        (extended_source, extension_map)
        extension_map: {original_name -> extended_name}
    """
    if _G.is_active():
        return _extend_guarded(source)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source, {}

    collector = _VariableCollector()
    collector.visit(tree)
    all_names = set(collector.seen.keys())

    extension_map = {}
    for name in all_names:
        if name in _EXCLUDE:
            continue
        if name.startswith('_'):
            continue   # skip private/internal names — leading _ lost after convention change
        if is_embeddable(name):
            continue   # already embeddable — skip

        # Infer suffix from context
        suffix = _infer_suffix(name, tree)
        # Normalize base to lowercase so result is valid snake_case
        # e.g. 'M' → 'm_count',  'MAX' → 'max_val'  (not 'M_count')
        base_lower = name.lower()
        candidate = f"{base_lower}{suffix}"

        # Avoid clashes with existing names
        base = candidate
        counter = 1
        while candidate in all_names or candidate in extension_map.values():
            candidate = f"{base}_{counter}"
            counter += 1

        extension_map[name] = candidate

    if not extension_map:
        return source, {}

    return rename_variables(source, extension_map), extension_map

def _extend_guarded(source: str):
    """Extension under guards: skip names with intrinsic binding roles, and pick
    suffixes whose case- and underscore-insensitive key is unused, so later
    convention changes can never merge two identifiers."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source, {}
    ctx = _G.ctx_of(source)
    collector = _VariableCollector()
    collector.visit(tree)
    all_names = set(collector.seen.keys())
    taken = {_G.key(n) for n in ctx.identifiers} | _G.BUILTIN_KEYS
    extension_map = {}
    for name in sorted(all_names, key=lambda n: collector.seen[n]):
        if (name in _EXCLUDE or name.startswith('_') or is_embeddable(name)
                or ctx.blocks_extension(name)):
            continue
        base = f'{name.lower()}{_infer_suffix(name, tree)}'
        candidate, counter = base, 1
        while (candidate in all_names or candidate in extension_map.values()
               or _G.key(candidate) in taken):
            candidate, counter = f'{base}_{counter}', counter + 1
        extension_map[name] = candidate
        taken.add(_G.key(candidate))
    if not extension_map:
        return source, {}
    return _rename_unguarded(source, extension_map), extension_map


# ── AST variable extractor ────────────────────────────────────────────────────

class _VariableCollector(ast.NodeVisitor):
    """
    Walk the AST and collect all Names that are assigned to
    (Store context) or are function/lambda parameters.

    We record first-occurrence order so the list is deterministic
    given the same source (same as AST walk order = top-down, left-right).
    """

    def __init__(self) -> None:
        self.seen: dict[str, int] = {}   # name → first-seen order
        self._counter = 0

    def _record(self, name: str) -> None:
        if name not in self.seen and name not in _EXCLUDE:
            self.seen[name] = self._counter
            self._counter += 1

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store):
            self._record(node.id)
        self.generic_visit(node)

    def visit_arg(self, node: ast.arg) -> None:
        self._record(node.arg)
        self.generic_visit(node)

    # Also catch loop variables (for x in ..., for (a,b) in ...)
    def visit_For(self, node: ast.For) -> None:
        self._record_target(node.target)
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self._record_target(node.target)
        self.generic_visit(node)

    def _record_target(self, target: ast.expr) -> None:
        if isinstance(target, ast.Name):
            self._record(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._record_target(elt)


def extract_variables(source: str, embeddable_only: bool = True) -> List[str]:
    """
    Parse *source* and return ordered list of user-defined variable names.

    embeddable_only=True (default): only multi-word names where all 4
    conventions produce distinct strings. Single-word names like num/k/x
    cannot carry a reliable 2-bit signal (camelCase == snake_case for them).
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        raise ValueError(f"Cannot parse source: {e}") from e
    collector = _VariableCollector()
    collector.visit(tree)
    names = sorted(collector.seen.keys(), key=lambda n: collector.seen[n])
    if embeddable_only:
        if _G.is_active():
            # frozen names keep their pool position as non-voting placeholders
            ctx = _G.ctx_of(source)
            return [n for n in names
                    if is_embeddable(n) or (ctx.blocks(n) and not n.startswith('_'))]
        names = [n for n in names if is_embeddable(n)]
    return names


# ── AST-level renamer ─────────────────────────────────────────────────────────

class _Renamer(ast.NodeTransformer):
    """Replace all Name/arg nodes according to a rename map."""

    def __init__(self, rename_map: Dict[str, str]) -> None:
        self.rename_map = rename_map

    def visit_Name(self, node: ast.Name) -> ast.Name:
        node.id = self.rename_map.get(node.id, node.id)
        return node

    def visit_arg(self, node: ast.arg) -> ast.arg:
        node.arg = self.rename_map.get(node.arg, node.arg)
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.FunctionDef:
        # Don't rename the function name itself
        self.generic_visit(node)
        return node

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        self.generic_visit(node)
        return node


def rename_variables(source: str, rename_map: Dict[str, str]) -> str:
    """
    Apply *rename_map* to all variable/arg occurrences in *source*.

    Returns the transformed source as a string (using ast.unparse,
    so formatting will be normalised — this is acceptable for our pipeline).
    Under guards, frozen names are never renamed.
    """
    if _G.is_active():
        ctx = _G.ctx_of(source)
        rename_map = {k: v for k, v in rename_map.items() if not ctx.blocks(k)}
    return _rename_unguarded(source, rename_map)


def _rename_unguarded(source: str, rename_map: Dict[str, str]) -> str:
    tree = ast.parse(source)
    new_tree = _Renamer(rename_map).visit(tree)
    ast.fix_missing_locations(new_tree)
    return ast.unparse(new_tree)


# ── Self-test ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    sample = """
def analyze_distribution(numbers):
    total_count = len(numbers)
    sorted_numbers = sorted(numbers)
    mean_value = sum(numbers) / total_count
    for num in numbers:
        deviation = abs(num - mean_value)
    result = {'mean': mean_value}
    return result
"""
    vars_ = extract_variables(sample)
    print(f"Variables ({len(vars_)}): {vars_}")

    print("\nConvention detection:")
    for name in ["total_count", "totalCount", "TotalCount", "TOTAL_COUNT", "k", "x"]:
        print(f"  {name:<20} → {detect_convention(name)}")

    print("\nApply conventions to 'mean_value':")
    for c in Convention:
        print(f"  {c.name:<12} → {apply_convention('mean_value', c)}")

    rename_map = {"mean_value": "meanValue", "total_count": "totalCount"}
    new_src = rename_variables(sample, rename_map)
    print(f"\nRenamed source:\n{new_src}")