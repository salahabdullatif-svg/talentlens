"""Loader for the versioned prompt files in /prompts."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    tier: str
    purpose: str
    text: str


def find_prompts_dir(explicit: Path | None = None) -> Path:
    if explicit:
        return explicit
    bundle = getattr(sys, "_MEIPASS", None)  # PyInstaller one-file bundle
    if bundle and (Path(bundle) / "prompts").is_dir():
        return Path(bundle) / "prompts"
    for parent in Path(__file__).resolve().parents:
        if (parent / "prompts").is_dir() and (parent / "engine").is_dir():
            return parent / "prompts"
    raise FileNotFoundError("prompts directory not found")


class PromptLibrary:
    def __init__(self, root: Path):
        self.root = root
        self._cache: dict[tuple[str, int], Prompt] = {}

    def get(self, name: str, version: int) -> Prompt:
        if (name, version) not in self._cache:
            self._cache[(name, version)] = self._load(name, version)
        return self._cache[(name, version)]

    def _load(self, name: str, version: int) -> Prompt:
        path = self.root / name / f"v{version}.md"
        raw = path.read_text(encoding="utf-8")
        if not raw.startswith("---"):
            raise ValueError(f"{path}: missing front matter")
        _, header, body = raw.split("---", 2)
        meta: dict[str, str] = {}
        for line in header.strip().splitlines():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.split("#", 1)[0].strip()
        if meta.get("name") != name or int(meta.get("version", -1)) != version:
            raise ValueError(f"{path}: front matter does not match file location")
        return Prompt(
            name=name,
            version=version,
            tier=meta.get("tier", "fast"),
            purpose=meta.get("purpose", ""),
            text=body.strip(),
        )
