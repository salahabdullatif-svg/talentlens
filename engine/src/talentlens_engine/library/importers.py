"""Upload expansion (ZIP archives) and the generic CSV/Excel importer (Section 6, step 1).

Archives are read in memory, never written to disk, so path traversal ("zip slip") cannot
happen; member names are reduced to a base name for display. Zip bombs are bounded by
member count, per-member and total size, and compression ratio, checked while reading.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from ..extraction.derived import compute_metrics
from ..extraction.identity import IdentityCapture
from ..extraction.schema import CandidateProfile, Experience, Language, Skill
from ..ingest.detect import detect_type
from ..ingest.extract import MAX_BYTES, decode_text

MAX_MEMBERS = 1000
MAX_TOTAL = 1024 * 1024 * 1024
MAX_RATIO = 100
CV_TYPES = {"pdf", "docx", "doc", "odt", "rtf", "txt", "png", "jpg", "tiff", "webp", "bmp"}
TABLE_TYPES = {"csv", "xlsx"}
MAX_TABLE_ROWS = 50_000


@dataclass
class Expanded:
    files: list[tuple[str, bytes, str]] = field(default_factory=list)  # name, data, type
    rejected: list[tuple[str, str]] = field(default_factory=list)  # name, code


def _safe_name(name: str) -> str:
    base = PurePosixPath(name.replace("\\", "/")).name
    return re.sub(r"[\x00-\x1f]", "", base)[:200] or "file"


def expand_upload(data: bytes, filename: str) -> Expanded:
    out = Expanded()
    kind = detect_type(data, filename)
    if kind in CV_TYPES:
        if len(data) > MAX_BYTES:
            out.rejected.append((filename, "file_too_large"))
        else:
            out.files.append((filename, data, kind))
        return out
    if kind in TABLE_TYPES:
        out.rejected.append((filename, "use_tabular_import"))
        return out
    if kind != "zip":
        out.rejected.append((filename, "unsupported_type"))
        return out
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        out.rejected.append((filename, "corrupt_file"))
        return out
    total = 0
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if len(infos) > MAX_MEMBERS:
        out.rejected.append((filename, "archive_too_many_files"))
        return out
    for info in infos:
        name = _safe_name(info.filename)
        if info.filename.startswith("__MACOSX/") or name.startswith("."):
            continue
        if info.flag_bits & 0x1:
            out.rejected.append((name, "encrypted_archive_member"))
            continue
        if info.file_size > MAX_BYTES:
            out.rejected.append((name, "file_too_large"))
            continue
        if info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
            out.rejected.append((name, "suspicious_compression"))
            continue
        # Read at most the declared size + 1 byte: headers can lie.
        with zf.open(info) as fh:
            content = fh.read(min(info.file_size, MAX_BYTES) + 1)
        if len(content) > info.file_size or len(content) > MAX_BYTES:
            out.rejected.append((name, "suspicious_compression"))
            continue
        total += len(content)
        if total > MAX_TOTAL:
            out.rejected.append((filename, "archive_too_large"))
            break
        member_kind = detect_type(content, name)
        if member_kind in CV_TYPES:
            out.files.append((name, content, member_kind))
        elif member_kind == "zip":
            out.rejected.append((name, "nested_archive"))
        else:
            out.rejected.append((name, "unsupported_type"))
    return out


# --- tabular import ----------------------------------------------------------------------

FIELDS = [
    "name",
    "email",
    "phone",
    "headline",
    "current_title",
    "current_employer",
    "city",
    "country",
    "experience_years",
    "skills",
    "languages",
    "notes",
]


@dataclass
class Table:
    columns: list[str]
    rows: list[list[str]]


def read_table(data: bytes, filename: str) -> Table:
    kind = detect_type(data, filename)
    if kind == "xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        values = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i > MAX_TABLE_ROWS:
                break
            values.append(["" if v is None else str(v).strip() for v in row])
        wb.close()
    elif kind in ("csv", "txt"):
        text = decode_text(data)
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        values = [
            [c.strip() for c in row]
            for i, row in enumerate(csv.reader(io.StringIO(text), dialect))
            if i <= MAX_TABLE_ROWS
        ]
    else:
        raise ValueError("Upload a CSV or Excel (.xlsx) file.")
    values = [r for r in values if any(r)]
    if not values:
        raise ValueError("The file is empty.")
    width = max(len(r) for r in values)
    header = [
        h or f"column_{i + 1}" for i, h in enumerate(values[0] + [""] * (width - len(values[0])))
    ]
    rows = [r + [""] * (width - len(r)) for r in values[1:]]
    return Table(header, rows)


def guess_mapping(columns: list[str]) -> dict[str, str]:
    """Suggested column → field mapping from common English/French/Arabic headers."""
    hints = {
        "name": r"^(full )?name$|^nom|الاسم",
        "email": r"e-?mail|courriel|البريد",
        "phone": r"phone|mobile|tel|téléphone|الهاتف|الجوال|رقم",
        "headline": r"headline|summary|profile|titre du profil|الملخص",
        "current_title": r"title|position|job|poste|fonction|المسمى|الوظيفة",
        "current_employer": r"employer|company|entreprise|employeur|الشركة|جهة العمل",
        "city": r"city|ville|المدينة",
        "country": r"country|pays|البلد|الدولة",
        "experience_years": r"years|experience|expérience|سنوات|الخبرة",
        "skills": r"skills|compétences|المهارات",
        "languages": r"languages|langues|اللغات",
        "notes": r"notes|comments|remarques|ملاحظات",
    }
    out: dict[str, str] = {}
    for col in columns:
        for fld, rx in hints.items():
            if fld not in out.values() and re.search(rx, col, re.IGNORECASE):
                out[col] = fld
                break
    return out


def _split(value: str) -> list[str]:
    return [v.strip() for v in re.split(r"[,;،|/\n]", value) if v.strip()]


def row_to_candidate(
    row: dict[str, str], mapping: dict[str, str]
) -> tuple[CandidateProfile, IdentityCapture] | None:
    values: dict[str, str] = {}
    for col, fld in mapping.items():
        if fld in FIELDS and row.get(col):
            values[fld] = row[col].strip()
    if not values:
        return None
    ident = IdentityCapture(
        name=values.get("name"),
        emails=[e for e in _split(values.get("email", "")) if "@" in e],
        phones=_split(values.get("phone", "")),
    )
    exps: list[Experience] = []
    if values.get("current_title") or values.get("current_employer"):
        title = values.get("current_title") or ""
        exps.append(
            Experience(
                title=title,
                employer=values.get("current_employer"),
                industry=None,
                city=values.get("city"),
                country=values.get("country"),
                start=None,
                end=None,
                is_current=True,
                responsibilities=[],
                achievements=[],
                evidence=" — ".join(v for v in (title, values.get("current_employer")) if v),
                span=None,
            )
        )
    derived = compute_metrics(exps)
    years = re.search(r"\d+(?:[.,]\d+)?", values.get("experience_years", ""))
    if years:
        derived.total_experience_months = round(float(years.group(0).replace(",", ".")) * 12)
    profile = CandidateProfile(
        headline=values.get("headline") or values.get("current_title"),
        city=values.get("city"),
        country=values.get("country"),
        mobility=None,
        work_authorization=None,
        availability=None,
        expected_salary=None,
        experiences=exps,
        education=[],
        skills=[
            Skill(name=s, category="hard", evidence=s, span=None)
            for s in _split(values.get("skills", ""))
        ],
        languages=[
            Language(language=lang, level_as_written=None, cefr=None, evidence=lang, span=None)
            for lang in _split(values.get("languages", ""))
        ],
        certifications=[],
        projects=[],
        awards=[],
        publications=[],
        volunteering=[],
        derived=derived,
        model_confidence=1.0,
        notes=[values["notes"]] if values.get("notes") else [],
    )
    return profile, ident
