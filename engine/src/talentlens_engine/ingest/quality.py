"""Heuristic quality score for extracted text, used to decide on OCR fallback."""

from __future__ import annotations

import re

_GOOD = re.compile(r"[A-Za-zÀ-ÿ\u0600-\u06ff0-9]")
_WORD = re.compile(r"[A-Za-zÀ-ÿ]{2,}|[\u0600-\u06ff]{2,}")
_REPLACEMENT = "\ufffd"


def text_quality(text: str) -> float:
    """0..1: share of meaningful characters, penalised for replacement glyphs and
    for text that has too few real words (scanned pages often yield a few stray glyphs)."""
    stripped = re.sub(r"\s+", "", text)
    if len(stripped) < 40:
        return 0.0
    good = len(_GOOD.findall(stripped)) / len(stripped)
    bad = stripped.count(_REPLACEMENT) / len(stripped)
    words = len(_WORD.findall(text))
    word_density = min(1.0, words / max(1, len(stripped) / 6))
    return round(max(0.0, min(1.0, 0.6 * good + 0.4 * word_density - 3 * bad)), 3)
