"""Parsing of CV dates in English, French and Arabic into (year, month)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from .arabic import normalize_arabic, normalize_digits

_MONTHS = {
    # English
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
    # French
    "janv": 1,
    "janvier": 1,
    "fevr": 2,
    "fevrier": 2,
    "mars": 3,
    "avr": 4,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juil": 7,
    "juillet": 7,
    "aout": 8,
    "sept.": 9,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "decembre": 12,
}
# Arabic month names: Levantine (Syriac) and Egyptian/Gulf (transliterated) forms, normalized.
_AR_MONTHS = {
    "كانون الثاني": 1,
    "شباط": 2,
    "اذار": 3,
    "نيسان": 4,
    "ايار": 5,
    "حزيران": 6,
    "تموز": 7,
    "اب": 8,
    "ايلول": 9,
    "تشرين الاول": 10,
    "تشرين الثاني": 11,
    "كانون الاول": 12,
    "يناير": 1,
    "فبراير": 2,
    "مارس": 3,
    "ابريل": 4,
    "مايو": 5,
    "يونيو": 6,
    "يوليو": 7,
    "اغسطس": 8,
    "سبتمبر": 9,
    "اكتوبر": 10,
    "نوفمبر": 11,
    "ديسمبر": 12,
}
_AR_MONTHS = {normalize_arabic(k): v for k, v in _AR_MONTHS.items()}
_PRESENT = re.compile(
    r"\b(present|current|now|today|ongoing|actuel|actuellement|aujourd'hui|en cours)\b|"
    r"حتى الان|حتى الآن|حاليا|حالياً|الان|الآن|لغاية الان",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class YearMonth:
    year: int
    month: int | None = None  # None when only the year is known

    def index(self, default_month: int = 1) -> int:
        return self.year * 12 + (self.month or default_month) - 1


def is_present(text: str) -> bool:
    return bool(_PRESENT.search(text))


def parse_date(text: str, today: date | None = None) -> YearMonth | None:
    """Parse '03/2019', '2019-03', 'March 2019', 'mars 2019', 'آذار 2019', '2019'.
    'Present' variants return today's month."""
    if not text:
        return None
    if is_present(text):
        t = today or date.today()
        return YearMonth(t.year, t.month)
    s = normalize_digits(normalize_arabic(text)).strip().lower()
    s = s.replace("é", "e").replace("û", "u").replace("è", "e")
    m = re.search(r"\b(\d{1,2})\s*[/.\-]\s*((?:19|20)\d{2})\b", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return YearMonth(int(m.group(2)), int(m.group(1)))
    m = re.search(r"\b((?:19|20)\d{2})\s*[/.\-]\s*(\d{1,2})\b", s)
    if m and 1 <= int(m.group(2)) <= 12:
        return YearMonth(int(m.group(1)), int(m.group(2)))
    year = re.search(r"\b((?:19|20)\d{2})\b", s)
    if not year:
        return None
    for name, month in sorted(_AR_MONTHS.items(), key=lambda kv: -len(kv[0])):
        if name in s:
            return YearMonth(int(year.group(1)), month)
    for token in re.findall(r"[a-z.]+", s):
        if token.rstrip(".") in _MONTHS:
            return YearMonth(int(year.group(1)), _MONTHS[token.rstrip(".")])
    return YearMonth(int(year.group(1)))
