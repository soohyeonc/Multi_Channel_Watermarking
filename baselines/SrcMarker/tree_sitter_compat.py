"""
Compat shim: SrcMarker's code calls `tree_sitter.Language("parser/languages.so", name)`.
We don't have a C compiler to build the .so, so we monkey-patch that form of the call
to return pre-built language bindings from the per-language pip packages
(tree-sitter-python, tree-sitter-java, tree-sitter-javascript, tree-sitter-cpp).

Import this module BEFORE any other code that calls `tree_sitter.Language(...)`.

    import tree_sitter_compat  # noqa: F401 — side-effect patch
    import tree_sitter         # then normal imports
"""
import importlib
import tree_sitter

_LANG_MODULES = {
    'python':     'tree_sitter_python',
    'java':       'tree_sitter_java',
    'javascript': 'tree_sitter_javascript',
    'cpp':        'tree_sitter_cpp',
    'c':          'tree_sitter_cpp',   # cpp parser handles C too for SrcMarker's purposes
}

_real_Language = tree_sitter.Language


def _patched_Language(*args, **kwargs):
    """Accept both the legacy `(path, name)` and native capsule-based signatures."""
    # Legacy: (path_or_capsule, name) or (path=..., name=...)
    path = args[0] if args else kwargs.get('path')
    name = (args[1] if len(args) >= 2 else kwargs.get('name'))

    if isinstance(path, str) and path.endswith('.so') and name:
        mod_name = _LANG_MODULES.get(name)
        if mod_name is None:
            raise ValueError(f'tree_sitter_compat: unsupported language "{name}"')
        mod = importlib.import_module(mod_name)
        return _real_Language(mod.language(), name)
    return _real_Language(*args, **kwargs)


tree_sitter.Language = _patched_Language


if __name__ == "__main__":
    # sanity
    for n in _LANG_MODULES:
        lang = tree_sitter.Language('parser/languages.so', n)
        print(f'  {n}: {lang}')
