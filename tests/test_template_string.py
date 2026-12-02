import ast
import sys

import pytest
from pysource_minimize import minimize
from pysource_minimize._minimize import minimize_ast


@pytest.mark.skipif(
    sys.version_info < (3, 14), reason="template strings are a 3.14 feature"
)
def test_template_string():
    assert minimize("t'{bug +a } abc'", lambda source: "t'{bug" in source) == "t'{bug}'"


@pytest.mark.skipif(
    sys.version_info < (3, 14), reason="template strings are a 3.14 feature"
)
def test_preserve_interpolation_text_while_minimizing():
    source = "unused = 1\nt'{\n    value,\n} text'"
    result = minimize(source, lambda source: "\n    value," in source)
    assert ast.dump(ast.parse(result)) == ast.dump(ast.parse("t'{\n    value,\n}'"))


@pytest.mark.skipif(
    sys.version_info < (3, 14), reason="template strings are a 3.14 feature"
)
@pytest.mark.parametrize("text", ["", " ", "# comment", "lambda: 0", "x:=0", None])
@pytest.mark.parametrize("expression", ["()", "{**value}", "(lambda *, x: x)"])
def test_minimize_ast_preserves_original_interpolation_text(text, expression):
    tree = ast.parse("t'{" + expression + "}'")
    tree.body[0].value.values[0].str = text
    original = ast.dump(tree)
    result = minimize_ast(tree, lambda candidate: ast.dump(candidate) == original)
    assert ast.dump(result) == original
