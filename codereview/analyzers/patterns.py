"""AST-based checks for patterns the external linters do not cover.

The predecessor of this module matched substrings against raw source lines,
which fired on comments, string literals and any line that merely mentioned
``for``. Walking the AST costs the same and only reports real code.
"""

from __future__ import annotations

import ast
from pathlib import Path

from ..models import CodeIssue, IssueCategory, Severity
from .base import Analyzer


class PatternAnalyzer(Analyzer):
    """Detect performance and correctness anti-patterns structurally."""

    name = "patterns"

    def analyze(self, path: Path, source: str) -> list[CodeIssue]:
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            return [
                CodeIssue(
                    file=str(path),
                    category=IssueCategory.BUG,
                    severity=Severity.CRITICAL,
                    message=f"file does not parse: {exc.msg}",
                    line=exc.lineno,
                    column=exc.offset,
                    code="syntax-error",
                    tool=self.name,
                )
            ]

        visitor = _PatternVisitor(str(path), self.name)
        visitor.visit(tree)
        return visitor.issues


class _PatternVisitor(ast.NodeVisitor):
    # ast.NodeVisitor dispatches on CamelCase method names, so snake_case is
    # not an option here.
    # pylint: disable=invalid-name

    def __init__(self, file: str, tool: str) -> None:
        self.file = file
        self.tool = tool
        self.issues: list[CodeIssue] = []
        self.loop_depth = 0

    # -- reporting ---------------------------------------------------------

    def report(  # pylint: disable=too-many-arguments
        self,
        node: ast.AST,
        *,
        category: IssueCategory,
        severity: Severity,
        code: str,
        message: str,
        suggestion: str | None = None,
    ) -> None:
        self.issues.append(
            CodeIssue(
                file=self.file,
                category=category,
                severity=severity,
                message=message,
                line=getattr(node, "lineno", None),
                column=getattr(node, "col_offset", None),
                code=code,
                tool=self.tool,
                suggestion=suggestion,
            )
        )

    # -- loop tracking -----------------------------------------------------

    def visit_For(self, node: ast.For) -> None:
        self._visit_loop(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self._visit_loop(node)

    def visit_While(self, node: ast.While) -> None:
        self._visit_loop(node)

    def _visit_loop(self, node: ast.For | ast.AsyncFor | ast.While) -> None:
        if isinstance(node, (ast.For, ast.AsyncFor)):
            self._check_range_len(node)
            self._check_dict_keys(node)
            if self.loop_depth >= 1:
                self._check_nested_equality(node)

        self.loop_depth += 1
        self.generic_visit(node)
        self.loop_depth -= 1

    # -- individual checks -------------------------------------------------

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        # Only strings are worth flagging here. `list += [...]` looks similar but
        # compiles to an in-place extend, so it does not have the quadratic
        # behaviour that repeated string concatenation does.
        if self.loop_depth and isinstance(node.op, ast.Add) and _is_string(node.value):
            self.report(
                node,
                category=IssueCategory.PERFORMANCE,
                severity=Severity.MEDIUM,
                code="string-concat-in-loop",
                message=(
                    "String built by repeated concatenation inside a loop; "
                    "this is quadratic in the number of iterations"
                ),
                suggestion="Append to a list and call ''.join(parts) once after the loop.",
            )
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        self._check_redundant_comprehension(node)
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        self._check_type_equality(node)
        self._check_membership_in_literal(node)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._check_mutable_defaults(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._check_mutable_defaults(node)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self._check_swallowed_exception(node)
        self.generic_visit(node)

    def _check_redundant_comprehension(self, node: ast.Call) -> None:
        """``set([x for x in y])`` builds a throwaway list first."""
        name = _called_name(node)
        if name not in {"set", "dict", "list", "tuple", "sum", "any", "all"}:
            return
        if len(node.args) != 1 or node.keywords:
            return
        if not isinstance(node.args[0], ast.ListComp):
            return

        replacement = {
            "set": "a set comprehension: {x for x in ...}",
            "dict": "a dict comprehension: {k: v for ...}",
            "list": "the comprehension directly, without wrapping it in list()",
            "tuple": "a generator expression: tuple(x for x in ...)",
        }.get(name, "a generator expression, which avoids materialising the list")

        self.report(
            node,
            category=IssueCategory.PERFORMANCE,
            severity=Severity.LOW,
            code="redundant-list-comprehension",
            message=f"{name}() is given a list comprehension, which allocates an intermediate list",
            suggestion=f"Use {replacement}.",
        )

    def _check_range_len(self, node: ast.For | ast.AsyncFor) -> None:
        """``for i in range(len(xs))`` almost always wants enumerate."""
        if _called_name(node.iter) != "range":
            return
        args = getattr(node.iter, "args", [])
        if len(args) != 1 or _called_name(args[0]) != "len":
            return

        self.report(
            node,
            category=IssueCategory.READABILITY,
            severity=Severity.LOW,
            code="range-len",
            message="Iterating over range(len(...)) instead of the sequence itself",
            suggestion="Use `for index, value in enumerate(sequence)`.",
        )

    def _check_dict_keys(self, node: ast.For | ast.AsyncFor) -> None:
        iterator = node.iter
        if (
            isinstance(iterator, ast.Call)
            and isinstance(iterator.func, ast.Attribute)
            and iterator.func.attr == "keys"
            and not iterator.args
        ):
            self.report(
                node,
                category=IssueCategory.READABILITY,
                severity=Severity.LOW,
                code="explicit-dict-keys",
                message="Iterating a mapping's .keys() explicitly",
                suggestion="Iterate the mapping directly: `for key in mapping`.",
            )

    def _check_nested_equality(self, node: ast.For | ast.AsyncFor) -> None:
        """A nested loop whose body only compares the two loop variables."""
        outer_target = _target_names(node.target)
        for child in ast.walk(node):
            if not isinstance(child, ast.Compare) or len(child.ops) != 1:
                continue
            if not isinstance(child.ops[0], ast.Eq):
                continue
            names = {_name_of(child.left), _name_of(child.comparators[0])}
            if None in names or not names & outer_target:
                continue

            self.report(
                node,
                category=IssueCategory.PERFORMANCE,
                severity=Severity.MEDIUM,
                code="quadratic-membership",
                message=(
                    "Nested loops compare elements pairwise, which is O(n*m)"
                ),
                suggestion=(
                    "Build a set from the inner sequence once and test membership, "
                    "or use set intersection."
                ),
            )
            return

    def _check_membership_in_literal(self, node: ast.Compare) -> None:
        """``x in [a, b, c]`` inside a loop scans the list on every iteration."""
        if not self.loop_depth or len(node.ops) != 1:
            return
        if not isinstance(node.ops[0], (ast.In, ast.NotIn)):
            return
        target = node.comparators[0]
        if not isinstance(target, ast.List) or len(target.elts) < 4:
            return

        self.report(
            node,
            category=IssueCategory.PERFORMANCE,
            severity=Severity.LOW,
            code="membership-against-list",
            message="Membership test against a list literal inside a loop is O(n) per check",
            suggestion="Use a set literal `{...}`, which tests membership in constant time.",
        )

    def _check_type_equality(self, node: ast.Compare) -> None:
        if len(node.ops) != 1 or not isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            return
        if _called_name(node.left) != "type" and _called_name(node.comparators[0]) != "type":
            return

        self.report(
            node,
            category=IssueCategory.READABILITY,
            severity=Severity.LOW,
            code="type-equality",
            message="Type compared with == instead of isinstance()",
            suggestion="Use isinstance(value, T), which also accepts subclasses.",
        )

    def _check_mutable_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        """A mutable default is created once and shared by every call."""
        defaults = [*node.args.defaults, *[d for d in node.args.kw_defaults if d is not None]]
        for default in defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                kind = type(default).__name__.lower()
                self.report(
                    default,
                    category=IssueCategory.BUG,
                    severity=Severity.HIGH,
                    code="mutable-default-argument",
                    message=(
                        f"Default argument of '{node.name}' is a mutable {kind}; "
                        "it is shared across every call"
                    ),
                    suggestion="Default to None and build the value inside the function body.",
                )

    def _check_swallowed_exception(self, node: ast.ExceptHandler) -> None:
        body_is_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
        if node.type is None:
            self.report(
                node,
                category=IssueCategory.BUG,
                severity=Severity.MEDIUM,
                code="bare-except",
                message="Bare `except:` also catches KeyboardInterrupt and SystemExit",
                suggestion="Catch the specific exceptions you can actually handle.",
            )
        elif body_is_pass:
            self.report(
                node,
                category=IssueCategory.BUG,
                severity=Severity.MEDIUM,
                code="silenced-exception",
                message="Exception is caught and discarded without logging or handling",
                suggestion=(
                    "Log the exception, re-raise it, or explain the suppression "
                    "in a comment."
                ),
            )


# -- helpers ---------------------------------------------------------------


def _called_name(node: ast.AST | None) -> str | None:
    """Name of the function being called, for plain and dotted calls alike."""
    if not isinstance(node, ast.Call):
        return None
    return _name_of(node.func)


def _name_of(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _is_string(node: ast.AST) -> bool:
    """Whether the expression is obviously a string at parse time."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_string(node.left) or _is_string(node.right)
    if isinstance(node, ast.Call):
        return _called_name(node) in {"str", "repr", "format"}
    return False


def _target_names(target: ast.AST) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        names: set[str] = set()
        for element in target.elts:
            names |= _target_names(element)
        return names
    return set()
