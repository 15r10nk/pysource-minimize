import ast
import subprocess
import sys

import pytest
from pysource_minimize import minimize
from pysource_minimize._utils import parse
from pysource_minimize._utils import unparse


def test_import_without_preloading_unparser():
    # pytest or another import can initialize ast._Unparser and hide an
    # incompatible lookup of the lazily loaded unparser in a fresh process.
    subprocess.run(
        [sys.executable, "-c", "import pysource_minimize"],
        check=True,
        capture_output=True,
        text=True,
    )


def with_source(items, is_async):
    source = f"with {items}:\n    pass"
    if is_async:
        source = "async def f():\n    async " + source.replace("\n", "\n    ")
    return source


@pytest.mark.parametrize("is_async", [False, True], ids=["with", "async-with"])
@pytest.mark.parametrize(
    "items",
    [
        "((a,))",
        "((a, b))",
        "(())",
        "(((a, b), c))",
        "((a, b)) as value",
        "((a, b)), c",
        "a, ((b, c))",
        "(a, b), (c, d)",
        "a, b",
    ],
)
def test_unparse_preserves_with_contexts(items, is_async):
    source = with_source(items, is_async)
    tree = parse(source)
    original = ast.dump(tree)

    result = unparse(tree)

    assert ast.dump(parse(result)) == original
    assert ast.dump(tree) == original
    compile(result, "<result>", "exec")


def test_minimize_preserves_tuple_context_manager():
    source = "unused = 1\nwith ((a, b)):\n    pass"

    def checker(code):
        return any(
            isinstance(node, ast.With)
            and len(node.items) == 1
            and isinstance(node.items[0].context_expr, ast.Tuple)
            and len(node.items[0].context_expr.elts) == 2
            for node in ast.walk(parse(code))
        )

    result = minimize(source, checker)
    tree = parse(result)
    assert len(tree.body) == 1
    # Names can be simplified while the tuple and its two elements remain.
    assert checker(result)
