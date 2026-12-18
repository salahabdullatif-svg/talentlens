"""Typed application settings persisted in the encrypted database."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .db.database import Database

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class ModelPrice(BaseModel):
    """USD per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float


# Published first-party prices at the time of writing; editable in Settings (ADR-012).
DEFAULT_PRICING: dict[str, ModelPrice] = {
    "claude-opus-5-5": ModelPrice(input=4.0, output=20.0, cache_read=0.20, cache_write=5.0),
    "claude-sonnet-5-5": ModelPrice(input=2.0, output=10.0, cache_read=0.10, cache_write=2.5),
    "claude-haiku-5-5": ModelPrice(input=0.10, output=0.50, cache_read=0.01, cache_write=0.125),
}


class LLMSettings(BaseModel):
    provider: Literal["anthropic"] = "anthropic"
    fast_model: str = "claude-haiku-5-5"  # bulk extraction
    deep_model: str = "claude-opus-5-5"  # evaluation, comparison, memos
    fast_effort: Effort = "low"
    deep_effort: Effort = "high"
    refusal_fallback: bool = True
    monthly_cap_usd: float = Field(default=50.0, ge=0)
    pricing: dict[str, ModelPrice] = Field(default_factory=lambda: dict(DEFAULT_PRICING))

    @field_validator("fast_model", "deep_model")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("model id must not be empty")
        return v


class MailSettings(BaseModel):
    """Outgoing mail (M5). The SMTP password is kept in the OS secret store, never here."""

    company_name: str = Field(default="", max_length=200)
    sender_name: str = Field(default="", max_length=200)
    from_address: str = Field(default="", max_length=254)
    smtp_host: str = Field(default="", max_length=253)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_username: str = Field(default="", max_length=254)


class AppSettings(BaseModel):
    language: Literal["ar", "en"] = "ar"
    theme: Literal["system", "light", "dark"] = "system"
    local_only: bool = False  # ADR-004: cloud allowed after de-identification
    blind_mode: bool = False
    retention_months: int = Field(default=24, ge=1, le=120)
    # What the retention policy does to records past the period: anonymize (keep statistics)
    # or delete. Runs at unlock and daily when `retention_auto` is on.
    retention_action: Literal["anonymize", "delete"] = "anonymize"
    retention_auto: bool = True
    # Lock the vault after this many minutes without keyboard or mouse activity (0 = never).
    auto_lock_minutes: int = Field(default=15, ge=0, le=480)
    # Encrypted backups (M7): daily while unlocked, newest `backup_keep` kept. An empty folder
    # means `<data folder>/backups`; another disk or a synced folder is safer.
    backup_auto: bool = True
    backup_dir: str = Field(default="", max_length=1000)
    backup_keep: int = Field(default=7, ge=1, le=90)
    # Blind mode also hides schools and universities (prestige can stand in for background).
    blind_hide_institutions: bool = True
    # Encrypted sync between machines through a shared folder (M8, ADR-056). This machine's
    # own choice; changed only through /sync.
    sync_enabled: bool = False
    sync_folder: str = Field(default="", max_length=1000)
    sync_interval_s: int = Field(default=60, ge=15, le=3600)
    tesseract_path: str | None = None  # auto-detected when empty
    queue_workers: int = Field(default=2, ge=1, le=8)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    mail: MailSettings = Field(default_factory=MailSettings)


_KEY = "app"


SYNC_FIELDS = ("sync_enabled", "sync_folder")


class SettingsStore:
    def __init__(self, db: Database):
        self.db = db

    def load(self) -> AppSettings:
        row = self.db.query_one("SELECT value_json FROM settings WHERE key = ?", (_KEY,))
        if not row:
            return AppSettings()
        return AppSettings.model_validate(json.loads(row["value_json"]))

    def save(self, settings: AppSettings) -> AppSettings:
        self.db.execute(
            "INSERT INTO settings(key, value_json) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, "
            "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
            (_KEY, settings.model_dump_json()),
        )
        return settings
