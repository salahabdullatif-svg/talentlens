"""Provider-neutral LLM interface (Section 2: business logic never imports a vendor SDK).

A provider turns one structured request into raw JSON text plus usage numbers.
Everything that must hold for every provider lives in `llm.service.LLMService`:
local-only mode, spend cap, sanitization check, schema validation with one retry,
cost accounting and the AI-run ledger.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel


class ModelTier(StrEnum):
    FAST = "fast"
    DEEP = "deep"


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class RawCompletion:
    text: str
    model: str
    usage: Usage
    stop_reason: str | None


@dataclass(frozen=True)
class ProviderCall:
    model: str
    effort: str
    system: str
    data_block: str
    json_schema: dict[str, Any]
    max_tokens: int
    feedback: str | None = None  # validation error from a previous attempt


class LLMProvider(ABC):
    name: str

    @abstractmethod
    def complete_json(self, call: ProviderCall) -> RawCompletion:
        """Run one request whose answer must be JSON matching `call.json_schema`."""


_DATA_CLOSE = re.compile(r"</\s*data\s*>", re.IGNORECASE)


def wrap_data(text: str) -> str:
    """Enclose untrusted content in a data block it cannot close early."""
    return f"<data>\n{_DATA_CLOSE.sub('[/data]', text)}\n</data>"


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for structured outputs: closed objects, every property required."""
    schema = model.model_json_schema()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schema)
    return schema
