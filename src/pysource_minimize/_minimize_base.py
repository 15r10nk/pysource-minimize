import ast
import copy
import sys
from typing import List
from typing import Union

TESTING = False


def is_block(nodes):
    return (
        isinstance(nodes, list)
        and nodes
        and all(isinstance(n, ast.stmt) for n in nodes)
    )


if sys.version_info < (3, 13):
    ast_const_types = (ast.Constant, ast.NameConstant)
else:
    ast_const_types = (ast.Constant,)


class CouldNotMinimize(ValueError):
    """Raised to indicate that the source code could not be minimized."""


class StopMinimization(Exception):
    pass


class CoverageRequired(Exception):
    pass


def coverage_required():
    if TESTING:
        raise CoverageRequired()


def equal_ast(lhs, rhs):
    if type(lhs) != type(rhs):
        return False

    elif isinstance(lhs, list):
        if len(lhs) != len(rhs):
            return False

        return all(equal_ast(l, r) for l, r in zip(lhs, rhs))

    elif isinstance(lhs, ast.AST):
        return all(
            equal_ast(getattr(lhs, field), getattr(rhs, field))
            for field in lhs._fields
            if field not in ("ctx",)
        )
    else:
        return lhs == rhs
        assert False, f"unexpected type {type(lhs)}"


class ValueWrapper(ast.AST):
    def __init__(self, value=None):
        self.value = value

    def __repr__(self):
        return f"ValueWrapper({self.value!r})"

    def __eq__(self, other):
        return self.value == other


def arguments(
    node: Union[ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda],
) -> List[ast.arg]:
    args = node.args
    l = [*args.args, args.vararg, *args.kwonlyargs, args.kwarg]

    l += args.posonlyargs

    return [arg for arg in l if arg is not None]


