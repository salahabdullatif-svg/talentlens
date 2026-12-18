"""Blind review (Section 4): what the recruiter sees while screening hides who the person is.

`mask_text` blanks identity in CV text with the same number of characters, so evidence
offsets still point at the right words: labelled personal lines (name, date of birth,
nationality, marital status, religion, address, ID...), emails, phone numbers, links and the
person's known name, address and ID numbers. `redact_profile` removes education dates (a
graduation year is an age signal) and, optionally, school and university names.
"""

from __future__ import annotations

import re
from typing import Any

from ..extraction.identity import _EMAIL, _LABEL_RES, _LINK, _PHONE
from ..text.arabic import normalize_arabic

MASK = "•"


def _blank(chars: list[str], start: int, end: int) -> None:
    for i in range(start, min(end, len(chars))):
        if not chars[i].isspace():
            chars[i] = MASK


def mask_text(text: str, known: list[str]) -> str:
    chars = list(text)
    pos = 0
    for line in text.split("\n"):
        norm = normalize_arabic(line)
        # normalize_arabic keeps the line length for the characters it maps one to one; when it
        # does not, mask the whole line (a labelled personal line is hidden either way).
        for rx in _LABEL_RES.values():
            if rx.match(norm):
                _blank(chars, pos, pos + len(line))
                break
        pos += len(line) + 1
    for rx in (_EMAIL, _LINK):
        for m in rx.finditer(text):
            _blank(chars, m.start(), m.end())
    for m in _PHONE.finditer(text):
        if len(re.findall(r"[\d\u0660-\u0669]", m.group(0))) >= 8:
            _blank(chars, m.start(), m.end())
    values = {v.strip() for v in known if v and len(v.strip()) >= 3}
    for v in sorted(values, key=len, reverse=True):
        for m in re.finditer(rf"(?<![\w]){re.escape(v)}(?![\w])", text, flags=re.IGNORECASE):
            _blank(chars, m.start(), m.end())
    return "".join(chars)


def known_values(identity: dict[str, Any] | None) -> list[str]:
    if not identity:
        return []
    import json

    out: list[str] = []
    if identity.get("name"):
        out += [identity["name"], *identity["name"].split()]
    if identity.get("address"):
        out.append(identity["address"])
    for k in ("emails_json", "phones_json", "links_json", "id_numbers_json"):
        out += json.loads(identity.get(k) or "[]")
    protected = json.loads(identity.get("protected_json") or "{}")
    out += [v for v in protected.values() if isinstance(v, str)]
    return out


def redact_profile(profile: dict[str, Any], *, hide_institutions: bool) -> dict[str, Any]:
    p = dict(profile)
    p["education"] = [
        {
            **e,
            "start": None,
            "end": None,
            **({"institution": None, "evidence": "", "span": None} if hide_institutions else {}),
        }
        for e in profile.get("education", [])
    ]
    return p
