"""Heuristic quality score for extracted text, used to decide on OCR fallback."""

from __future__ import annotations

import re

_GOOD = re.compile(r"[A-Za-zÀ-ÿ\u0600-\u06ff0-9]")
_WORD = re.compile(r"[A-Za-zÀ-ÿ]{2,}|[\u0600-\u06ff]{2,}")
_REPLACEMENT = "\ufffd"
# A broken font-to-Unicode map (common in Arabic PDFs exported from word processors) turns
# letters such as lam or lam-alef into Latin-extended, private-use or control characters
# inside Arabic words: "اDŽبريد" instead of "البريد".
_ARABIC = re.compile(r"[\u0600-\u06ff]")
_FOREIGN = re.compile(r"[\u0100-\u024f\ue000-\uf8ff\x00-\x08\x0b-\x1f\u2400-\u24ff]")


def broken_arabic_ratio(text: str) -> float:
    """Share of Arabic words that contain characters no Arabic word can contain."""
    words = [w for w in text.split() if _ARABIC.search(w)]
    if not words:
        return 0.0
    return sum(1 for w in words if _FOREIGN.search(w)) / len(words)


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
    score = max(0.0, min(1.0, 0.6 * good + 0.4 * word_density - 3 * bad))
    if broken_arabic_ratio(text) > 0.03:
        score *= 0.3  # unreliable text layer: OCR the page instead
    return round(score, 3)
