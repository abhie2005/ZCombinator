"""Vertical pack loader (SPEC §26). Everything vertical-specific lives in verticals/<name>/."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from .config import get_settings


class SiteConfig(BaseModel):
    key: str  # logical site key; used as Effect.site (e.g. "demo-city-permits")
    base_url: str  # may contain {app_base} (this app's reachable base URL) — resolve with resolved_base_url()
    login: Literal["notte_vault", "site_vault", "none"] = "site_vault"
    notes: str = ""

    def resolved_base_url(self) -> str:
        return self.base_url.replace("{app_base}", app_base_url().rstrip("/"))


class KnownSender(BaseModel):
    handle: str
    name: str = ""


class Vertical(BaseModel):
    name: str
    pitch: str = ""
    persona: str = ""
    sites: list[SiteConfig] = Field(default_factory=list)
    known_senders: list[KnownSender] = Field(default_factory=list)
    site_vault_defaults: dict[str, dict[str, str]] = Field(default_factory=dict)  # fictional practice creds only
    dir: Path

    def site(self, key: str | None = None) -> SiteConfig:
        if key:
            for s in self.sites:
                if s.key == key:
                    return s
        if not self.sites:
            raise ValueError(f"vertical {self.name} has no sites")
        return self.sites[0]

    def policy_path(self) -> Path:
        return self.dir / "policy.yaml"

    def eval_cases(self) -> list[dict[str, Any]]:
        p = self.dir / "eval_cases.yaml"
        return (yaml.safe_load(p.read_text()) or []) if p.exists() else []

    def copy(self) -> str:
        p = self.dir / "copy.md"
        return p.read_text() if p.exists() else ""


@lru_cache(maxsize=1)
def load_vertical() -> Vertical:
    d = get_settings().vertical_dir
    data = yaml.safe_load((d / "vertical.yaml").read_text()) or {}
    return Vertical(dir=d, **data)


def app_base_url() -> str:
    """Base URL at which the BROWSER can reach this app.
    local browser -> http://127.0.0.1:<port>; notte -> CONTINUUM_PUBLIC_BASE_URL, else the public base
    recorded by main.py from the last non-localhost Host/X-Forwarded-Host header (kv 'public_base_url')."""
    s = get_settings()
    if s.continuum_browser == "local":
        return s.local_base_url
    if s.continuum_public_base_url:
        return s.continuum_public_base_url.rstrip("/")
    from .ledger import get_ledger

    return (get_ledger().kv_get("public_base_url") or s.local_base_url).rstrip("/")


def load_site_vault() -> dict[str, dict[str, str]]:
    """{site_key: {field: value}}. Seeds the vertical's fictional defaults if missing. Values are SECRET:
    never log them; they are only resolved inside BrowserPort.execute()."""
    s = get_settings()
    path = s.site_vault_path
    vault: dict[str, dict[str, str]] = {}
    if path.exists():
        try:
            vault = json.loads(path.read_text() or "{}")
        except json.JSONDecodeError:
            vault = {}
    changed = False
    for site_key, creds in load_vertical().site_vault_defaults.items():
        if site_key not in vault:
            vault[site_key] = dict(creds)
            changed = True
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(vault, indent=2))
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return vault


def secrets_for_site(site_key: str) -> dict[str, str]:
    """Flattened {'<site>.<field>': value} for Session.secrets."""
    return {f"{site_key}.{k}": v for k, v in load_site_vault().get(site_key, {}).items()}
