import ast
import random
from unittest.mock import Mock

import pytest
from inline_snapshot import snapshot
from inline_snapshot.extra import raises
from pysource_minimize import CouldNotMinimize
from pysource_minimize import minimize
from pysource_minimize._minimize import minimize_ast


@pytest.mark.parametrize(
    "first_check_result, expected_error",
    [
        (
            False,
            snapshot(
                "CouldNotMinimize: Source code cannot be minimized: the error failed to reproduce after roundtripping the source using `ast.parse()` and `ast.unparse()`"
            ),
        ),
        (
            True,
            snapshot(
                "CouldNotMinimize: checker return False: nothing to minimize here"
            ),
        ),
    ],
)
def test_minimize_raises_when_checker_stops_reproducing(
    first_check_result, expected_error
):
    """Test the exception raised if a callback stops reproducing on the original source.

    For example, a callback checking for a timeout might return `True` if
    execution exceeds the time limit, and `False` if it finishes in time.
    Execution time can vary with machine load, so a program close to the
    limit can yield different results on each run.
    """
    checker = Mock(side_effect=[first_check_result, False])

    with raises(expected_error):
        minimize("x = 1", checker, retries=0)

    assert checker.call_count == (2 if first_check_result else 1)


@pytest.mark.parametrize("retries", [0, 1, 2])
def test_minimize_retries_before_raising_could_not_minimize(retries):
    checker = Mock(return_value=False)

    with pytest.raises(CouldNotMinimize):
        minimize("x = 1", checker, retries=retries)

    assert checker.call_count == retries + 1


def test_minimize_flaky_checker():
    """Flaky checkers are retried on initial checks and across passes."""
    rng = random.Random(0)

    def flaky_checker(source: str) -> bool:
        return "bug" in source and rng.random() < 0.5

    source = """
def f():
    print("bug" + "other string")
    return 1 + 1
f()
"""
    assert minimize(source, flaky_checker, retries=10) == '"""bug"""'


def test_minimize_does_not_retry_step_checks():
    """Deterministic step checks are not retried within a pass."""
    calls = 0

    def checker(source: str) -> bool:
        nonlocal calls
        calls += 1
        return "x = 1" in source

    assert minimize("x = 1\ny = 2\n", checker, retries=1) == "x = 1"
    calls_with_retries_1 = calls

    calls = 0
    assert minimize("x = 1\ny = 2\n", checker, retries=0) == "x = 1"
    calls_with_retries_0 = calls

    # retries=1 runs one extra pass when no progress is made, without doubling every step check
    assert calls_with_retries_1 <= calls_with_retries_0 * 2


def test_minimize_ast_flaky_checker():
    """minimize_ast retries flaky AST checkers when retries > 0."""
    calls = 0

    def flaky_ast_checker(tree: ast.AST) -> bool:
        nonlocal calls
        calls += 1
        return "bug" in ast.unparse(tree) and calls % 2 == 0

    tree = ast.parse("x = 1\ny = 'bug'\n")
    minimized = minimize_ast(tree, flaky_ast_checker, retries=1)
    assert ast.unparse(minimized) == '"""bug"""'


def test_minimize_preserves_value_error_from_checker():
    """A checker's own errors are not mistaken for a failed reproduction."""
    error = ValueError("error in checker")
    checker = Mock(side_effect=[True, error])

    with pytest.raises(ValueError) as exc_info:
        minimize("x = 1", checker)

    assert exc_info.value is error


@pytest.mark.parametrize("source", ["(", "f'{{x}'"])
@pytest.mark.parametrize("compilable", [True, False])
def test_minimize_rejects_unparsable_source(source, compilable):
    with pytest.raises(CouldNotMinimize, match="Source code cannot be parsed") as error:
        minimize(source, lambda code: True, compilable=compilable)

    assert isinstance(error.value.__cause__, SyntaxError)
