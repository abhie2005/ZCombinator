"""Storage and restricted execution for learned Continuum skills."""

from __future__ import annotations
import __future__

import ast
import builtins
import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import BaseModel

from .config import get_settings
from .errors import LintError, Unrecoverable
from .ledger import get_ledger
from .models import CommitResult, Effect, NavResult, SkillSpec, VerifySpec
from .skill_lint import ALLOWED_BUILTINS, lint

if TYPE_CHECKING:
    from .ctx import Ctx

_SKILL_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*\Z")
_PLACEHOLDER = re.compile(r"\{([a-zA-Z][a-zA-Z0-9_]*)\}")


def skill_dir(name: str) -> Path:
    if not _SKILL_NAME.fullmatch(name):
        raise ValueError("Invalid skill name")
    root = get_settings().skills_dir
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Skill directory is outside skill storage")
    return path


def _version_file(name: str, version: int, extension: str) -> Path:
    if type(version) is not int or version < 1:
        raise ValueError("Invalid skill version")
    return skill_dir(name) / f"v{version}.{extension}"


def load_spec(name: str, version: int) -> SkillSpec:
    path = _version_file(name, version, "yaml")
    if not path.is_file():
        path = path.with_name("skill.yaml")
    spec = SkillSpec.model_validate(yaml.safe_load(path.read_text()))
    if spec.name != name or spec.version != version:
        raise ValueError("Stored skill name or version does not match")
    return spec


def _save(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        staging = Path(file.name)
        try:
            file.write(text)
            file.close()
            os.replace(staging, path)
        finally:
            staging.unlink(missing_ok=True)


def save_version(spec: SkillSpec, code: str) -> tuple[str, str]:
    path = _version_file(spec.name, spec.version, "py")
    path.parent.mkdir(parents=True, exist_ok=True)
    yaml_text = yaml.safe_dump(spec.model_dump(mode="json"), sort_keys=False)
    _save(path, code)
    _save(path.with_suffix(".yaml"), yaml_text)
    _save(path.with_name("skill.yaml"), yaml_text)
    return str(path), hashlib.sha256(code.encode()).hexdigest()


def _coerce(value: Any, field: dict) -> Any:
    kind = field.get("type")
    if isinstance(kind, list):
        for choice in kind:
            try:
                return _coerce(value, {**field, "type": choice})
            except (ValueError, TypeError, OverflowError):
                continue
        raise ValueError("value does not match an allowed type")
    if kind == "string":
        if not isinstance(value, (str, int, float, bool)):
            raise ValueError("expected a string")
        result = str(value)
    elif kind == "integer":
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError("expected an integer")
        result = int(value)
        if isinstance(value, float) and value != result:
            raise ValueError("expected an integer")
    elif kind == "number":
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError("expected a number")
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("expected a finite number")
    elif kind == "boolean":
        if type(value) is bool:
            result = value
        elif isinstance(value, str) and value.strip().casefold() in {"true", "false"}:
            result = value.strip().casefold() == "true"
        else:
            raise ValueError("expected a boolean")
    elif kind == "array":
        decoded = json.loads(value) if isinstance(value, str) else value
        if not isinstance(decoded, list):
            raise ValueError("expected an array")
        result = [_coerce(item, field.get("items", {})) for item in decoded]
    elif kind == "object":
        decoded = json.loads(value) if isinstance(value, str) else value
        if not isinstance(decoded, dict):
            raise ValueError("expected an object")
        result = _coerce_object(field, decoded) if "properties" in field else decoded
    elif kind == "null":
        if value is not None:
            raise ValueError("expected null")
        result = None
    elif kind is None:
        result = value
    else:
        raise ValueError(f"unsupported schema type {kind!r}")
    if "enum" in field and result not in field["enum"]:
        raise ValueError("value is outside the enumeration")
    return result


def _nullable(prop: dict) -> bool:
    kind = prop.get("type")
    return kind == "null" or (isinstance(kind, list) and "null" in kind)


def _coerce_object(schema: dict, params: dict) -> dict:
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    missing = [
        key
        for key in required
        if key not in params or (params[key] is None and not _nullable(properties.get(key, {})))
    ]
    if missing:
        raise ValueError(f"Missing required parameters: {', '.join(missing)}")
    result = {}
    for key, prop in properties.items():
        try:
            if key in params:
                result[key] = _coerce(params[key], prop)
            elif "default" in prop:
                result[key] = _coerce(prop["default"], prop)
            else:
                result[key] = None
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"Invalid parameter {key}") from exc
    return result


def coerce_params(spec: SkillSpec, params: dict) -> dict:
    return _coerce_object(spec.params, params)


