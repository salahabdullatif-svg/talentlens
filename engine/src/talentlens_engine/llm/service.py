"""Policy layer every AI call goes through."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, ValidationError
from ulid import ULID

from ..db.database import Database
from ..errors import LLMCallFailed, LocalOnlyMode, SpendCapExceeded, UnsanitizedPayload
from ..privacy.redact import SanitizedText
from ..prompts import Prompt
from ..settings_store import AppSettings, ModelPrice
from .provider import LLMProvider, ModelTier, ProviderCall, Usage, strict_json_schema, wrap_data

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class StructuredResult(Generic[T]):
    value: T
    run_id: str
    model: str
    prompt_name: str
    prompt_version: int
    usage: Usage
    cost_usd: float
    latency_ms: int
    at: str


def cost_of(usage: Usage, price: ModelPrice | None) -> float:
    if price is None:
        return 0.0
    return (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_read_tokens * price.cache_read
        + usage.cache_write_tokens * price.cache_write
    ) / 1_000_000


class LLMService:
    def __init__(
        self,
        db: Database,
        settings: Callable[[], AppSettings],
        provider: Callable[[], LLMProvider],
    ):
        self.db = db
        self._settings = settings
        self._provider = provider

    def month_to_date_cost(self) -> float:
        month = datetime.now(UTC).strftime("%Y-%m")
        row = self.db.query_one(
            "SELECT COALESCE(SUM(cost_usd), 0) AS c FROM ai_runs WHERE substr(at, 1, 7) = ?",
            (month,),
        )
        return float(row["c"]) if row else 0.0

    def run(
        self,
        *,
        operation: str,
        prompt: Prompt,
        data: SanitizedText,
        output_model: type[T],
        tier: ModelTier,
        max_tokens: int = 4096,
    ) -> StructuredResult[T]:
        settings = self._settings()
        if settings.local_only:
            raise LocalOnlyMode("Local-only mode is on: cloud AI calls are disabled.")
        if not isinstance(data, SanitizedText):
            raise UnsanitizedPayload("Refusing to send text that did not pass the sanitizer.")
        cap = settings.llm.monthly_cap_usd
        spent = self.month_to_date_cost()
        if spent >= cap:
            raise SpendCapExceeded(f"Monthly AI spending cap reached (${spent:.2f} of ${cap:.2f}).")

        llm = settings.llm
        model = llm.fast_model if tier == ModelTier.FAST else llm.deep_model
        effort = llm.fast_effort if tier == ModelTier.FAST else llm.deep_effort
        provider = self._provider()
        call = ProviderCall(
            model=model,
            effort=effort,
            system=prompt.text,
            data_block=wrap_data(data.text),
            json_schema=strict_json_schema(output_model),
            max_tokens=max_tokens,
        )

        total = Usage()
        started = time.monotonic()
        served_model = model
        error: str | None = None
        status = "failed"
        value: T | None = None
        try:
            for attempt in range(2):  # one retry with the validation error (Section 8)
                raw = provider.complete_json(call)
                served_model = raw.model or model
                total = _add(total, raw.usage)
                if raw.stop_reason == "refusal":
                    status = "refused"
                    raise LLMCallFailed("The model declined this request.", code="llm_refused")
                if raw.stop_reason == "max_tokens":
                    raise LLMCallFailed(
                        "The answer was cut off (max_tokens).", code="llm_truncated"
                    )
                try:
                    value = output_model.model_validate_json(raw.text)
                    status = "succeeded"
                    break
                except ValidationError as exc:
                    if attempt == 1:
                        raise LLMCallFailed(
                            "The model's answer did not match the schema twice.",
                            code="llm_invalid_output",
                        ) from exc
                    call = ProviderCall(**{**call.__dict__, "feedback": str(exc)[:2000]})
        except LLMCallFailed as exc:
            error = exc.code
            raise
        finally:
            latency = int((time.monotonic() - started) * 1000)
            cost = cost_of(total, llm.pricing.get(served_model) or llm.pricing.get(model))
            run_id = str(ULID())
            at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
            self.db.execute(
                "INSERT INTO ai_runs(id, at, operation, provider, model, prompt_name, prompt_version,"
                " input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd,"
                " latency_ms, status, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    at,
                    operation,
                    provider.name,
                    served_model,
                    prompt.name,
                    prompt.version,
                    total.input_tokens,
                    total.output_tokens,
                    total.cache_read_tokens,
                    total.cache_write_tokens,
                    cost,
                    latency,
                    status,
                    error,
                ),
            )
        assert value is not None
        return StructuredResult(
            value=value,
            run_id=run_id,
            model=served_model,
            prompt_name=prompt.name,
            prompt_version=prompt.version,
            usage=total,
            cost_usd=cost,
            latency_ms=latency,
            at=at,
        )


def _add(a: Usage, b: Usage) -> Usage:
    return Usage(
        a.input_tokens + b.input_tokens,
        a.output_tokens + b.output_tokens,
        a.cache_read_tokens + b.cache_read_tokens,
        a.cache_write_tokens + b.cache_write_tokens,
    )
