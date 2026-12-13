"""The one door to OpenAI. Every model call MUST go through `structured()` (SPEC §3: structured outputs).

- Uses chat.completions with a JSON-schema response_format (strict=False so dict fields are allowed),
  validates against the pydantic model, and retries once with the validation error fed back.
- Counts calls/tokens/cost into a RunMetrics if given (and `nav=True` also bumps nav_llm_calls).
- TraceRoot auto-instruments chat.completions (Integration.OPENAI); `name` is attached as metadata.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Literal, TypeVar

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from .config import get_settings
from .models import RunMetrics

log = logging.getLogger("continuum.llm")
T = TypeVar("T", bound=BaseModel)
Role = Literal["smart", "fast"]

# Rough $/1M tokens (input, output) for cost display only. Unknown models -> 0.
_PRICES: dict[str, tuple[float, float]] = {
    "gpt-6.2-astra": (2.5, 15.0),
    "gpt-6.3-astra": (2.5, 15.0),
    "gpt-5.4-mini": (0.25, 2.0),
    "gpt-5.4-nano": (0.05, 0.4),
}

_client: AsyncOpenAI | None = None


def client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=get_settings().openai_api_key or None, max_retries=2, timeout=90)
    return _client


def model_for(role: Role) -> str:
    s = get_settings()
    return s.continuum_model_smart if role == "smart" else s.continuum_model_fast


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    return model.model_json_schema()


async def structured(
    role: Role,
    messages: list[dict[str, Any]],
    schema: type[T],
    *,
    name: str,
    metrics: RunMetrics | None = None,
    nav: bool = False,
    reasoning_effort: str | None = None,
) -> T:
    """Call the model and return a validated `schema` instance. Raises on 2 consecutive invalid outputs."""
    model = model_for(role)
    rf = {"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": _schema(schema), "strict": False}}
    msgs = list(messages)
    last_err: Exception | None = None
    for attempt in range(2):
        kwargs: dict[str, Any] = {"model": model, "messages": msgs, "response_format": rf}
        if reasoning_effort:
            kwargs["reasoning_effort"] = reasoning_effort
        resp = await client().chat.completions.create(**kwargs)
        _account(metrics, model, resp, nav)
        content = resp.choices[0].message.content or ""
        try:
            return schema.model_validate_json(content)
        except (ValidationError, json.JSONDecodeError) as e:
            last_err = e
            log.warning("llm %s returned invalid %s (attempt %d): %s", name, schema.__name__, attempt + 1, str(e)[:300])
            msgs = msgs + [
                {"role": "assistant", "content": content[:4000]},
                {"role": "user", "content": f"That output failed validation: {str(e)[:800]}. Return corrected JSON only."},
            ]
    raise ValueError(f"llm {name}: invalid structured output: {last_err}")


async def text(role: Role, messages: list[dict[str, Any]], *, name: str, metrics: RunMetrics | None = None) -> str:
    """Plain text call (only for the one-line report summary). Prefer structured()."""
    model = model_for(role)
    resp = await client().chat.completions.create(model=model, messages=messages)
    _account(metrics, model, resp, False)
    return (resp.choices[0].message.content or "").strip()


def _account(metrics: RunMetrics | None, model: str, resp: Any, nav: bool) -> None:
    if metrics is None:
        return
    metrics.llm_calls += 1
    if nav:
        metrics.nav_llm_calls += 1
    u = getattr(resp, "usage", None)
    if not u:
        return
    tin = getattr(u, "prompt_tokens", 0) or 0
    tout = getattr(u, "completion_tokens", 0) or 0
    det = getattr(u, "prompt_tokens_details", None)
    cached = (getattr(det, "cached_tokens", 0) or 0) if det else 0
    metrics.tokens_in += tin
    metrics.tokens_out += tout
    metrics.cached_tokens += cached
    pin, pout = _PRICES.get(model, (0.0, 0.0))
    metrics.cost_usd += (tin - cached) * pin / 1e6 + cached * pin * 0.1 / 1e6 + tout * pout / 1e6
