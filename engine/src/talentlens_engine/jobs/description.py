"""Bilingual job description (Arabic + English) for publishing, and its DOCX export."""

from __future__ import annotations

import io
import json

from pydantic import BaseModel

from ..privacy.redact import Sanitizer
from .profile import JobProfile

PROMPT_NAME = "job_description"
PROMPT_VERSION = 1


class DescriptionText(BaseModel):
    title: str
    summary: str
    responsibilities: list[str]
    requirements: list[str]
    nice_to_have: list[str]
    closing: str


class Description(BaseModel):
    ar: DescriptionText
    en: DescriptionText


def generate(profile: JobProfile, llm, prompt) -> tuple[Description, str]:
    """(description, ai run id). The profile holds no personal data; it still goes through
    the sanitizer like every outbound payload."""
    from ..llm.provider import ModelTier

    payload = profile.model_dump(exclude={"roles", "budget"})
    for c in payload["criteria"]:
        c.pop("check", None)
        c.pop("weight", None)
    result = llm.run(
        operation=PROMPT_NAME,
        prompt=prompt,
        data=Sanitizer().sanitize(json.dumps(payload, ensure_ascii=False), {}),
        output_model=Description,
        tier=ModelTier.FAST,
        max_tokens=4000,
        use_cache=True,
    )
    return result.value, result.run_id


_HEADINGS = {
    "ar": ("المهام والمسؤوليات", "المتطلبات", "مؤهلات إضافية مرغوبة"),
    "en": ("Responsibilities", "Requirements", "Nice to have"),
}


def to_docx(desc: Description) -> bytes:
    """Arabic first (right-to-left), then English, on separate pages."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    doc = Document()

    def rtl(paragraph) -> None:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        ppr = paragraph._p.get_or_add_pPr()
        bidi = OxmlElement("w:bidi")
        bidi.set(qn("w:val"), "1")
        ppr.append(bidi)
        for run in paragraph.runs:
            rpr = run._r.get_or_add_rPr()
            el = OxmlElement("w:rtl")
            el.set(qn("w:val"), "1")
            rpr.append(el)

    for i, lang in enumerate(("ar", "en")):
        d: DescriptionText = getattr(desc, lang)
        if i:
            doc.add_page_break()
        heads = _HEADINGS[lang]
        paras = [doc.add_heading(d.title, level=0), doc.add_paragraph(d.summary)]
        for head, items in zip(heads, (d.responsibilities, d.requirements, d.nice_to_have),
                               strict=True):  # fmt: skip
            if not items:
                continue
            paras.append(doc.add_heading(head, level=2))
            paras += [doc.add_paragraph(x, style="List Bullet") for x in items]
        paras.append(doc.add_paragraph(d.closing))
        if lang == "ar":
            for p in paras:
                rtl(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