def _format(value: Any, params: dict, *, regex: bool = False) -> Any:
    if isinstance(value, str):

        def substitute(match: re.Match) -> str:
            key = match.group(1)
            if key not in params or params[key] is None:
                raise ValueError(f"Missing template parameter {key}")
            text = str(params[key])
            return re.escape(text) if regex else text

        return _PLACEHOLDER.sub(substitute, value)
    if isinstance(value, dict):
        return {
            key: _format(item, params, regex=(key == "confirmation_regex")) for key, item in value.items()
        }
    if isinstance(value, list):
        return [_format(item, params, regex=regex) for item in value]
    return value


def format_effect(spec: SkillSpec, params: dict) -> Effect | None:
    if not spec.effect_template:
        return None
    return Effect.model_validate(_format(spec.effect_template, params))


def format_verify(spec: SkillSpec, params: dict) -> VerifySpec:
    return VerifySpec.model_validate(_format(spec.verify, params))


def toc() -> list[dict]:
    return [
        {
            "name": row.name,
            "version": row.version,
            "level": row.level,
            "trigger": row.trigger,
            "params": row.params_schema,
            "site": row.site,
        }
        for row in get_ledger().active_skills()
    ]


def _checkpoint_value(node: ast.AST, params: dict) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name) and node.id in params:
        return params[node.id]
    if isinstance(node, ast.JoinedStr):
        return "".join(_checkpoint_value(part, params) for part in node.values)
    if isinstance(node, ast.FormattedValue):
        value = _checkpoint_value(node.value, params)
        convert = {ord("s"): str, ord("r"): repr, ord("a"): ascii}.get(node.conversion)
        if convert:
            value = convert(value)
        format_spec = _checkpoint_value(node.format_spec, params) if node.format_spec else ""
        return format(value, format_spec)
    raise ValueError("Checkpoint is calculated at runtime")


def _step_checkpoints(tree: ast.AST, params: dict) -> dict[str, str]:
    calls = sorted(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "ctx"
        ),
        key=lambda node: (node.lineno, node.col_offset),
    )
    result = {}
    pending: list[str] = []
    current = None
    for call in calls:
        op = call.func.attr
        try:
            if op == "step":
                argument = (
                    call.args[0]
                    if call.args
                    else next(kw.value for kw in call.keywords if kw.arg == "intent")
                )
                current = _checkpoint_value(argument, params)
            elif op in {"goto", "click", "fill", "choose", "check", "read", "commit"}:
                if isinstance(current, str):
                    pending.append(current)
                current = None
            elif op == "expect" and pending:
                fields = {kw.arg: kw.value for kw in call.keywords}
                key = "text" if "text" in fields else "url_contains"
                value = _checkpoint_value(fields[key], params)
                if isinstance(value, str) and value:
                    checkpoint = f"url:{value}" if key == "url_contains" else value
                    for intent in pending:
                        result.setdefault(intent, checkpoint)
                    pending.clear()
        except (KeyError, StopIteration, TypeError, ValueError):
            # Calls that depend on runtime page values cannot be turned into a static repair stop.
            if op == "step":
                current = None
    return result


async def execute(name: str, version: int, ctx: Ctx, params: dict) -> NavResult:
    spec = load_spec(name, version)
    code_path = _version_file(name, version, "py")
    code = code_path.read_text()
    values = coerce_params(spec, params)
    effect = format_effect(spec, values)
    verification = format_verify(spec, values)
    read_only = spec.read_only or effect is None
    errors = lint(code, params=spec.param_names(), source_param_values=values, read_only=read_only)
    if errors:
        raise LintError(errors)
    ctx.step_checkpoints = _step_checkpoints(ast.parse(code), values)
    if spec.site != ctx.site.key or (effect is not None and effect.site != ctx.site.key):
        raise Unrecoverable("The skill site differs from the active session")
    namespace = {
        "__builtins__": {key: getattr(builtins, key) for key in ALLOWED_BUILTINS},
        "EFFECT": effect,
        "VERIFY": verification,
    }
    # Annotations use the same restricted builtins. Other permitted type names are deferred.
    compiled = compile(
        code, str(code_path), "exec", flags=__future__.annotations.compiler_flag, dont_inherit=True
    )
    exec(compiled, namespace)  # noqa: S102 - AST allowlist and namespace checked above.
    output = await namespace["run"](ctx, **values)
    if not read_only:
        commit = output if isinstance(output, CommitResult) else ctx.last_commit
        if commit is None:
            raise Unrecoverable("The skill returned without reaching commit")
        return NavResult(effect=commit.effect, verify_spec=commit.verify, commit=commit)

    if isinstance(output, BaseModel):
        output = output.model_dump()
    if isinstance(output, dict):
        answer, quote = output.get("answer"), output.get("quote")
    elif isinstance(output, str):
        answer = quote = output
    else:
        answer = quote = None
    if not isinstance(quote, str) or not quote.strip() or not isinstance(answer, str) or not answer.strip():
        raise Unrecoverable("Read-only skill returned no answer with a page quote")
    return NavResult(read_only=True, answer=answer, quote=quote, verify_spec=verification)
