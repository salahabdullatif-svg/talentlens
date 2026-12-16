"""Data model of an extracted document: page texts plus security findings."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Page(BaseModel):
    number: int  # 1-based
    text: str
    method: str  # "text" | "ocr"
    ocr_confidence: float | None = None


class Finding(BaseModel):
    kind: str  # hidden_text | tiny_text | invisible_chars | instruction_phrase | ...
    page: int | None = None
    excerpt: str = ""
    detail: str = ""


class ExtractedDocument(BaseModel):
    file_type: str
    pages: list[Page]
    findings: list[Finding] = Field(default_factory=list)  # filled by the scanner
    hidden_texts: list[str] = Field(default_factory=list)  # text a reader would not see
    quality: float = 0.0  # 0..1 text quality estimate
    warnings: list[str] = Field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages)

    def page_offsets(self) -> list[int]:
        """Start offset of each page inside `text` (pages joined by two newlines)."""
        offsets, pos = [], 0
        for p in self.pages:
            offsets.append(pos)
            pos += len(p.text) + 2
        return offsets
