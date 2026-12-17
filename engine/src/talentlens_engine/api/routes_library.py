"""Documents, processing queue, candidates and the review queue."""

from __future__ import annotations

import io
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from .. import audit
from ..errors import EngineError
from ..extraction.schema import CandidateProfile
from ..ingest.ocr import find_tesseract
from ..library import store
from ..library.importers import expand_upload
from ..search.index import remove_candidate
from ..state import EngineState
from ..workflow import assistant
from .deps import engine

router = APIRouter()

MAX_UPLOAD = 200 * 1024 * 1024  # one request (archives included)


class NotFound(EngineError):
    status_code = 404
    code = "not_found"


class Conflict(EngineError):
    status_code = 409
    code = "conflict"


def _queue(state: EngineState):
    state.require_unlocked()
    assert state.queue is not None
    return state.queue


# --- documents ------------------------------------------------------------------------


@router.post("/documents/upload")
async def upload(
    files: list[UploadFile] = File(...), state: EngineState = Depends(engine)
) -> dict[str, Any]:
    queue = _queue(state)
    added, rejected, total = [], [], 0
    for f in files:
        data = await f.read(MAX_UPLOAD + 1)
        total += len(data)
        name = f.filename or "file"
        if total > MAX_UPLOAD:
            rejected.append({"filename": name, "code": "upload_too_large"})
            continue
        exp = expand_upload(data, name)
        for fname, content, kind in exp.files:
            a = store.add_document(state.db, content, fname, kind)
            added.append(a.__dict__)
        rejected += [{"filename": n, "code": c} for n, c in exp.rejected]
    audit.record(
        state.db, "documents.uploaded", details={"added": len(added), "rejected": len(rejected)}
    )
    queue.wake()
    return {"added": added, "rejected": rejected}


_DOC_COLUMNS = (
    "d.id, d.filename, d.file_type, d.size_bytes, d.status, d.duplicate_of, d.candidate_id,"
    " d.page_count, d.quality, d.language, d.ocr_used, d.error_code, d.error_message,"
    " d.created_at, d.updated_at, d.source_id, s.name AS source_name,"
    " (SELECT count(*) FROM json_each(d.findings_json)) AS findings_count"
)


@router.get("/documents")
def list_documents(
    status: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    state: EngineState = Depends(engine),
) -> dict[str, Any]:
    where, params = "d.deleted_at IS NULL", []
    if status:
        where += " AND d.status = ?"
        params.append(status)
    rows = state.db.query(
        f"SELECT {_DOC_COLUMNS} FROM documents d LEFT JOIN sources s ON s.id = d.source_id"
        f" WHERE {where} ORDER BY d.created_at DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    total = state.db.query_one(
        f"SELECT count(*) AS n FROM documents d WHERE {where}", tuple(params)
    )
    return {"items": rows, "total": total["n"]}


def _document(state: EngineState, doc_id: str) -> dict[str, Any]:
    row = state.db.query_one(
        f"SELECT {_DOC_COLUMNS}, d.pages_json, d.findings_json, d.warnings_json FROM documents d"
        " LEFT JOIN sources s ON s.id = d.source_id WHERE d.id = ? AND d.deleted_at IS NULL",
        (doc_id,),
    )
    if not row:
        raise NotFound("Document not found.")
    row["pages"] = json.loads(row.pop("pages_json") or "[]")
    row["findings"] = json.loads(row.pop("findings_json"))
    row["warnings"] = json.loads(row.pop("warnings_json"))
    return row


@router.get("/documents/{doc_id}")
def get_document(doc_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return _document(state, doc_id)


@router.get("/documents/{doc_id}/pages/{page}.png")
def page_image(
    doc_id: str,
    page: int,
    scale: float = Query(1.5, ge=0.5, le=3),
    state: EngineState = Depends(engine),
) -> Response:
    """Rendered page for side-by-side review. PDFs and images only; other formats are
    reviewed on their extracted text."""
    meta = state.db.query_one("SELECT file_type FROM documents WHERE id = ?", (doc_id,))
    data = store.document_blob(state.db, doc_id)
    if not meta or data is None:
        raise NotFound("Document not found.")
    kind = meta["file_type"]
    if kind == "pdf":
        import pymupdf

        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if not 1 <= page <= pdf.page_count:
                raise NotFound("Page not found.")
            png = pdf[page - 1].get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png")
    elif kind in ("png", "jpg", "tiff", "webp", "bmp") and page == 1:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((int(1200 * scale), int(1700 * scale)))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            png = buf.getvalue()
    else:
        raise NotFound("No page image for this file type.", code="no_preview")
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: str, state: EngineState = Depends(engine)) -> dict[str, str]:
    with state.db.transaction() as conn:
        conn.execute("DELETE FROM document_blobs WHERE document_id = ?", (doc_id,))
        conn.execute(
            "UPDATE jobs SET status = 'cancelled' WHERE document_id = ? AND status != 'done'",
            (doc_id,),
        )
        conn.execute(
            "UPDATE documents SET deleted_at = ?, pages_json = NULL WHERE id = ?",
            (store.now(), doc_id),
        )
    audit.record(state.db, "document.deleted", entity_type="document", entity_id=doc_id)
    return {"status": "deleted"}


