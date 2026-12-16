"""Local identity capture and de-identification before any cloud call.

Runs entirely on this machine. Direct identifiers (name, e-mail, phone, address, ID
numbers, profile links) become tokens; protected attributes (date of birth, age,
gender, marital status, children, nationality, religion, health, photo) are captured
into the encrypted identity record and their lines are removed from the text the
model sees, so no prompt ever receives them (Section 4).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..privacy.redact import SanitizedText, Sanitizer
from ..text.arabic import normalize_arabic

_LABELS: dict[str, list[str]] = {
    "name": ["name", "full name", "nom", "nom complet", "الاسم", "الاسم الكامل"],
    "date_of_birth": [
        "date of birth",
        "dob",
        "birth date",
        "born",
        "date de naissance",
        "né le",
        "née le",
        "تاريخ الميلاد",
        "تاريخ الولادة",
        "مواليد",
    ],
    "age": ["age", "âge", "العمر", "السن"],
    "place_of_birth": [
        "place of birth",
        "lieu de naissance",
        "مكان الولادة",
        "محل الولادة",
        "مكان الميلاد",
    ],
    "gender": ["gender", "sex", "sexe", "الجنس", "النوع"],
    "marital_status": [
        "marital status",
        "civil status",
        "situation familiale",
        "état civil",
        "الحالة الاجتماعية",
        "الوضع العائلي",
        "الحالة العائلية",
    ],
    "children": ["children", "dependents", "enfants", "عدد الأولاد", "الأولاد", "عدد الاطفال"],
    "nationality": ["nationality", "citizenship", "nationalité", "الجنسية"],
    "religion": ["religion", "sect", "confession", "الديانة", "الدين", "المذهب", "الطائفة"],
    "health": ["health", "medical condition", "disability", "santé", "الحالة الصحية"],
    "address": ["address", "adresse", "العنوان", "عنوان السكن"],
    "id_number": [
        "passport",
        "passport no",
        "id number",
        "national id",
        "cin",
        "رقم الهوية",
        "رقم جواز السفر",
        "رقم الجواز",
        "الرقم الوطني",
    ],
    "military_service": ["military service", "service militaire", "الخدمة العسكرية", "خدمة العلم"],
}
PROTECTED = {
    "date_of_birth",
    "age",
    "place_of_birth",
    "gender",
    "marital_status",
    "children",
    "nationality",
    "religion",
    "health",
    "military_service",
}
DIRECT = {"name", "address", "id_number"}

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?:\+|00)?[\d\u0660-\u0669][\d\u0660-\u0669\s\-().]{6,}[\d\u0660-\u0669]")
_LINK = re.compile(r"(?:https?://|www\.)\S+|linkedin\.com/\S+", re.IGNORECASE)
_TITLE_WORDS = re.compile(
    r"\b(curriculum|vitae|resume|résumé|cv|profile|profil|engineer|manager|developer|analyst|"
    r"accountant|consultant|director|officer|specialist|assistant|designer|teacher|nurse|"
    r"ingénieur|responsable|directeur|chef|comptable|développeur|summary|objective|contact)\b|"
    r"السيرة|الذاتية|مهندس|مدير|محاسب|مطور|محلل|مستشار|معلم|ممرض|مصمم|اخصائي|أخصائي|مسؤول|ملخص|الهدف|معلومات",
    re.IGNORECASE,
)


@dataclass
class IdentityCapture:
    name: str | None = None
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    address: str | None = None
    id_numbers: list[str] = field(default_factory=list)
    protected: dict[str, str] = field(default_factory=dict)  # attribute -> value as written


@dataclass
class Deidentified:
    sanitized: SanitizedText
    identity: IdentityCapture
    removed_lines: int


def _label_regex(labels: list[str]) -> re.Pattern[str]:
    alts = "|".join(
        re.escape(normalize_arabic(lbl)) for lbl in sorted(labels, key=len, reverse=True)
    )
    return re.compile(rf"^\s*[•\-–*]?\s*(?:{alts})\s*[:：\-–]\s*(.+)$", re.IGNORECASE)


_LABEL_RES = {k: _label_regex(v) for k, v in _LABELS.items()}


def _guess_name(lines: list[str]) -> str | None:
    for line in lines[:8]:
        s = line.strip()
        if not s or any(ch.isdigit() for ch in s) or "@" in s or "|" in s or len(s) > 60:
            continue
        if _TITLE_WORDS.search(s):
            continue
        words = re.findall(r"[^\s,.:;()]+", s)
        if not 2 <= len(words) <= 5:
            continue
        arabic = all(re.match(r"^[\u0600-\u06ff]+$", w) for w in words)
        latin = all(re.match(r"^[A-ZÀ-Ý][A-Za-zÀ-ÿ'\-]+$", w) or w.isupper() for w in words)
        if arabic or latin:
            return s
    return None


def _process_cell(
    cell: str, ident: IdentityCapture, counters: dict[str, int]
) -> tuple[str | None, int]:
    """Returns (text to keep or None, number of protected/ID values removed)."""
    norm = normalize_arabic(cell)
    for attr, rx in _LABEL_RES.items():
        m = rx.match(norm)
        if not m:
            continue
        parts = re.split(r"[:：\-–]", cell, maxsplit=1)
        value = parts[1].strip() if len(parts) == 2 else m.group(1).strip()
        if attr == "name":
            ident.name = ident.name or value
            return cell, 0  # tokenized below with the other identifiers
        if attr == "address":
            ident.address = value
            counters["address"] += 1
            return f"[[ADDRESS_{counters['address']}]]", 0
        if attr == "id_number":
            ident.id_numbers.append(value)
            return None, 1
        ident.protected[attr] = value
        return None, 1  # protected attribute: never leaves this machine
    return cell, 0


def deidentify(text: str) -> Deidentified:
    ident = IdentityCapture()
    kept: list[str] = []
    removed = 0
    counters = {"address": 0}
    lines = text.splitlines()
    for line in lines:
        # Table rows and one-line headers join cells with " | ": each cell is judged on its
        # own, so a protected cell never takes a neighbouring column's content with it.
        cells = line.split(" | ") if " | " in line else [line]
        out_cells: list[str] = []
        for cell in cells:
            kept_cell, dropped = _process_cell(cell, ident, counters)
            removed += dropped
            if kept_cell is not None:
                out_cells.append(kept_cell)
        if out_cells:  # a line made only of protected cells disappears entirely
            kept.append(" | ".join(out_cells))
    ident.name = ident.name or _guess_name(lines)
    joined = "\n".join(kept)
    ident.emails = sorted(set(_EMAIL.findall(joined)))
    ident.links = sorted(set(_LINK.findall(joined)))
    ident.phones = sorted(
        {p.strip() for p in _PHONE.findall(joined) if len(re.findall(r"[\d\u0660-\u0669]", p)) >= 8}
    )
    known: dict[str, list[str]] = {}
    if ident.name:
        known["name"] = (
            [ident.name, *ident.name.split()] if len(ident.name.split()) <= 4 else [ident.name]
        )
    if ident.id_numbers:
        known["id"] = ident.id_numbers
    sanitized = Sanitizer().sanitize(joined, known)
    return Deidentified(sanitized=sanitized, identity=ident, removed_lines=removed)
