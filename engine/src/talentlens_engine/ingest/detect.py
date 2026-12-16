"""File type detection from content (magic bytes), never from the extension alone."""

from __future__ import annotations

import zipfile
from io import BytesIO

SUPPORTED = {"pdf", "docx", "odt", "rtf", "txt", "doc", "png", "jpg", "tiff", "webp", "bmp", "zip"}


def detect_type(data: bytes, filename: str = "") -> str | None:
    head = data[:16]
    name = filename.lower()
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\x89PNG"):
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    if head[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if head[:2] == b"BM":
        return "bmp"
    if head.startswith(b"{\\rtf"):
        return "rtf"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):  # OLE2: legacy .doc
        return "doc"
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(BytesIO(data)) as z:
                names = set(z.namelist())
                if "word/document.xml" in names:
                    return "docx"
                if "xl/workbook.xml" in names:
                    return "xlsx"  # spreadsheet: tabular import, not a CV
                if "mimetype" in names and z.read("mimetype").startswith(
                    b"application/vnd.oasis.opendocument.text"
                ):
                    return "odt"
        except zipfile.BadZipFile:
            return None
        return "zip"
    if name.endswith(".csv"):
        return "csv"
    if name.endswith((".txt", ".md")) or _looks_like_text(data):
        return "txt"
    return None


def _looks_like_text(data: bytes) -> bool:
    sample = data[:4096]
    if not sample or b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False
