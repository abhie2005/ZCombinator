"""Validate the restricted Python skill language before any execution."""

from __future__ import annotations

import ast
import re
from typing import Any

ALLOWED_BUILTINS = {"str", "int", "float", "len", "range", "min", "max", "round", "abs"}
_ASYNC_OPS = {"goto", "click", "fill", "choose", "check", "read", "expect", "commit", "ask"}
_SYNC_OPS = {"step", "secret"}
_ANNOTATIONS = {"str", "int", "float", "bool", "list", "dict", "tuple"}
_RESERVED = ALLOWED_BUILTINS | {"ctx", "EFFECT", "VERIFY", "run"}
_COMPARISONS = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot)


def _literal_values(value: Any):
    if isinstance(value, dict):
        for item in value.values():
            yield from _literal_values(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _literal_values(item)
    elif type(value) in (str, int, float) and value != "":
        yield value


def _ctx_method(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        receiver = node.func.value
        if isinstance(receiver, ast.Name) and receiver.id == "ctx":
            return node.func.attr
    return None


def _await_method(node: ast.AST | None) -> str | None:
    return _ctx_method(node.value) if isinstance(node, ast.Await) else None


def _docstring(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


class _Checker:
    def __init__(self, params: list[str], values: dict | None, read_only: bool):
        self.params = params
        self.values = list(_literal_values(values or {}))
        self.read_only = read_only
        self.errors: list[str] = []
        self.locals: set[str] = set()
        self.commits: list[ast.Call] = []
        self.returns: list[ast.Return] = []

    def error(self, node: ast.AST, message: str) -> None:
        self.errors.append(f"line {getattr(node, 'lineno', 1)}: {message}")

    def literal(self, node: ast.AST, value: Any) -> None:
        if type(value) not in (str, int, float):
            return
        for source in self.values:
            if type(value) is str:
                text = str(source)
                embedded = (len(text) >= 3 or type(source) is not str) and bool(
                    re.search(r"(?<!\w)" + re.escape(text) + r"(?!\w)", value)
                )
                if value == text or embedded:
                    self.error(node, "literal contains a source parameter value")
                    return
            elif (
                type(source) in (int, float)
                and value == source
                or type(source) is str
                and str(value) == source
            ):
                self.error(node, "literal equals a source parameter value")
                return

    def bind(self, target: ast.AST) -> None:
        if (
            not isinstance(target, ast.Name)
            or target.id.startswith("_")
            or target.id in _RESERVED
            or target.id in self.params
        ):
            self.error(target, "assignment or loop requires a public local name")
        else:
            self.locals.add(target.id)

    def function(self, function: ast.AsyncFunctionDef) -> None:
        args = function.args
        if (
            function.name != "run"
            or function.decorator_list
            or function.type_params
            or function.returns
            or args.posonlyargs
            or args.kwonlyargs
            or args.vararg
            or args.kwarg
            or args.defaults
            or [arg.arg for arg in args.args] != ["ctx", *self.params]
        ):
            self.error(function, "expected async def run(ctx, <declared params>)")
        for arg in args.args:
            if arg.arg != "ctx" and (arg.arg.startswith("_") or arg.arg in _RESERVED):
                self.error(arg, "invalid parameter name")
            annotation = arg.annotation
            if annotation is not None and (
                arg.arg == "ctx" or not isinstance(annotation, ast.Name) or annotation.id not in _ANNOTATIONS
            ):
                self.error(arg, "annotation must be a plain value type")
        statements = function.body
        for stmt in statements:
            self.statement(stmt)
        if self.read_only:
            if self.commits:
                self.error(function, "read-only skills cannot call ctx.commit")
            return
        last = statements[-1]
        last_value = last.value if isinstance(last, (ast.Return, ast.Expr, ast.Assign)) else None
        if len(self.commits) != 1 or _await_method(last_value) != "commit":
            self.error(function, "write skills require exactly one unconditional final ctx.commit")
        if any(stmt is not last for stmt in self.returns):
            self.error(function, "write skills cannot return before the final commit")

    def statement(self, node: ast.stmt) -> None:
        if isinstance(node, ast.Expr):
            if isinstance(node.value, ast.Await):
                self.await_call(node.value)
            elif _ctx_method(node.value) == "step":
                self.call(node.value, sync=True)
            else:
                self.error(node, "only an awaited ctx operation or ctx.step can be used as a statement")
        elif isinstance(node, ast.Assign):
            if len(node.targets) != 1 or not isinstance(node.value, ast.Await):
                self.error(node, "assignment must be a single name = await ctx operation")
                return
            self.await_call(node.value)
            self.bind(node.targets[0])
        elif isinstance(node, ast.Return):
            self.returns.append(node)
            if isinstance(node.value, ast.Await):
                self.await_call(node.value)
            elif node.value is not None:
                self.expression(node.value)
        elif isinstance(node, ast.If):
            self.expression(node.test)
            for stmt in node.body + node.orelse:
                self.statement(stmt)
        elif isinstance(node, ast.For):
            if not isinstance(node.iter, ast.Name) or node.iter.id not in self.params or node.orelse:
                self.error(node, "for loops must iterate directly over a declared parameter")
            self.bind(node.target)
            for stmt in node.body:
                self.statement(stmt)
        else:
            self.error(node, f"unsupported statement {type(node).__name__}")

    def await_call(self, node: ast.Await) -> None:
        if _await_method(node) not in _ASYNC_OPS:
            self.error(node, "only a public asynchronous ctx operation may be awaited")
            return
        self.call(node.value, sync=False)

    def call(self, node: ast.Call, *, sync: bool) -> None:
        method = _ctx_method(node)
        if method is not None:
            if method not in (_SYNC_OPS if sync else _ASYNC_OPS):
                self.error(node, "unsupported ctx operation")
            if method == "commit":
                self.commits.append(node)
                verify = next((kw.value for kw in node.keywords if kw.arg == "verify"), None)
                if (
                    len(node.args) != 1
                    or not isinstance(node.args[0], ast.Name)
                    or node.args[0].id != "EFFECT"
                    or not isinstance(verify, ast.Name)
                    or verify.id != "VERIFY"
                ):
                    self.error(node, "use ctx.commit(EFFECT, ..., verify=VERIFY)")
        elif not (sync and isinstance(node.func, ast.Name) and node.func.id in ALLOWED_BUILTINS):
            self.error(node, "calls are limited to ctx operations and allowed builtins")
        for argument in node.args:
            self.expression(argument, allow_injected=method == "commit")
        for kw in node.keywords:
            if kw.arg is None or kw.arg.startswith("_"):
                self.error(kw, "expanded or private call arguments are forbidden")
            self.expression(kw.value, allow_injected=method == "commit")

    def expression(self, node: ast.AST, *, allow_injected: bool = False) -> None:
        if isinstance(node, ast.Constant):
            if type(node.value) not in (str, int, float, bool, type(None)):
                self.error(node, "unsupported literal")
            self.literal(node, node.value)
        elif isinstance(node, ast.Name):
            allowed = set(self.params) | self.locals
            if allow_injected:
                allowed |= {"EFFECT", "VERIFY"}
            if node.id.startswith("_") or node.id not in allowed:
                self.error(node, f"unavailable name {node.id}")
        elif isinstance(node, ast.Attribute):
            if (
                node.attr.startswith("_")
                or not isinstance(node.value, ast.Name)
                or node.value.id not in self.locals
            ):
                self.error(node, "attribute access is limited to public fields on local values")
        elif isinstance(node, ast.Call):
            if _ctx_method(node) == "step":
                self.error(node, "ctx.step is a statement")
            else:
                self.call(node, sync=True)
        elif isinstance(node, ast.Compare):
            if not all(isinstance(op, _COMPARISONS) for op in node.ops):
                self.error(node, "unsupported comparison")
            for part in [node.left, *node.comparators]:
                self.expression(part)
        elif isinstance(node, ast.BoolOp):
            for value in node.values:
                self.expression(value)
        elif isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                self.expression(node.operand)
            elif (
                isinstance(node.op, (ast.UAdd, ast.USub))
                and isinstance(node.operand, ast.Constant)
                and (type(node.operand.value) in (int, float))
            ):
                n = node.operand.value
                self.literal(node, -n if isinstance(node.op, ast.USub) else n)
            else:
                self.error(node, "unsupported unary expression")
        elif isinstance(node, ast.JoinedStr):
            for part in node.values:
                if isinstance(part, ast.FormattedValue):
                    self.expression(part.value)
                    if part.format_spec and not all(
                        isinstance(x, ast.Constant) for x in part.format_spec.values
                    ):
                        self.error(part, "dynamic f-string format specifications are forbidden")
                else:
                    self.expression(part)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
                    self.error(node, "dict literals require literal string keys")
                else:
                    self.expression(key)
                self.expression(value)
        elif isinstance(node, (ast.List, ast.Tuple)):
            for item in node.elts:
                self.expression(item)
        else:
            self.error(node, f"unsupported expression {type(node).__name__}")


def lint(
    code: str,
    *,
    params: list[str],
    source_param_values: dict | None = None,
    read_only: bool = False,
) -> list[str]:
    try:
        tree = ast.parse(code, mode="exec")
    except (SyntaxError, ValueError, RecursionError) as exc:
        return [f"Invalid Python: {exc}"]
    body = tree.body
    if body and _docstring(body[0]):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.AsyncFunctionDef):
        return ["Skill must contain exactly one async def run and an optional module docstring"]
    checker = _Checker(params, source_param_values, read_only)
    checker.function(body[0])
    if not checker.errors:
        try:
            compile(tree, "<skill lint>", "exec")
        except (SyntaxError, ValueError, RecursionError) as exc:
            return [f"Invalid Python: {exc}"]
    return checker.errors