# --- queue --------------------------------------------------------------------------------


@router.get("/queue")
def queue_status(state: EngineState = Depends(engine)) -> dict[str, Any]:
    stats = _queue(state).stats()
    tess = find_tesseract(state.settings().tesseract_path)
    stats["ocr_available"] = tess is not None
    return stats


@router.post("/queue/pause")
def pause(state: EngineState = Depends(engine)) -> dict[str, Any]:
    _queue(state).set_paused(True)
    return queue_status(state)


@router.post("/queue/resume")
def resume(state: EngineState = Depends(engine)) -> dict[str, Any]:
    q = _queue(state)
    q.set_paused(False)
    q.resume_blocked()
    return queue_status(state)


@router.post("/queue/retry")
def retry(state: EngineState = Depends(engine)) -> dict[str, Any]:
    n = _queue(state).retry_failed()
    audit.record(state.db, "queue.retry", details={"documents": n})
    return queue_status(state)


# --- candidates ---------------------------------------------------------------------------


def _blind(state: EngineState) -> bool:
    return state.settings().blind_mode


@router.get("/candidates")
def list_candidates(
    q: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    state: EngineState = Depends(engine),
) -> dict[str, Any]:
    blind = _blind(state)
    where, params = "c.deleted_at IS NULL", []
    if q:
        like = f"%{q.strip()}%"
        where += " AND (c.headline LIKE ? OR c.city LIKE ? OR v.profile_json LIKE ?"
        params += [like, like, like]
        if not blind:
            where += " OR i.name LIKE ? OR i.emails_json LIKE ?"
            params += [like, like]
        where += ")"
    rows = state.db.query(
        "SELECT c.id, c.headline, c.city, c.country, c.primary_language, c.experience_months,"
        " c.confidence, c.updated_at, c.created_at, i.name,"
        " (SELECT count(*) FROM review_items r WHERE r.candidate_id = c.id AND r.status = 'open') AS open_reviews,"
        " (SELECT count(*) FROM candidate_versions x WHERE x.candidate_id = c.id) AS versions"
        " FROM candidates c LEFT JOIN candidate_identity i ON i.candidate_id = c.id"
        " LEFT JOIN candidate_versions v ON v.id = c.current_version_id"
        f" WHERE {where} ORDER BY c.updated_at DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    if blind:
        for r in rows:
            r["name"] = None
    total = state.db.query_one(
        "SELECT count(*) AS n FROM candidates c LEFT JOIN candidate_identity i ON i.candidate_id = c.id"
        f" LEFT JOIN candidate_versions v ON v.id = c.current_version_id WHERE {where}",
        tuple(params),
    )["n"]
    return {"items": rows, "total": total, "blind": blind}


def _identity(state: EngineState, candidate_id: str) -> dict[str, Any] | None:
    if _blind(state):
        return None
    row = state.db.query_one(
        "SELECT * FROM candidate_identity WHERE candidate_id = ?", (candidate_id,)
    )
    if not row:
        return None
    return {
        "name": row["name"],
        "emails": json.loads(row["emails_json"]),
        "phones": json.loads(row["phones_json"]),
        "links": json.loads(row["links_json"]),
        "address": row["address"],
        # Protected attributes are shown to the recruiter on request, never used in scoring.
        "protected": json.loads(row["protected_json"]),
    }


@router.get("/candidates/{candidate_id}")
def get_candidate(candidate_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    c = state.db.query_one(
        "SELECT * FROM candidates WHERE id = ? AND deleted_at IS NULL", (candidate_id,)
    )
    if not c:
        raise NotFound("Candidate not found.")
    versions = state.db.query(
        "SELECT id, version, document_id, confidence, evidence_total, evidence_found, origin,"
        " model, prompt_version, diff_json, created_at FROM candidate_versions"
        " WHERE candidate_id = ? ORDER BY version DESC",
        (candidate_id,),
    )
    for v in versions:
        v["diff"] = json.loads(v.pop("diff_json"))
    current = state.db.query_one(
        "SELECT profile_json FROM candidate_versions WHERE id = ?", (c["current_version_id"],)
    )
    docs = state.db.query(
        "SELECT id, filename, file_type, status, created_at FROM documents"
        " WHERE candidate_id = ? AND deleted_at IS NULL ORDER BY created_at DESC",
        (candidate_id,),
    )
    reviews = state.db.query(
        "SELECT id, kind, reasons_json, created_at FROM review_items"
        " WHERE candidate_id = ? AND status = 'open'",
        (candidate_id,),
    )
    for r in reviews:
        r["reasons"] = json.loads(r.pop("reasons_json"))
    return {
        "candidate": c,
        "identity": _identity(state, candidate_id),
        "profile": json.loads(current["profile_json"]) if current else None,
        "versions": versions,
        "documents": docs,
        "open_reviews": reviews,
    }


@router.get("/candidates/{candidate_id}/versions/{version_id}")
def get_version(candidate_id: str, version_id: str, state: EngineState = Depends(engine)) -> dict:
    row = state.db.query_one(
        "SELECT * FROM candidate_versions WHERE id = ? AND candidate_id = ?",
        (version_id, candidate_id),
    )
    if not row:
        raise NotFound("Version not found.")
    row["profile"] = json.loads(row.pop("profile_json"))
    row["diff"] = json.loads(row.pop("diff_json"))
    return row


@router.delete("/candidates/{candidate_id}")
def delete_candidate(candidate_id: str, state: EngineState = Depends(engine)) -> dict[str, str]:
    """Right to erasure: identity, profiles and original files are removed (secure_delete is
    on, so freed pages are overwritten). The audit log keeps only the id."""
    with state.db.transaction() as conn:
        ids = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM documents WHERE candidate_id = ?", (candidate_id,)
            )
        ]
        for doc_id in ids:
            conn.execute("DELETE FROM document_blobs WHERE document_id = ?", (doc_id,))
        conn.execute("DELETE FROM documents WHERE candidate_id = ?", (candidate_id,))
        versions = "SELECT id FROM candidate_versions WHERE candidate_id = ?"
        conn.execute(f"DELETE FROM corrections WHERE version_id IN ({versions})", (candidate_id,))
        conn.execute(
            "DELETE FROM ai_cache WHERE run_id IN (SELECT ai_run_id FROM candidate_versions"
            " WHERE candidate_id = ?)",
            (candidate_id,),
        )
        conn.execute(
            "DELETE FROM ai_feedback WHERE (target_type = 'card' AND target_id IN"
            " (SELECT id FROM candidate_cards WHERE candidate_id = ?))"
            f" OR (target_type = 'extraction' AND target_id IN ({versions}))",
            (candidate_id, candidate_id),
        )
        conn.execute(
            "DELETE FROM ai_cache WHERE run_id IN (SELECT ai_run_id FROM candidate_cards"
            " WHERE candidate_id = ? AND ai_run_id IS NOT NULL)",
            (candidate_id,),
        )
        # Match evaluations: their cached answers and feedback (results cascade).
        conn.execute(
            "DELETE FROM ai_cache WHERE run_id IN (SELECT ai_run_id FROM match_results"
            " WHERE candidate_id = ? AND ai_run_id IS NOT NULL)",
            (candidate_id,),
        )
        conn.execute(
            "DELETE FROM ai_feedback WHERE target_type = 'match' AND target_id LIKE ?",
            (f"%:{candidate_id}",),
        )
        # Pairwise tie-breaks (rows cascade) and decision memos that name the candidate.
        conn.execute(
            "DELETE FROM ai_cache WHERE run_id IN (SELECT j.value FROM pairwise_results p,"
            " json_each(p.ai_run_ids_json) j WHERE (p.a_id = ? OR p.b_id = ?)"
            " AND p.ai_run_ids_json IS NOT NULL)",
            (candidate_id, candidate_id),
        )
        memos = (
            "SELECT m.id FROM decision_memos m, json_each(m.candidate_ids_json) c WHERE c.value = ?"
        )
        conn.execute(
            f"DELETE FROM ai_cache WHERE run_id IN (SELECT ai_run_id FROM decision_memos"
            f" WHERE id IN ({memos}) AND ai_run_id IS NOT NULL)",
            (candidate_id,),
        )
        conn.execute(
            f"DELETE FROM ai_feedback WHERE target_type IN ('pairwise', 'memo') AND"
            f" (target_id IN ({memos}) OR target_id IN (SELECT id FROM pairwise_results"
            " WHERE a_id = ? OR b_id = ?))",
            (candidate_id, candidate_id, candidate_id),
        )
        conn.execute(f"DELETE FROM decision_memos WHERE id IN ({memos})", (candidate_id,))
        # Interview kits (rows and scorecards cascade): cached answers and feedback.
        conn.execute(
            "DELETE FROM ai_cache WHERE run_id IN (SELECT ai_run_id FROM interview_kits"
            " WHERE candidate_id = ? AND ai_run_id IS NOT NULL)",
            (candidate_id,),
        )
        conn.execute(
            "DELETE FROM ai_feedback WHERE target_type = 'kit' AND target_id IN"
            " (SELECT id FROM interview_kits WHERE candidate_id = ?)",
            (candidate_id,),
        )
        name = conn.execute(
            "SELECT name FROM candidate_identity WHERE candidate_id = ?", (candidate_id,)
        ).fetchone()
        assistant.erase_candidate(conn, candidate_id, name[0] if name else None)
        remove_candidate(conn, candidate_id)
        conn.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))
    audit.record(state.db, "candidate.erased", entity_type="candidate", entity_id=candidate_id)
    return {"status": "erased"}


