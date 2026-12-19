"""Anthropic Claude implementation of `LLMProvider`."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import anthropic

from ..errors import LLMCallFailed
from .provider import LLMProvider, ProviderCall, RawCompletion, Usage

# Models that accept the server-side refusal fallback parameter.
_FALLBACK_MODELS = {
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
    "claude-fable-5-2",
    "claude-fable-5-1",
}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Schemas the API would not compile into a strict output grammar (too many optional or
# union fields for that model). They are sent as instructions instead; the service still
# validates every answer against the schema and asks once more if it does not match.
_UNCOMPILABLE: set[tuple[str, str]] = set()


def _schema_rejected(exc: anthropic.BadRequestError) -> bool:
    text = str(getattr(exc, "message", "") or exc).lower()
    return "grammar" in text or ("schema" in text and "output" in text)


def _schema_key(model: str, schema: dict[str, Any]) -> tuple[str, str]:
    digest = hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()
    return model, digest


def _schema_instructions(schema: dict[str, Any]) -> str:
    return (
        "\n\nAnswer with one JSON object and nothing else: no prose, no code fences. "
        "It must match this JSON schema exactly (every property present; use null where "
        "the schema allows it and the data does not say):\n"
        + json.dumps(schema, separators=(",", ":"))
    )


def _json_object(text: str) -> str:
    """The JSON object in a free-form answer (tolerates code fences or a stray line)."""
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str, *, refusal_fallback: bool = True, client: Any | None = None):
        self._client = client or anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=120.0)
        self._refusal_fallback = refusal_fallback

    def complete_json(self, call: ProviderCall) -> RawCompletion:
        user_text = call.data_block
        if call.feedback:
            user_text += (
                "\n\nYour previous answer failed validation with this error; "
                f"answer again and fix it:\n{call.feedback}"
            )
        key = _schema_key(call.model, call.json_schema)
        strict = key not in _UNCOMPILABLE
        try:
            try:
                response = self._send(call, user_text, strict=strict)
            except anthropic.BadRequestError as exc:
                if not (strict and _schema_rejected(exc)):
                    raise
                _UNCOMPILABLE.add(key)
                strict = False
                response = self._send(call, user_text, strict=False)
        except anthropic.AuthenticationError as exc:
            raise LLMCallFailed("The API key was rejected.", code="llm_auth_failed") from exc
        except anthropic.PermissionDeniedError as exc:
            raise LLMCallFailed(
                "The API key lacks permission for this model.", code="llm_forbidden"
            ) from exc
        except anthropic.NotFoundError as exc:
            raise LLMCallFailed(
                f"Unknown model '{call.model}'.", code="llm_model_not_found"
            ) from exc
        except anthropic.RateLimitError as exc:
            raise LLMCallFailed(
                "Rate limited by the provider; try again later.", code="llm_rate_limited"
            ) from exc
        except anthropic.BadRequestError as exc:
            raise LLMCallFailed(f"Request rejected: {exc.message}", code="llm_bad_request") from exc
        except anthropic.APIStatusError as exc:
            raise LLMCallFailed(
                f"Provider error {exc.status_code}.", code="llm_provider_error"
            ) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMCallFailed(
                "Cannot reach the AI provider (network).", code="llm_unreachable"
            ) from exc

        text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
        if not strict:
            text = _json_object(text)
        u = response.usage
        return RawCompletion(
            text=text,
            model=response.model,
            stop_reason=response.stop_reason,
            usage=Usage(
                input_tokens=u.input_tokens or 0,
                output_tokens=u.output_tokens or 0,
                cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
            ),
        )

    def _send(self, call: ProviderCall, user_text: str, *, strict: bool) -> Any:
        system = call.system if strict else call.system + _schema_instructions(call.json_schema)
        output_config: dict[str, Any] = {"effort": call.effort}
        if strict:
            output_config["format"] = {"type": "json_schema", "schema": call.json_schema}
        kwargs: dict[str, Any] = {
            "model": call.model,
            "max_tokens": call.max_tokens,
            # Stable system prompt first and cached (prompt caching, Section 2).
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user_text}],
            "output_config": output_config,
        }
        if self._refusal_fallback and call.model in _FALLBACK_MODELS:
            return self._client.beta.messages.create(
                betas=[_FALLBACK_BETA], fallbacks="default", **kwargs
            )
        return self._client.messages.create(**kwargs)
