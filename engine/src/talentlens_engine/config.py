"""Runtime configuration received from the desktop shell at start-up."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


def default_data_dir() -> Path:
    """Per-user application data directory, following each OS convention."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "TalentLens"


class Handshake(BaseModel):
    """First JSON line written by the shell to the engine's stdin.

    Secrets travel over stdin only: never argv, environment or files (ADR-009).
    """

    token: str = Field(min_length=32)
    data_dir: Path = Field(default_factory=default_data_dir)
    port: int = 0  # 0 = choose a free port
    prompts_dir: Path | None = None
    keyring: Literal["system", "memory"] = "system"
    allowed_origins: list[str] = Field(
        default_factory=lambda: [
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
        ]
    )
