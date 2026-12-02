from __future__ import annotations

import ast
import sys
from dataclasses import dataclass

import pytest
from pysource_minimize import minimize

from .test_remove_one import count_nodes
from .utils import testing_enabled as enable_testing


@dataclass(frozen=True)
class Reduction:
    name: str
    before: str
    after: str
    min_python: tuple[int, int] = (3, 8)


# Each reference describes one unit of complexity, not every possible shortcut.
REFERENCE_REDUCTIONS = [
    Reduction("expression", "a", "pass"),
    Reduction("name", "[a]", "[0]"),
    Reduction("boolean", "True", "False"),
    Reduction("integer", "3", "1"),
    Reduction("string-character", "'ab'", "'a'"),
    Reduction("unary-expression", "-a", "a"),
    Reduction("binary-operand", "a + b", "a"),
    Reduction("list-item", "[a, b]", "[a]"),
    Reduction("call-argument", "f(a)", "f()"),
    Reduction("import-name", "import a, b", "import a"),
    Reduction("annotation", "x: T = 0", "x = 0"),
    Reduction("annotation-parentheses", "(x): T = 0", "x: T = 0"),
    Reduction("comprehension-filter", "[x for x in xs if p]", "[x for x in xs]"),
    Reduction(
        "comprehension-clause",
        "[x for x in xs for y in ys]",
        "[x for x in xs]",
    ),
    Reduction("async-generator", "(x async for x in xs)", "(x for x in xs)"),
    Reduction(
        "shared-match-alias",
        "match v:\n    case (1 as x) | (2 as x): pass",
        "match v:\n    case (1 | 2) as x: pass",
        min_python=(3, 10),
    ),
    Reduction(
        "grouped-match-alias",
        "match v:\n    case (1 as x) | (2 as x) | (4 as x): pass",
        "match v:\n    case ((1 | 2) as x) | (4 as x): pass",
        min_python=(3, 10),
    ),
    Reduction("template-text", "t'ab{v}'", "t'a{v}'", min_python=(3, 14)),
    Reduction("lazy-import", "lazy import a", "import a", min_python=(3, 15)),
    Reduction(
        "lazy-from-import",
        "lazy from a import b",
        "from a import b",
        min_python=(3, 15),
    ),
    Reduction(
        "dict-to-set-unpacking",
        "{**a for a in d}",
        "{*a for a in d}",
        min_python=(3, 15),
    ),
    Reduction(
        "set-comprehension-unpacking",
        "{*a for a in d}",
        "{a for a in d}",
        min_python=(3, 15),
    ),
]


@pytest.fixture(params=REFERENCE_REDUCTIONS, ids=lambda case: case.name)
def reduction(request):
    case = request.param
    if sys.version_info < case.min_python:
        pytest.skip(f"requires Python {case.min_python[0]}.{case.min_python[1]}")
    # Validate the fixtures without executing generated source.
    compile(case.before, "<before>", "exec")
    compile(case.after, "<after>", "exec")
    return case


def test_reference_weight(reduction):
    assert count_nodes(reduction.after) == count_nodes(reduction.before) - 1


def test_reference_minimization(reduction):
    before = ast.dump(ast.parse(reduction.before))
    after = ast.dump(ast.parse(reduction.after))

    def checker(source):
        return ast.dump(ast.parse(source)) in (before, after)

    # Match ASTs so formatting and parentheses introduced by unparse are harmless.
    # Accept no alternative reduction path that could hide a missing strategy.
    with enable_testing():
        result = minimize(reduction.before, checker, retries=0)
    assert ast.dump(ast.parse(result)) == after
