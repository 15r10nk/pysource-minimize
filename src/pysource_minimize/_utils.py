import ast
import importlib
import sys
from typing import Any

if sys.version_info >= (3, 9):
    _BaseUnparser: Any
    if sys.version_info >= (3, 15):
        _BaseUnparser = importlib.import_module("_ast_unparse").Unparser
    else:
        _BaseUnparser = getattr(ast, "_Unparser")

    class _Unparser(_BaseUnparser):
        def visit_withitem(self, node):
            # https://github.com/15r10nk/pysource-minimize/issues/59
            # Preserve `with ((a, b)):`: `with (a, b):` parses as two managers,
            # not one tuple manager.
            # This may add redundant parentheses for empty tuples or multiple
            # withitems, e.g. `with ((a, b)), ((c, d)):`. Other unparse roundtrip
            # problems are not covered by this workaround.
            tuple_context = isinstance(node.context_expr, ast.Tuple) and (
                node.optional_vars is None
            )
            if tuple_context:
                self.write("(")
            super().visit_withitem(node)
            if tuple_context:
                self.write(")")

    def unparse(tree):
        return _Unparser().visit(tree)

else:
    from astunparse import unparse as _unparse  # type: ignore

    def unparse(tree):
        return _unparse(tree).strip()


def parse(source: str) -> ast.Module:
    return ast.parse(source, type_comments=True)


__all__ = ("unparse",)
