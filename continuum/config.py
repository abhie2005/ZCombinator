"""Environment -> typed settings. The ONLY place secrets are read from (.env / process env).

Never log or print a Settings object; use `settings.secret_strings()` to feed redaction.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(REPO_ROOT / ".env"), env_file_encoding="utf-8", extra="ignore")

    # --- OpenAI ---
    openai_api_key: str = ""
    continuum_model_smart: str = "gpt-6.2-astra"
    continuum_model_fast: str = "gpt-5.4-mini"

    # --- Notte ---
    notte_api_key: str = ""
    notte_vault_id: str = ""
    continuum_browser: Literal["notte", "local"] = "local"
    notte_max_concurrent_sessions: int = 3

    # --- TraceRoot ---
    traceroot_api_key: str = ""
    traceroot_host_url: str = "https://app.traceroot.ai"
    traceroot_project_id: str = ""

    # --- Photon ---
    photon_api_key: str = ""
    photon_project_id: str = ""
    continuum_owner_handles: str = ""

    # --- Primitive (optional) ---
    primitive_api_key: str = ""
    primitive_webhook_secret: str = ""
    primitive_agent_address: str = ""

    # --- App ---
    continuum_data_dir: Path = Path("./.data")
    continuum_ui_password: str = ""
    continuum_session_secret: str = ""
    continuum_public_base_url: str = ""
    continuum_vertical: str = "practice"
    continuum_target_base_url: str = ""
    continuum_site_vault_path: str = ""
    continuum_port: int = 8000

    # --- Public contact channels ---
    continuum_imessage_handle: str = ""
    continuum_sms_handle: str = ""
    continuum_whatsapp_handle: str = ""
    continuum_telegram_handle: str = ""
    continuum_email_address: str = ""

    # --- Optional benchmark world ---
    bayline_base_url: str = ""

    # --- Travel agent (continuum/travel) ---
    continuum_tz: str = "America/Los_Angeles"
    continuum_owner_name: str = ""  # how agents sign texts to contacts
    continuum_calendar_ics: str = ""  # path or https URL of the owner's calendar (iCal)
    continuum_friend_name: str = ""  # one known contact; more can be learned into memory
    continuum_friend_handle: str = ""
    continuum_travel_browse: bool = True  # allow the read-only Notte browser tool
    continuum_travel_worker_model: Literal["smart", "fast"] = "fast"

    @model_validator(mode="before")
    @classmethod
    def _empty_is_default(cls, data: Any) -> Any:
        # `KEY=` in .env means "unset": let the field default apply.
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if not (isinstance(v, str) and v.strip() == "")}
        return data

    # ---------- derived ----------
    @property
    def data_dir(self) -> Path:
        p = self.continuum_data_dir
        if not p.is_absolute():
            p = (REPO_ROOT / p).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_path(self) -> Path:
        return self.data_dir / "continuum.db"

    @property
    def skills_dir(self) -> Path:
        p = self.data_dir / "skills"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def site_vault_path(self) -> Path:
        if self.continuum_site_vault_path:
            p = Path(self.continuum_site_vault_path)
            return p if p.is_absolute() else (REPO_ROOT / p).resolve()
        return self.data_dir / "site_vault.json"

    @property
    def vertical_dir(self) -> Path:
        return REPO_ROOT / "verticals" / self.continuum_vertical

    @property
    def owner_handles(self) -> set[str]:
        return {h.strip() for h in self.continuum_owner_handles.split(",") if h.strip()}

    @property
    def tracing_enabled(self) -> bool:
        return bool(self.traceroot_api_key)

    @property
    def photon_enabled(self) -> bool:
        return bool(self.photon_api_key and self.photon_project_id)

    @property
    def local_base_url(self) -> str:
        return f"http://127.0.0.1:{self.continuum_port}"

    def secret_strings(self) -> list[str]:
        """Every secret value we know of, for redaction in traces/logs. Never print this."""
        vals = [
            self.openai_api_key, self.notte_api_key, self.traceroot_api_key, self.photon_api_key,
            self.primitive_api_key, self.primitive_webhook_secret, self.continuum_ui_password,
            self.continuum_session_secret,
        ]
        return [v for v in vals if v and len(v) >= 6]

    def warnings(self) -> list[str]:
        w: list[str] = []
        if not self.openai_api_key:
            w.append("OPENAI_API_KEY missing: the agent cannot think.")
        if not self.tracing_enabled:
            w.append("TraceRoot disabled (no TRACEROOT_API_KEY): runs are not traced.")
        if not self.photon_enabled:
            w.append("Photon disabled (PHOTON_PROJECT_ID missing): web channel only.")
        if self.continuum_browser == "notte" and not self.notte_api_key:
            w.append("CONTINUUM_BROWSER=notte but NOTTE_API_KEY missing.")
        if not self.continuum_ui_password:
            w.append("CONTINUUM_UI_PASSWORD missing: web login impossible.")
        return w


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