# --- review queue -------------------------------------------------------------------------


@router.get("/review")
def list_reviews(state: EngineState = Depends(engine)) -> dict[str, Any]:
    blind = _blind(state)
    rows = state.db.query(
        "SELECT r.id, r.kind, r.candidate_id, r.document_id, r.other_candidate_id, r.reasons_json,"
        " r.created_at, c.headline, c.confidence, i.name, d.filename"
        " FROM review_items r LEFT JOIN candidates c ON c.id = r.candidate_id"
        " LEFT JOIN candidate_identity i ON i.candidate_id = r.candidate_id"
        " LEFT JOIN documents d ON d.id = r.document_id"
        " WHERE r.status = 'open' ORDER BY r.created_at"
    )
    for r in rows:
        r["reasons"] = json.loads(r.pop("reasons_json"))
        if blind:
            r["name"] = None
    return {"items": rows}


@router.get("/review/{review_id}")
def get_review(review_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    item = state.db.query_one("SELECT * FROM review_items WHERE id = ?", (review_id,))
    if not item:
        raise NotFound("Review item not found.")
    item["reasons"] = json.loads(item.pop("reasons_json"))
    body: dict[str, Any] = {"item": item}
    if item["version_id"]:
        v = state.db.query_one(
            "SELECT profile_json, confidence, evidence_total, evidence_found FROM candidate_versions WHERE id = ?",
            (item["version_id"],),
        )
        body["profile"] = json.loads(v.pop("profile_json"))
        body["version"] = v
    if item["document_id"]:
        body["document"] = _document(state, item["document_id"])
    if item["candidate_id"]:
        body["identity"] = _identity(state, item["candidate_id"])
    if item["other_candidate_id"]:
        body["other"] = get_candidate(item["other_candidate_id"], state)
        body["this"] = get_candidate(item["candidate_id"], state)
    return body


class ApproveBody(BaseModel):
    profile: CandidateProfile | None = None  # edited profile; None = approve as is


@router.post("/review/{review_id}/approve")
def approve(review_id: str, body: ApproveBody, state: EngineState = Depends(engine)) -> dict:
    try:
        result = store.save_reviewed_profile(state.db, review_id, body.profile)
    except LookupError as exc:
        raise Conflict(str(exc)) from exc
    audit.record(
        state.db, "review.approved", entity_type="review", entity_id=review_id, details=result
    )
    return result


class DuplicateBody(BaseModel):
    action: Literal["merge", "keep_separate"]


@router.post("/review/{review_id}/duplicate")
def resolve_duplicate(
    review_id: str, body: DuplicateBody, state: EngineState = Depends(engine)
) -> dict:
    try:
        result = store.resolve_duplicate(state.db, review_id, body.action)
    except LookupError as exc:
        raise Conflict(str(exc)) from exc
    audit.record(
        state.db, f"review.duplicate.{body.action}", entity_type="review", entity_id=review_id
    )
    return result


@router.post("/review/{review_id}/dismiss")
def dismiss(review_id: str, state: EngineState = Depends(engine)) -> dict[str, str]:
    store.dismiss_review(state.db, review_id)
    audit.record(state.db, "review.dismissed", entity_type="review", entity_id=review_id)
    return {"status": "dismissed"}
