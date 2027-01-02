from __future__ import annotations

import ast
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from ._minimize_base import CouldNotMinimize
from ._minimize_base import equal_ast
from ._minimize_structure import MinimizeStructure
from ._minimize_unique_name import MinimizeUniqueName
from ._minimize_value import MinimizeValue
from ._utils import parse
from ._utils import unparse

default_strategies = (MinimizeStructure, MinimizeValue, MinimizeUniqueName)

_T = TypeVar("_T")


def _retry_checker(checker: Callable[[_T], bool], retries: int) -> Callable[[_T], bool]:
    if retries <= 0:
        return checker

    def retrying_checker(value: _T) -> bool:
        for _ in range(retries + 1):
            if checker(value):
                return True
        return False

    return retrying_checker


def _minimize_ast(
    original_ast: ast.AST,
    checker,
    *,
    progress_callback=lambda current, total: None,
    retries=1,
    checker_retries=1,
    strategies=default_strategies,
) -> ast.AST:
    last_success = 0

    current_ast = original_ast
    while last_success <= retries:
        new_ast = current_ast

        for Minimizer in default_strategies:
            minimizer = Minimizer(
                new_ast, checker, progress_callback, retries=checker_retries
            )
            new_ast = minimizer.get_current_tree({})
            if minimizer.stop:
                break

        minimized_something = not equal_ast(new_ast, current_ast)

        current_ast = new_ast

        if minimized_something:
            last_success = 0
        else:
            last_success += 1

    return current_ast


def minimize_ast(
    original_ast: ast.AST,
    checker,
    *,
    progress_callback=lambda current, total: None,
    retries=1,
    strategies=default_strategies,
) -> ast.AST:
    """
    minimizes the AST

    Args:
        ast: the ast to minimize
        checker: a function which gets the ast and returns `True` when the criteria is fulfilled.
        progress_callback: function which is called everytime the ast gets a bit smaller.
        retries: the number of retries which should be performed when the checker returns `False` on initial checks or the ast could not be minimized (useful for non deterministic issues)

    returns the minimized ast
    """
    return _minimize_ast(
        original_ast,
        checker,
        progress_callback=progress_callback,
        retries=retries,
        checker_retries=retries,
        strategies=strategies,
    )


def _minimize_source(
    source: str,
    checker: Callable[[str], bool],
    *,
    progress_callback: Callable[[int, int], object] = lambda current, total: None,
    retries: int = 1,
    checker_retries: int | None = None,
    compilable=True,
    strategies=default_strategies,
) -> str:
    """
    minimizes the source code

    Args:
        source: the source code to minimize
        checker: a function which gets the source and returns `True` when the criteria is fulfilled.
        progress_callback: function which is called everytime the source gets a bit smaller.
        retries: the number of retries which should be performed when the ast could be minimized (useful for non deterministic issues)
        compilable: make sure that the minimized code can also be compiled and not just parsed.

    returns the minimized source
    """

    try:
        original_ast = parse(source)
    except SyntaxError as error:
        raise CouldNotMinimize("Source code cannot be parsed") from error

    effective_checker_retries = retries if checker_retries is None else checker_retries

    def source_checker(new_ast):
        try:
            with warnings.catch_warnings():
                source = unparse(new_ast)
                warnings.simplefilter("ignore", SyntaxWarning)
                if compilable:
                    compile(source, "<string>", "exec")
        except:
            return False

        return checker(source)

    if not _retry_checker(source_checker, effective_checker_retries)(original_ast):
        raise CouldNotMinimize(
            "Source code cannot be minimized: the error failed to reproduce "
            "after roundtripping the source using `ast.parse()` and `ast.unparse()`"
        )

    minimized_ast = _minimize_ast(
        original_ast,
        source_checker,
        progress_callback=progress_callback,
        retries=retries,
        checker_retries=effective_checker_retries,
        strategies=strategies,
    )

    return unparse(minimized_ast)


def minimize(
    source: str,
    checker: Callable[[str], bool],
    *,
    progress_callback: Callable[[int, int], object] = lambda current, total: None,
    retries: int = 1,
    compilable=True,
) -> str:
    """
    minimizes the source code

    Args:
        source: the source code to minimize
        checker: a function which gets the source and returns `True` when the criteria is fulfilled.
        progress_callback: (deprecated) function which is called everytime the source gets a bit smaller.
        retries: the number of retries which should be performed when the ast could be minimized (useful for non deterministic issues)
        compilable: make sure that the minimized code can also be compiled and not just parsed.

    Warning:
        `progress_callback` is deprecated and should be implemented inside in `checker` where you can use the `len(source_code)`
        to calculate the progress.

    returns the minimized source
    """
    return _minimize_source(
        source,
        checker,
        progress_callback=progress_callback,
        retries=retries,
        compilable=compilable,
    )


def minimize_all(
    sources: dict[Path, str],
    checker: Callable[[dict[Path, str | None], Path], bool],
    *,
    retries: int = 1,
    compilable=True,
) -> dict[Path, str | None]:
    """
    minimizes multiple source codes.

    Args:
        sources: the source code to minimize
        checker: a function which gets the source and returns `True` when the criteria is fulfilled.
        retries: the number of retries which should be performed when the ast could be minimized (useful for non deterministic issues)
        compilable: make sure that the minimized code can also be compiled and not just parsed.

    Returns:
        a dict with the minimized sources. The values are `None` when the source file should be deleted
    """

    current_files: dict[Path, str | None] = dict(sources)

    def run_files(strategies, pass_retries, checker_retries):
        def tree_checker(new_source: str | None):
            result = checker({**current_files, current_file: new_source}, current_file)
            return result

        retrying_tree_checker = _retry_checker(tree_checker, checker_retries)

        for current_file in current_files.keys():
            file = current_files[current_file]
            if file is not None:
                if retrying_tree_checker(None):
                    current_files[current_file] = None
                    continue
                current_files[current_file] = _minimize_source(
                    file,
                    tree_checker,
                    retries=pass_retries,
                    checker_retries=checker_retries,
                    compilable=compilable,
                    strategies=strategies,
                )

    for current_file in list(current_files.keys()):
        new_files = {**current_files, current_file: None}
        if any(checker(new_files, current_file) for _ in range(max(retries, 0) + 1)):
            current_files = new_files

    run_files((default_strategies[0],), 0, retries)
    run_files(default_strategies, retries, retries)

    return current_files
