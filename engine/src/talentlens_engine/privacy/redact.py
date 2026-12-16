"""De-identification before any cloud call (Section 4, ADR-004).

`Sanitizer.sanitize` replaces direct identifiers with stable tokens such as `[[EMAIL_1]]`
and returns a `SanitizedText`. LLM providers accept only `SanitizedText`, so un-sanitized
text cannot reach the network by accident. Known identity values (names extracted
locally in M1) can be supplied for exact-match replacement in addition to the patterns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")),
    ("URL", re.compile(r"\b(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)),
    # International / local phone numbers, Latin or Arabic-Indic digits, 8+ digits overall.
    (
        "PHONE",
        re.compile(
            r"(?<![\w])(?:\+|00)?[\d\u0660-\u0669](?:[\d\u0660-\u0669\s\-().]{6,}[\d\u0660-\u0669])"
        ),
    ),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}\s?[A-Z0-9]{1,4}\b")),
]

_DIGIT = re.compile(r"[\d\u0660-\u0669]")
_YEAR_RANGE = re.compile(r"^\(?(?:19|20)\d{2}\s*[-\u2013]\s*(?:19|20)\d{2}\)?$")


@dataclass(frozen=True)
class SanitizedText:
    text: str
    mapping: dict[str, str] = field(repr=False)  # token -> original, kept locally only

    def restore(self, value: str) -> str:
        for token, original in self.mapping.items():
            value = value.replace(token, original)
        return value


class Sanitizer:
    def sanitize(
        self, text: str, known_identifiers: dict[str, list[str]] | None = None
    ) -> SanitizedText:
        mapping: dict[str, str] = {}
        reverse: dict[tuple[str, str], str] = {}
        counters: dict[str, int] = {}

        def token_for(kind: str, value: str) -> str:
            key = (kind, value)
            if key not in reverse:
                counters[kind] = counters.get(kind, 0) + 1
                tok = f"[[{kind}_{counters[kind]}]]"
                reverse[key] = tok
                mapping[tok] = value
            return reverse[key]

        out = text
        for kind, values in (known_identifiers or {}).items():
            for v in sorted({v for v in values if v and len(v) >= 2}, key=len, reverse=True):
                # Whole-word match only: a first name must not be cut out of other words.
                rx = re.compile(rf"(?<![\w]){re.escape(v)}(?![\w])")
                out = rx.sub(lambda _m, v=v, kind=kind: token_for(kind.upper(), v), out)

        for kind, pattern in _PATTERNS:

            def repl(m: re.Match[str], kind: str = kind) -> str:
                value = m.group(0)
                if kind == "PHONE" and (
                    len(_DIGIT.findall(value)) < 8 or _YEAR_RANGE.match(value.strip())
                ):
                    return value  # years, date ranges, short numbers stay
                return token_for(kind, value)

            out = pattern.sub(repl, out)
        return SanitizedText(text=out, mapping=mapping)
