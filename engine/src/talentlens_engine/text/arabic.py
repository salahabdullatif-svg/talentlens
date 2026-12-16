"""Arabic-aware normalization for search, matching and deduplication.

Never applied to stored original text: only to derived keys (search index, match keys).
"""

from __future__ import annotations

import re
import unicodedata

TASHKEEL = re.compile("[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")
TATWEEL = "\u0640"
_ALEF = str.maketrans(
    {"\u0623": "\u0627", "\u0625": "\u0627", "\u0622": "\u0627", "\u0671": "\u0627"}
)
_YA = str.maketrans({"\u0649": "\u064a"})  # alef maqsura -> ya
_TA_MARBUTA = str.maketrans({"\u0629": "\u0647"})  # ta marbuta -> ha
_HAMZA_CARRIERS = str.maketrans({"\u0624": "\u0648", "\u0626": "\u064a"})
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
# Persian/Urdu letter variants seen in Gulf CVs.
_PERSIAN = str.maketrans({"\u06a9": "\u0643", "\u06cc": "\u064a", "\u06c1": "\u0647"})
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\u00ad]")
_SPACE = re.compile(r"\s+")


def normalize_digits(text: str) -> str:
    return text.translate(_DIGITS)


def strip_invisible(text: str) -> str:
    return _INVISIBLE.sub("", text)


def normalize_arabic(text: str) -> str:
    """Unify letter variants and remove diacritics/tatweel (Section 2 normalizer)."""
    text = TASHKEEL.sub("", text).replace(TATWEEL, "")
    return (
        text.translate(_ALEF)
        .translate(_YA)
        .translate(_TA_MARBUTA)
        .translate(_HAMZA_CARRIERS)
        .translate(_PERSIAN)
    )


def match_key(text: str) -> str:
    """Aggressive key for search/dedup: NFKC, invisible chars removed, Arabic
    normalized, Latin diacritics folded, digits Latin, lower-case, single spaces."""
    text = unicodedata.normalize("NFKC", strip_invisible(text))
    text = normalize_digits(normalize_arabic(text))
    text = "".join(
        c
        for c in unicodedata.normalize("NFD", text)
        if not unicodedata.combining(c) or "\u0600" <= c <= "\u06ff"
    )
    return _SPACE.sub(" ", text).strip().casefold()


# --- Arabic -> Latin transliteration for name matching ------------------------------

_TRANSLIT = {
    "ا": "a",
    "أ": "a",
    "إ": "i",
    "آ": "a",
    "ب": "b",
    "ت": "t",
    "ث": "th",
    "ج": "j",
    "ح": "h",
    "خ": "kh",
    "د": "d",
    "ذ": "dh",
    "ر": "r",
    "ز": "z",
    "س": "s",
    "ش": "sh",
    "ص": "s",
    "ض": "d",
    "ط": "t",
    "ظ": "z",
    "ع": "",
    "غ": "gh",
    "ف": "f",
    "ق": "q",
    "ك": "k",
    "ل": "l",
    "م": "m",
    "ن": "n",
    "ه": "h",
    "ة": "a",
    "و": "w",
    "ي": "y",
    "ى": "a",
    "ء": "",
    "ئ": "",
    "ؤ": "",
}


def transliterate(text: str) -> str:
    """Rough, deterministic Arabic->Latin skeleton for comparing names across scripts."""
    out = []
    for ch in normalize_arabic(TASHKEEL.sub("", text)):
        out.append(_TRANSLIT.get(ch, ch))
    return "".join(out)


def name_skeleton(name: str) -> str:
    """Script-independent comparison key: transliterate, fold Latin vowel/spelling
    variants (Mohammad/Muhammed/محمد), drop the article 'al-'."""
    s = transliterate(match_key(name))
    s = re.sub(r"[^a-z ]", " ", s)
    words = []
    for w in s.split():
        if w in {"al", "el", "bin", "ibn", "ben"}:  # article / patronymic particles
            continue
        w = re.sub(r"^(al|el)(?=[a-z]{3})", "", w)
        w = w.replace("ou", "u").replace("ee", "i").replace("oo", "u")
        w = re.sub(r"[aeiouy]", "", w)  # consonant skeleton
        w = re.sub(r"(.)\1+", r"\1", w)
        w = w.replace("q", "k").replace("j", "g").replace("dh", "d").replace("th", "t")
        if w:
            words.append(w)
    return " ".join(words)
