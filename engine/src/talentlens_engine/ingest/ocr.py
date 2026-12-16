"""OCR with the Tesseract command-line engine (ara+eng+fra).

The CLI is used instead of a Python binding so the engine has no native OCR dependency;
the path is configurable and bundled with the installer in M7.
"""

from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

DEFAULT_LANGS = "ara+eng+fra"


@dataclass(frozen=True)
class OcrResult:
    text: str
    confidence: float  # mean word confidence 0..1


def find_tesseract(configured: str | None = None) -> str | None:
    if configured and Path(configured).exists():
        return configured
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        exe = Path(bundle) / "tesseract" / ("tesseract.exe" if os.name == "nt" else "tesseract")
        if exe.exists():
            return str(exe)
    found = shutil.which("tesseract")
    if found:
        return found
    if os.name == "nt":
        default = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
        if default.exists():
            return str(default)
    return None


def preprocess(img: Image.Image) -> Image.Image:
    """Grayscale, auto-contrast and upscale small scans: cheap steps that help Tesseract."""
    img = ImageOps.exif_transpose(img).convert("L")
    if img.width < 1600:
        scale = 1600 / img.width
        img = img.resize(
            (int(img.width * scale), int(img.height * scale)), Image.Resampling.LANCZOS
        )
    return ImageOps.autocontrast(img)


def ocr_image(
    img: Image.Image, tesseract: str, langs: str = DEFAULT_LANGS, timeout: int = 90
) -> OcrResult:
    buf = io.BytesIO()
    preprocess(img).save(buf, format="PNG")
    common = [tesseract, "stdin", "stdout", "-l", langs, "--psm", "3"]
    text = subprocess.run(
        common, input=buf.getvalue(), capture_output=True, timeout=timeout, check=True
    ).stdout.decode("utf-8", "replace")
    tsv = subprocess.run(
        [*common, "tsv"], input=buf.getvalue(), capture_output=True, timeout=timeout, check=True
    ).stdout.decode("utf-8", "replace")
    confs = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        try:
            c = float(row.get("conf") or -1)
        except ValueError:
            continue
        if c >= 0 and (row.get("text") or "").strip():
            confs.append(c / 100)
    # Tesseract adds LRM/RLM marks around mixed-direction runs; they carry no content.
    text = text.replace("\u200e", "").replace("\u200f", "")
    return OcrResult(
        text=text.strip(), confidence=round(sum(confs) / len(confs), 3) if confs else 0.0
    )
