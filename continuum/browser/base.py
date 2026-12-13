"""BrowserPort: the only browser abstraction (SPEC §9). Backends: notte.py (cloud), local_playwright.py (dev).

Both backends MUST render `Obs.actions_text` in the Notte observe line format so the navigator
sees one uniform observation language:

    L1[:]<a href="/practice/permits/P-1001/renew">Renew P-1001</a>
    B1[:]<button type="submit">Continue</button>
    I1[:]<input type="checkbox" id="priority_mailing" checked="true" aria_label="Priority mailing (+$4.99)"></input>
    I2[:]<select id="duration" name="months" aria_label="Duration">3 months</select>
    _[:]Total: $79.99
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from html import unescape
from typing import Any, Literal, Protocol, runtime_checkable

from ..models import Locator

Op = Literal["goto", "click", "fill", "choose", "check", "press"]


@dataclass
class Session:
    id: str  # backend session id (notte session id, or a local uuid)
    task_id: str | None
    backend: Literal["notte", "local"]
    base_url: str  # site base URL used to resolve site-relative paths ("/permits" -> base_url + "/permits")
    viewer_url: str | None = None  # signed Notte live-viewer URL; owner-only; never debug/cdp urls
    raw: Any = None  # backend handle (notte RemoteSession / playwright page)
    secrets: dict[str, str] = field(default_factory=dict, repr=False)  # name -> value; NEVER logged
    closed: bool = False


@dataclass
class ObsElement:
    obs_id: str  # "L1", "B3", "I2", "I3:2"
    tag: str  # a | button | input | select | textarea | option | ""
    attrs: dict[str, str]
    text: str
    raw: str  # original line

    def to_locator(self) -> Locator:
        return element_to_locator(self)


@dataclass
class Obs:
    url: str
    title: str
    actions_text: str  # observe lines (format above)
    elements: list[ObsElement]
    fingerprint: str  # stable hash of url + interactive structure
    page_text: str  # visible text, <= 4000 chars


@dataclass
class ExecResult:
    ok: bool
    selector_used: str | None = None
    error: str | None = None
    url_after: str | None = None


@runtime_checkable
class BrowserPort(Protocol):
    async def start(self, task_id: str | None, base_url: str) -> Session: ...

    async def stop(self, s: Session) -> None: ...

    async def observe(self, s: Session) -> Obs: ...

    async def execute(self, s: Session, op: Op, locator: Locator | None = None, value: Any = None,
                      url: str | None = None) -> ExecResult:
        """goto uses `url`. click/fill/choose/check use `locator` (tries selectors in fallback order,
        then obs_id). `value` may contain Secret placeholders ([[secret:name]]) which the backend
        substitutes from `s.secrets` immediately before the browser call. check: value bool."""
        ...

    async def scrape_text(self, s: Session) -> str:
        """Fresh full-page visible text (markdown-ish). Never cached."""
        ...

    async def current_url(self, s: Session) -> str: ...

    async def replay_url(self, s: Session) -> str | None: ...

    async def element_state(self, s: Session, locator: Locator) -> dict[str, Any]:
        """{'exists': bool, 'enabled': bool, 'selector_used': str|None}. Used by dry-run commit."""
        ...


# ---------------------------------------------------------------- shared helpers

_LINE = re.compile(r"^(?P<id>[A-Za-z]+\d+(?::\d+)?|_)\[:\](?P<body>.*)$")
_TAG = re.compile(r"^<(?P<tag>[a-zA-Z]+)(?P<attrs>[^>]*)>(?P<text>.*?)(?:</(?P=tag)>)?$", re.DOTALL)
_ATTR = re.compile(r'([\w:-]+)\s*=\s*"([^"]*)"')

_ROLE_BY_TAG = {"a": "link", "button": "button", "select": "combobox", "textarea": "textbox", "option": "option"}


def parse_observe_lines(text: str) -> list[ObsElement]:
    """Parse `<ID>[:]<tag attrs>text</tag>` lines (SPEC §9). Non-matching lines are skipped."""
    out: list[ObsElement] = []
    for raw in (text or "").splitlines():
        raw = raw.rstrip()
        m = _LINE.match(raw.strip())
        if not m:
            continue
        oid, body = m.group("id"), m.group("body").strip()
        tm = _TAG.match(body)
        if tm:
            attrs = {key: unescape(value) for key, value in _ATTR.findall(tm.group("attrs") or "")}
            out.append(ObsElement(oid, tm.group("tag").lower(), attrs, unescape(tm.group("text") or "").strip(), raw))
        else:
            out.append(ObsElement(oid, "", {}, body, raw))
    return out


def element_to_locator(el: ObsElement) -> Locator:
    tag, a = el.tag, el.attrs
    role = a.get("role")
    if not role:
        if tag == "input":
            t = a.get("type", "text").lower()
            role = {"checkbox": "checkbox", "radio": "radio", "submit": "button", "button": "button"}.get(t, "textbox")
        else:
            role = _ROLE_BY_TAG.get(tag)
    name = a.get("aria_label") or a.get("aria-label") or el.text or a.get("placeholder") or a.get("name") or None
    css = None
    if tag == "a" and a.get("href"):
        css = f'a[href="{a["href"]}"]'
    elif a.get("id"):
        css = f"#{a['id']}"
    elif tag in ("input", "select", "textarea") and a.get("name"):
        css = f'{tag}[name="{a["name"]}"]'
    return Locator(role=role, name=name, text=None if tag in ("input", "select", "textarea") else (el.text or None),
                   css=css, obs_id=el.obs_id)


def _q(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def locator_selectors(loc: Locator) -> list[str]:
    """Fallback order (SPEC §9): role+name -> text -> css. obs_id is handled by the backend."""
    sels: list[str] = []
    if loc.role and loc.name:
        sels.append(f'internal:role={loc.role}[name="{_q(loc.name)}"i]')
    if loc.text:
        sels.append(f'internal:text="{_q(loc.text)}"i')
    if loc.css:
        sels.append(loc.css)
    return sels


def fingerprint(url: str, elements: list[ObsElement]) -> str:
    """URL path + interactive element structure (ids/tags/labels), ignoring volatile text."""
    path = re.sub(r"[?#].*$", "", url or "")
    sig = "|".join(f"{e.tag}:{e.attrs.get('aria_label') or e.text[:40]}" for e in elements if e.tag)
    return hashlib.sha1(f"{path}||{sig}".encode()).hexdigest()[:16]


SECRET_RE = re.compile(r"\[\[secret:([\w.\-]+)\]\]")


def resolve_secrets(value: Any, secrets: dict[str, str]) -> Any:
    """Substitute [[secret:name]] placeholders. Raises KeyError for unknown names."""
    if isinstance(value, str):
        return SECRET_RE.sub(lambda m: secrets[m.group(1)], value)
    if isinstance(value, dict):
        return {k: resolve_secrets(v, secrets) for k, v in value.items()}
    return value


def resolve_url(base_url: str, url: str) -> str:
    """Absolute URLs pass through; site-relative ('/permits') are joined onto the session base_url."""
    if re.match(r"^https?://", url):
        return url
    return base_url.rstrip("/") + "/" + url.lstrip("/")


def get_browser(kind: str | None = None) -> BrowserPort:
    from ..config import get_settings

    kind = kind or get_settings().continuum_browser
    if kind == "notte":
        from .notte import NotteBrowser

        return NotteBrowser()
    from .local_playwright import LocalPlaywrightBrowser

    return LocalPlaywrightBrowser()