class MinimizeBase:
    allow_multiple_mappings = False

    def __init__(self, original_ast, checker, progress_callback, retries=0):
        self.checker = checker
        self.progress_callback = progress_callback
        self.stop = False

        # duplicate nodes like ast.Load()
        class UniqueObj(ast.NodeTransformer):
            def visit(self, node):
                if not node._fields:
                    return type(node)()
                return super().visit(node)

        self.original_ast = UniqueObj().visit(copy.deepcopy(original_ast))

        self.original_nodes_number = self.nodes_of(self.original_ast)

        # Capture clean values before wrapping optional fields. Rebuilt nodes
        # have different identities, so compare values while rebuilding them.
        self._interpolation_values = {}
        if sys.version_info >= (3, 14):
            self._interpolation_values = {
                id(node): ast.dump(node.value)
                for node in ast.walk(self.original_ast)
                if isinstance(node, ast.Interpolation)
            }

        def wrap(value):
            if isinstance(value, ast.AST):
                return value
            elif isinstance(value, list):
                return [wrap(e) for e in value]
            elif isinstance(value, (type(None), int, str, bytes)):
                return ValueWrapper(value)
            else:
                assert False

        for node in ast.walk(self.original_ast):
            for name, value in ast.iter_fields(node):
                if (type(node).__name__, name) in [
                    ("arguments", "kw_defaults"),
                    ("Nonlocal", "names"),
                    ("Global", "names"),
                    ("MatchClass", "kwd_attrs"),
                    ("Dict", "keys"),
                ]:
                    setattr(node, name, wrap(value))

        # Retain the source nodes for as long as their IDs are used in mappings.
        self._nodes_by_id = {id(node): node for node in ast.walk(self.original_ast)}
        if TESTING:
            assert len(self._nodes_by_id) == self.nodes_of(self.original_ast)

        self.replaced = {}

        self.start(self.original_ast)

        try:
            initial_tree = self.get_ast(self.original_ast)
            if not any(self.checker(initial_tree) for _ in range(max(retries, 0) + 1)):
                raise CouldNotMinimize("checker return False: nothing to minimize here")

            self.minimize_stmt(self.original_ast)
        except StopMinimization:
            self.stop = True

    def start(self, ast: ast.AST):
        pass

    def get_ast(self, node, replaced={}):
        replaced = {**self.replaced, **replaced}

        def resolve(node_id):
            while node_id in replaced:
                replacement = replaced[node_id]
                if not isinstance(replacement, int):
                    return replacement
                node_id = replacement
            return self._nodes_by_id[node_id]

        def expand(node_id):
            replacement = resolve(node_id)
            if isinstance(replacement, list):
                for child in replacement:
                    yield from expand(child)
            else:
                yield replacement

        def rebuild_list(nodes, name, apply_replacements=True):
            block = apply_replacements and is_block(nodes)
            replace_items = apply_replacements and all(
                isinstance(child, ast.AST) for child in nodes
            )
            result = []
            for child in nodes:
                if replace_items and id(child) in self._nodes_by_id:
                    result.extend(rebuild(value) for value in expand(id(child)))
                else:
                    result.append(rebuild(child))

            if not result and block and name not in ("orelse", "finalbody"):
                return [ast.Pass()]

            if block:
                result = [
                    ast.Expr(value=value) if isinstance(value, ast.expr) else value
                    for value in result
                ]

            return result

        def rebuild(node):
            if isinstance(node, ValueWrapper):
                return copy.deepcopy(node.value)
            if not isinstance(node, ast.AST):
                return copy.deepcopy(node)

            fields = {}
            node_id = id(node)
            for name, child in ast.iter_fields(node):
                key = (node_id, name)
                if key in replaced:
                    child = replaced[key]
                    fields[name] = (
                        rebuild_list(child, name, apply_replacements=False)
                        if isinstance(child, list)
                        else rebuild(child)
                    )
                elif isinstance(child, list):
                    fields[name] = rebuild_list(child, name)
                else:
                    if id(child) in self._nodes_by_id:
                        child = resolve(id(child))
                        assert not isinstance(child, list)
                    fields[name] = rebuild(child)

            # Build only surviving nodes. Keep locations and
            # custom metadata, without sharing mutable state with the checker.
            result = type(node)(**fields)
            for name, value in vars(node).items():
                if name not in node._fields:
                    setattr(result, name, copy.deepcopy(value))
            if sys.version_info >= (3, 14) and isinstance(result, ast.Interpolation):
                self._update_interpolation(
                    result, self._interpolation_values.get(node_id)
                )
            return result

        tmp_ast = rebuild(node)

        if TESTING:
            for node in ast.walk(tmp_ast):
                for field in node._fields:
                    assert hasattr(
                        node, field
                    ), f"{node.__class__.__name__}.{field} is not defined"

                for field, value in ast.iter_fields(node):
                    if isinstance(value, list):
                        assert not any(isinstance(e, ValueWrapper) for e in value)
                    else:
                        assert not isinstance(value, ValueWrapper)

                if isinstance(node, ast.arguments):
                    assert len(node.kw_defaults) == len(node.kwonlyargs)
                    assert len(node.defaults) <= len(node.posonlyargs) + len(node.args)

        return tmp_ast

    def get_current_node(self, ast_node):
        return self.get_ast(ast_node)

    def get_current_tree(self, replaced):
        tree = self.get_ast(self.original_ast, replaced)
        ast.fix_missing_locations(tree)
        return tree

    if sys.version_info >= (3, 14):

        def _update_interpolation(self, node: ast.Interpolation, original_value):
            # Preserve original text, including invalid text under test,
            # until an edit changes the interpolation's value.
            if original_value == ast.dump(node.value):
                return
            # https://github.com/python/cpython/issues/138774
            # Interpolation.str=None is supported since 3.14.1 / 3.15.0a2.
            if sys.version_info[:3] == (3, 14, 0):
                f_str = ast.JoinedStr(
                    [
                        ast.FormattedValue(
                            value=node.value, conversion=-1, format_spec=None
                        )
                    ]
                )
                f_str_repr = ast.unparse(f_str)
                if f_str_repr.startswith(("f'''", 'f"""')):
                    node.str = f_str_repr[5:-4]  # strip f"""{...}"""
                else:
                    node.str = f_str_repr[3:-2]  # strip f"{...}"
            else:
                setattr(node, "str", None)

    @staticmethod
    def nodes_of(tree):
        return len(list(ast.walk(tree)))

    def try_with(self, replaced={}):
        """
        returns True if the minimization was successful
        """

        if TESTING and not self.allow_multiple_mappings:
            double_defined = self.replaced.keys() & replaced.keys()
            assert (
                not double_defined
            ), f"the keys {double_defined} are mapped a second time"

        tree = self.get_current_tree(replaced)

        for node in ast.walk(tree):
            if isinstance(node, ast.Delete) and any(
                isinstance(target, ast_const_types) for target in node.targets
            ):
                # code like:
                # delete None
                return False

        valid_minimization = False

        try:
            valid_minimization = self.checker(tree)
        except StopMinimization:
            valid_minimization = True
            raise
        finally:
            if valid_minimization:
                self.replaced.update(replaced)
                self.progress_callback(self.nodes_of(tree), self.original_nodes_number)

        return valid_minimization

    def try_attr(self, node, attr_name, new_attr):
        return self.try_with({(id(node), attr_name): new_attr})

    def try_node(self, old_node, new_node):
        return self.try_with({id(old_node): new_node})

    def try_without(self, nodes):
        return self.try_with({id(n): [] for n in nodes})

    def try_none(self, node):
        if node is None:
            return True
        return self.try_with({id(node): None})

    def try_only(self, node, *children) -> bool:
        for child in children:
            if isinstance(child, list):
                if self.try_with({id(node): [id(c) for c in child]}):
                    return True
            elif child is None:
                continue
            else:
                if self.try_with({id(node): id(child)}):
                    return True
        return False

    def try_only_minimize(self, node, *children):
        children = [child for child in children if child is not None]

        for child in children:
            if self.try_only(node, child):
                self.minimize(child)
                return True

        for child in children:
            self.minimize(child)
        return False

    def minimize(self, o):
        raise NotImplementedError
