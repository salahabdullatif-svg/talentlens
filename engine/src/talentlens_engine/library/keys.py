"""Normalized contact keys used to recognise the same person across CVs."""

from __future__ import annotations

import re

from ..text.arabic import normalize_digits

# Country codes common in TalentLens' markets (Lebanon, GCC, Levant, Egypt, France, UK, US).
_COUNTRY_CODES = sorted(
    ["961", "971", "966", "974", "965", "973", "968", "962", "963", "964", "20", "33", "44", "1"],
    key=len,
    reverse=True,
)


def email_key(email: str) -> str:
    return email.strip().lower()


def phone_key(phone: str) -> str | None:
    """National significant number: '+961 3 123 456', '00961-3-123456' and '03 123456'
    all become '3123456'. Returns None for numbers too short to identify anyone."""
    raw = normalize_digits(phone).strip()
    digits = re.sub(r"\D", "", raw)
    international = raw.startswith("+") or digits.startswith("00")
    digits = digits[2:] if digits.startswith("00") else digits
    if international:
        for cc in _COUNTRY_CODES:
            if digits.startswith(cc) and len(digits) - len(cc) >= 7:
                digits = digits[len(cc) :]
                break
    digits = digits.lstrip("0")
    return digits if len(digits) >= 7 else None
