"""Deterministic language identification for CV text (ar / en / fr / mixed)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_AR = re.compile(r"[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]")
_LATIN = re.compile(r"[A-Za-zÀ-ÿ]")
_WORD = re.compile(r"[a-zà-ÿ']+")

_FR = set(
    """le la les des du de et en un une pour dans avec sur au aux est sont par
expérience compétences formation poste entreprise gestion responsable ingénieur
projet langues ans depuis chez été été""".split()
)
_EN = set(
    """the and of to in for with on at is are by from as an a experience skills
education responsible manager engineer project languages years company team led
developed managed""".split()
)


@dataclass(frozen=True)
class LanguageInfo:
    primary: str  # "ar" | "en" | "fr" | "unknown"
    languages: list[str]  # all languages with a meaningful share, primary first
    arabic_ratio: float


def detect_language(text: str) -> LanguageInfo:
    ar = len(_AR.findall(text))
    lat = len(_LATIN.findall(text))
    letters = ar + lat
    if letters < 20:
        return LanguageInfo("unknown", [], 0.0)
    ar_ratio = ar / letters
    words = _WORD.findall(text.lower())
    fr = sum(w in _FR for w in words) + 3 * len(re.findall(r"[éèêàçù]", text.lower()))
    en = sum(w in _EN for w in words)
    latin_lang = "fr" if fr > en * 1.2 and fr >= 3 else "en"

    langs: list[tuple[str, float]] = []
    if ar_ratio >= 0.1:
        langs.append(("ar", ar_ratio))
    if 1 - ar_ratio >= 0.1:
        langs.append((latin_lang, 1 - ar_ratio))
    langs.sort(key=lambda x: -x[1])
    return LanguageInfo(langs[0][0], [code for code, _ in langs], round(ar_ratio, 3))
