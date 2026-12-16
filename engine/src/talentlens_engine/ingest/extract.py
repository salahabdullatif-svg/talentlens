"""Text extraction per file type, with OCR fallback and hidden-text separation.

Text a human reader would not see (white or near-invisible text, microscopic fonts,
text outside the page, hidden Word runs) is removed from the document text and kept
in `hidden_texts`, so it can be flagged but never reaches the evaluation prompts.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from PIL import Image

from ..text.language import detect_language
from .detect import detect_type
from .model import ExtractedDocument, Page
from .ocr import DEFAULT_LANGS, OcrResult, find_tesseract, ocr_image
from .quality import text_quality

MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 40
OCR_THRESHOLD = 0.45  # page text quality below this triggers OCR
MIN_FONT_PT = 4.0


class ExtractionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def extract(data: bytes, filename: str = "", tesseract: str | None = None) -> ExtractedDocument:
    if len(data) > MAX_BYTES:
        raise ExtractionError("file_too_large", f"File exceeds {MAX_BYTES // (1024 * 1024)} MB.")
    kind = detect_type(data, filename)
    if kind is None:
        raise ExtractionError("unsupported_type", "Unsupported or unrecognised file type.")
    tess = find_tesseract(tesseract)
    if kind == "pdf":
        doc = _pdf(data, tess)
    elif kind == "docx":
        doc = _docx(data)
    elif kind == "doc":
        doc = _doc(data)
    elif kind == "odt":
        doc = _odt(data)
    elif kind == "rtf":
        doc = _rtf(data)
    elif kind == "txt":
        doc = ExtractedDocument(
            file_type="txt", pages=[Page(number=1, text=decode_text(data), method="text")]
        )
    elif kind in {"png", "jpg", "tiff", "webp", "bmp"}:
        doc = _image(data, kind, tess)
    else:
        raise ExtractionError(
            "unsupported_type", f"'{kind}' files are imported as archives, not CVs."
        )
    # NFKC turns Arabic presentation forms (common in PDFs) and ligatures into plain letters.
    for page in doc.pages:
        page.text = unicodedata.normalize("NFKC", page.text)
    doc.hidden_texts = [unicodedata.normalize("NFKC", t) for t in doc.hidden_texts]
    doc.quality = text_quality(doc.text)
    if not doc.text.strip():
        raise ExtractionError("no_text", "No readable text was found in this file.")
    return doc


def decode_text(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    for enc in ("utf-8", "cp1256"):  # cp1256: Arabic Windows exports
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


# --- PDF ------------------------------------------------------------------------------


def _is_near_white(color: int) -> bool:
    r, g, b = (color >> 16) & 255, (color >> 8) & 255, color & 255
    return min(r, g, b) >= 235


def _pdf(data: bytes, tess: str | None) -> ExtractedDocument:
    import pymupdf

    try:
        pdf = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ExtractionError("corrupt_file", "The PDF could not be opened.") from exc
    if pdf.needs_pass:
        raise ExtractionError("encrypted_pdf", "The PDF is password-protected.")
    if pdf.page_count > MAX_PAGES:
        raise ExtractionError("too_many_pages", f"More than {MAX_PAGES} pages.")

    pages: list[Page] = []
    hidden: list[str] = []
    warnings: list[str] = []
    for index, page in enumerate(pdf, start=1):
        invisible = _invisible_spans(page)
        visible_lines: list[str] = []
        rect = page.rect
        for block in page.get_text("dict", sort=True)["blocks"]:
            for line in block.get("lines", []):
                parts = []
                for span in line["spans"]:
                    text = span["text"]
                    if not text.strip():
                        parts.append(text)
                        continue
                    x0, y0, x1, y1 = span["bbox"]
                    off_page = x1 < rect.x0 or x0 > rect.x1 or y1 < rect.y0 or y0 > rect.y1
                    if (
                        _is_near_white(span["color"])
                        or span["size"] < MIN_FONT_PT
                        or off_page
                        or (round(x0), round(y0), text.strip()) in invisible
                    ):
                        hidden.append(text.strip())
                    else:
                        parts.append(text)
                line_text = "".join(parts).strip()
                if line_text:
                    visible_lines.append(line_text)
            if visible_lines and visible_lines[-1] != "":
                visible_lines.append("")
        text = "\n".join(visible_lines).strip()
        if text_quality(text) < OCR_THRESHOLD:
            if tess:
                pix = page.get_pixmap(dpi=300)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                result = _safe_ocr(img, tess, warnings)
                if result and (
                    len(result.text) > len(text) or text_quality(result.text) > text_quality(text)
                ):
                    pages.append(
                        Page(
                            number=index,
                            text=result.text,
                            method="ocr",
                            ocr_confidence=result.confidence,
                        )
                    )
                    continue
            else:
                warnings.append("ocr_unavailable")
        pages.append(Page(number=index, text=text, method="text"))
    return ExtractedDocument(
        file_type="pdf", pages=pages, hidden_texts=hidden, warnings=sorted(set(warnings))
    )


def _invisible_spans(page) -> set[tuple[int, int, str]]:
    """Spans drawn with render mode 3 (invisible) or zero opacity."""
    out: set[tuple[int, int, str]] = set()
    try:
        traces = page.get_texttrace()
    except Exception:
        return out
    for t in traces:
        if t.get("type") == 3 or t.get("opacity", 1) == 0:
            chars = t.get("chars") or []
            text = "".join(chr(c[0]) for c in chars).strip()
            bbox = t.get("bbox") or (0, 0, 0, 0)
            if text:
                out.add((round(bbox[0]), round(bbox[1]), text))
    return out


_TESS_LANG = {"ar": "ara", "en": "eng", "fr": "fra"}


def _safe_ocr(img: Image.Image, tess: str, warnings: list[str]) -> OcrResult | None:
    """OCR with all supported languages, then once more with only the languages found on
    the page (fewer candidate scripts read Arabic noticeably better); keep the result with
    the higher mean word confidence."""
    try:
        first = ocr_image(img, tess)
        found = [_TESS_LANG[x] for x in detect_language(first.text).languages if x in _TESS_LANG]
        if found and "eng" not in found:
            found.append("eng")  # e-mails, links and tool names are always Latin
        narrowed = "+".join(dict.fromkeys(found))
        if not narrowed or narrowed == DEFAULT_LANGS:
            return first
        second = ocr_image(img, tess, langs=narrowed)
        return second if second.confidence >= first.confidence else first
    except (subprocess.SubprocessError, OSError):
        warnings.append("ocr_failed")
        return None


# --- Office formats -----------------------------------------------------------------


def _docx(data: bytes) -> ExtractedDocument:
    import docx
    from docx.shared import Pt

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError("corrupt_file", "The Word document could not be opened.") from exc
    lines: list[str] = []
    hidden: list[str] = []

    def paragraph_text(par) -> str:
        parts = []
        for run in par.runs:
            font = run.font
            color = (
                font.color.rgb if font.color is not None and font.color.type is not None else None
            )
            is_white = color is not None and min(color[0], color[1], color[2]) >= 235
            tiny = font.size is not None and font.size < Pt(MIN_FONT_PT)
            if run.text.strip() and (font.hidden or is_white or tiny):
                hidden.append(run.text.strip())
            else:
                parts.append(run.text)
        return "".join(parts).strip() if par.runs else par.text.strip()

    for section in document.sections:
        # A header "linked to previous" has no part of its own; reading it would make
        # python-docx create one from a template (and mutate the document).
        if section.header.is_linked_to_previous:
            continue
        for par in section.header.paragraphs:
            if t := paragraph_text(par):
                lines.append(t)
    for block in document.element.body.iterchildren():
        tag = block.tag.rsplit("}", 1)[-1]
        if tag == "p":
            from docx.text.paragraph import Paragraph

            if t := paragraph_text(Paragraph(block, document)):
                lines.append(t)
        elif tag == "tbl":
            from docx.table import Table

            for row in Table(block, document).rows:
                cells = []
                for cell in row.cells:
                    cell_text = " ".join(t for p in cell.paragraphs if (t := paragraph_text(p)))
                    if cell_text and cell_text not in cells:
                        cells.append(cell_text)
                if cells:
                    lines.append(" | ".join(cells))
    return ExtractedDocument(
        file_type="docx",
        pages=[Page(number=1, text="\n".join(lines), method="text")],
        hidden_texts=hidden,
    )


def _doc(data: bytes) -> ExtractedDocument:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise ExtractionError(
            "doc_needs_conversion",
            "Legacy .doc files need LibreOffice; save the file as DOCX or PDF.",
        )
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "input.doc"
        src.write_bytes(data)
        try:
            subprocess.run(
                [
                    soffice,
                    "--headless",
                    "--norestore",
                    "--convert-to",
                    "docx",
                    "--outdir",
                    tmp,
                    str(src),
                ],
                capture_output=True,
                timeout=120,
                check=True,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            raise ExtractionError(
                "conversion_failed", "The .doc file could not be converted."
            ) from exc
        out = Path(tmp) / "input.docx"
        if not out.exists():
            raise ExtractionError("conversion_failed", "The .doc file could not be converted.")
        doc = _docx(out.read_bytes())
    doc.file_type = "doc"
    return doc


def _odt(data: bytes) -> ExtractedDocument:
    from odf import teletype, text
    from odf.opendocument import load

    try:
        document = load(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError("corrupt_file", "The ODT document could not be opened.") from exc
    lines = [
        teletype.extractText(el).strip()
        for el in document.getElementsByType(text.P) + document.getElementsByType(text.H)
    ]
    return ExtractedDocument(
        file_type="odt",
        pages=[Page(number=1, text="\n".join(t for t in lines if t), method="text")],
    )


def _rtf(data: bytes) -> ExtractedDocument:
    from striprtf.striprtf import rtf_to_text

    return ExtractedDocument(
        file_type="rtf",
        pages=[Page(number=1, text=rtf_to_text(decode_text(data)).strip(), method="text")],
    )


def _image(data: bytes, kind: str, tess: str | None) -> ExtractedDocument:
    if not tess:
        raise ExtractionError("ocr_unavailable", "OCR engine (Tesseract) is not installed.")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as exc:
        raise ExtractionError("corrupt_file", "The image could not be opened.") from exc
    if img.width * img.height > 60_000_000:
        raise ExtractionError("file_too_large", "Image resolution is too large.")
    warnings: list[str] = []
    result = _safe_ocr(img, tess, warnings)
    if result is None:
        raise ExtractionError("ocr_failed", "OCR failed on this image.")
    return ExtractedDocument(
        file_type=kind,
        pages=[Page(number=1, text=result.text, method="ocr", ocr_confidence=result.confidence)],
        warnings=warnings,
    )
