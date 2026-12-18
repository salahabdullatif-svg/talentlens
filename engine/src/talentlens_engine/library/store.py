"""Documents, candidates, versions and the review queue (Section 6, steps 1 and 3).

Duplicate policy (a wrong merge is worse than a missed one):
- identical file (SHA-256) → recorded as a duplicate, not processed again;
- same e-mail or phone → new version of the existing candidate, with a diff — unless the
  names clearly disagree, then a separate candidate plus a "possible duplicate" review;
- similar name only → separate candidate plus a "possible duplicate" review.
The human merges or keeps them apart.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from rapidfuzz import fuzz, process
from ulid import ULID

from ..db.database import Database
from ..extraction.derived import compute_metrics, enrich_experiences, skill_recency
from ..extraction.extractor import Correction, ExtractionOutcome
from ..extraction.identity import IdentityCapture
from ..extraction.schema import CandidateProfile
from ..search.index import index_candidate, remove_candidate
from ..text.arabic import name_skeleton
from .keys import email_key, phone_key

NAME_SAME_MIN = 60  # below this, a shared contact with a different name is not merged
NAME_SIMILAR_MIN = 92  # name-only similarity that triggers a duplicate review


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def new_id() -> str:
    return str(ULID())


def stable_id(kind: str, *parts: str) -> str:
    """An id derived from a record's natural key (M8 sync, ADR-056): the same tag, pipeline
    entry or version number created on two synchronised computers is one record, merged
    column by column, instead of two records that collide on a unique key."""
    digest = hashlib.sha256("\x1f".join((kind, *parts)).encode("utf-8")).hexdigest()
    return f"{kind}_{digest[:24]}"


# --- documents ------------------------------------------------------------------------


@dataclass
class AddedDocument:
    id: str
    filename: str
    status: str
    duplicate_of: str | None = None


def add_document(
    db: Database,
    data: bytes,
    filename: str,
    file_type: str | None,
    source_id: str | None = None,
    source_ref: str | None = None,
) -> AddedDocument:
    sha = hashlib.sha256(data).hexdigest()
    doc_id = new_id()
    with db.transaction() as conn:
        existing = conn.execute(
            "SELECT id FROM documents WHERE sha256 = ? AND status != 'duplicate'"
            " AND deleted_at IS NULL ORDER BY created_at LIMIT 1",
            (sha,),
        ).fetchone()
        if existing:
            conn.execute(
                "INSERT INTO documents(id, sha256, filename, file_type, size_bytes, source_id,"
                " source_ref, status, duplicate_of) VALUES (?,?,?,?,?,?,?, 'duplicate', ?)",
                (
                    doc_id,
                    sha,
                    filename,
                    file_type,
                    len(data),
                    source_id,
                    source_ref,
                    existing["id"],
                ),
            )
            return AddedDocument(doc_id, filename, "duplicate", existing["id"])
        conn.execute(
            "INSERT INTO documents(id, sha256, filename, file_type, size_bytes, source_id,"
            " source_ref) VALUES (?,?,?,?,?,?,?)",
            (doc_id, sha, filename, file_type, len(data), source_id, source_ref),
        )
        conn.execute("INSERT INTO document_blobs(document_id, data) VALUES (?, ?)", (doc_id, data))
        conn.execute(
            "INSERT INTO jobs(id, kind, document_id) VALUES (?, 'process_document', ?)",
            (new_id(), doc_id),
        )
    return AddedDocument(doc_id, filename, "queued")


def document_blob(db: Database, doc_id: str) -> bytes | None:
    row = db.query_one("SELECT data FROM document_blobs WHERE document_id = ?", (doc_id,))
    return bytes(row["data"]) if row else None


# --- duplicate detection ----------------------------------------------------------------


@dataclass
class Match:
    kind: str  # "same" | "possible" | "none"
    candidate_id: str | None = None
    reason: str = ""


def contact_keys(identity: IdentityCapture) -> list[tuple[str, str]]:
    keys = [("email", email_key(e)) for e in identity.emails]
    keys += [("phone", k) for p in identity.phones if (k := phone_key(p))]
    return sorted(set(keys))


def find_match(conn: Any, identity: IdentityCapture) -> Match:
    skeleton = name_skeleton(identity.name) if identity.name else ""
    hits: dict[str, int] = {}
    for kind, value in contact_keys(identity):
        for row in conn.execute(
            "SELECT k.candidate_id FROM candidate_keys k JOIN candidates c ON c.id = k.candidate_id"
            " WHERE k.kind = ? AND k.value = ? AND c.deleted_at IS NULL",
            (kind, value),
        ):
            hits[row["candidate_id"]] = hits.get(row["candidate_id"], 0) + 1
    if hits:
        cid = max(hits, key=lambda k: hits[k])
        row = conn.execute(
            "SELECT name_skeleton FROM candidate_identity WHERE candidate_id = ?", (cid,)
        ).fetchone()
        other = row["name_skeleton"] if row else ""
        if skeleton and other and fuzz.token_sort_ratio(skeleton, other) < NAME_SAME_MIN:
            return Match("possible", cid, "shared_contact_different_name")
        return Match("same", cid, "shared_contact")
    if skeleton:
        rows = conn.execute(
            "SELECT i.candidate_id, i.name_skeleton FROM candidate_identity i"
            " JOIN candidates c ON c.id = i.candidate_id"
            " WHERE c.deleted_at IS NULL AND i.name_skeleton != ''"
        ).fetchall()
        choices = {r["candidate_id"]: r["name_skeleton"] for r in rows}
        best = process.extractOne(
            skeleton, choices, scorer=fuzz.token_sort_ratio, score_cutoff=NAME_SIMILAR_MIN
        )
        if best:
            return Match("possible", best[2], "similar_name")
    return Match("none")


# --- versions & diffs -------------------------------------------------------------------


def _labels(profile: dict) -> dict[str, set[str]]:
    def items(key: str, fields: tuple[str, ...]) -> set[str]:
        return {
            " · ".join(str(x.get(f) or "") for f in fields).strip(" ·")
            for x in profile.get(key, [])
        }

    return {
        "experiences": items("experiences", ("title", "employer", "start", "end")),
        "education": items("education", ("degree", "institution")),
        "skills": items("skills", ("name",)),
        "languages": items("languages", ("language", "level_as_written")),
        "certifications": items("certifications", ("name",)),
        "projects": items("projects", ("title",)),
    }


def diff_profiles(old: dict | None, new: dict) -> list[dict[str, str]]:
    if old is None:
        return []
    changes: list[dict[str, str]] = []
    for key in ("headline", "city", "country", "availability", "expected_salary"):
        if (old.get(key) or None) != (new.get(key) or None):
            changes.append(
                {
                    "field": key,
                    "change": "changed",
                    "before": old.get(key) or "",
                    "after": new.get(key) or "",
                }
            )
    lo, ln = _labels(old), _labels(new)
    for key in lo:
        for v in sorted(ln[key] - lo[key]):
            changes.append({"field": key, "change": "added", "after": v})
        for v in sorted(lo[key] - ln[key]):
            changes.append({"field": key, "change": "removed", "before": v})
    return changes


def corrections_between(old: Any, new: Any, path: str = "") -> list[Correction]:
    """Field-level edits a reviewer made (string leaves at the same path)."""
    out: list[Correction] = []
    if isinstance(old, dict) and isinstance(new, dict):
        for key in new:
            if key in (
                "span",
                "derived",
                "evidence",
                "duration_months",
                "start_ym",
                "end_ym",
                "seniority",
                "last_used_year",
                "model_confidence",
            ):
                continue
            out += corrections_between(old.get(key), new[key], f"{path}.{key}" if path else key)
    elif isinstance(old, list) and isinstance(new, list):
        for i, item in enumerate(new):
            out += corrections_between(old[i] if i < len(old) else None, item, f"{path}[{i}]")
    elif (isinstance(new, str) or isinstance(old, str)) and (old or None) != (new or None):
        out.append(Correction(path, old, new))
    return out


def recent_corrections(db: Database, limit: int = 12) -> list[Correction]:
    rows = db.query(
        "SELECT path, before_value, after_value FROM corrections ORDER BY created_at DESC LIMIT ?",
        (limit,),
    )
    return [Correction(r["path"], r["before_value"], r["after_value"]) for r in rows]


def _store_identity(conn: Any, candidate_id: str, identity: IdentityCapture) -> None:
    row = conn.execute(
        "SELECT * FROM candidate_identity WHERE candidate_id = ?", (candidate_id,)
    ).fetchone()
    merged = lambda col, new: sorted(set(json.loads(row[col]) if row else []) | set(new))  # noqa: E731
    protected = {**(json.loads(row["protected_json"]) if row else {}), **identity.protected}
    name = identity.name or (row["name"] if row else None)
    conn.execute(
        "INSERT INTO candidate_identity(candidate_id, name, name_skeleton, emails_json, phones_json,"
        " links_json, address, id_numbers_json, protected_json, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(candidate_id) DO UPDATE SET"
        " name=excluded.name, name_skeleton=excluded.name_skeleton, emails_json=excluded.emails_json,"
        " phones_json=excluded.phones_json, links_json=excluded.links_json, address=excluded.address,"
        " id_numbers_json=excluded.id_numbers_json, protected_json=excluded.protected_json,"
        " updated_at=excluded.updated_at",
        (
            candidate_id,
            name,
            name_skeleton(name) if name else "",
            json.dumps(merged("emails_json", identity.emails), ensure_ascii=False),
            json.dumps(merged("phones_json", identity.phones), ensure_ascii=False),
            json.dumps(merged("links_json", identity.links), ensure_ascii=False),
            identity.address or (row["address"] if row else None),
            json.dumps(merged("id_numbers_json", identity.id_numbers), ensure_ascii=False),
            json.dumps(protected, ensure_ascii=False),
            now(),
        ),
    )
    for kind, value in contact_keys(identity):
        conn.execute(
            "INSERT OR IGNORE INTO candidate_keys(candidate_id, kind, value) VALUES (?,?,?)",
            (candidate_id, kind, value),
        )


def _insert_version(
    conn: Any,
    candidate_id: str,
    document_id: str | None,
    profile: CandidateProfile,
    *,
    confidence: float,
    origin: str,
    language: str | None,
    evidence: tuple[int, int] = (0, 0),
    run: tuple[str | None, str | None, int | None] = (None, None, None),
) -> str:
    current = conn.execute(
        "SELECT v.profile_json, v.version FROM candidates c"
        " LEFT JOIN candidate_versions v ON v.id = c.current_version_id WHERE c.id = ?",
        (candidate_id,),
    ).fetchone()
    old = json.loads(current["profile_json"]) if current and current["profile_json"] else None
    last = conn.execute(
        "SELECT COALESCE(MAX(version), 0) AS v FROM candidate_versions WHERE candidate_id = ?",
        (candidate_id,),
    ).fetchone()["v"]
    data = profile.model_dump(mode="json")
    version_id = stable_id("cv", candidate_id, str(last + 1))
    conn.execute(
        "INSERT INTO candidate_versions(id, candidate_id, document_id, version, profile_json,"
        " confidence, evidence_total, evidence_found, origin, ai_run_id, model, prompt_version,"
        " diff_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            version_id,
            candidate_id,
            document_id,
            last + 1,
            json.dumps(data, ensure_ascii=False),
            confidence,
            evidence[0],
            evidence[1],
            origin,
            *run,
            json.dumps(diff_profiles(old, data), ensure_ascii=False),
        ),
    )
    conn.execute(
        "UPDATE candidates SET current_version_id = ?, headline = ?, city = ?, country = ?,"
        " primary_language = COALESCE(?, primary_language), experience_months = ?, confidence = ?,"
        " updated_at = ? WHERE id = ?",
        (
            version_id,
            profile.headline,
            profile.city,
            profile.country,
            language,
            profile.derived.total_experience_months,
            confidence,
            now(),
            candidate_id,
        ),
    )
    index_candidate(conn, candidate_id)  # same transaction: the index never lags
    return version_id


@dataclass
class SavedExtraction:
    candidate_id: str
    version_id: str
    match: Match
    review_ids: list[str]


def save_extraction(db: Database, document_id: str, outcome: ExtractionOutcome) -> SavedExtraction:
    with db.transaction() as conn:
        match = find_match(conn, outcome.identity)
        if match.kind == "same":
            candidate_id = match.candidate_id
        else:
            candidate_id = new_id()
            conn.execute("INSERT INTO candidates(id) VALUES (?)", (candidate_id,))
        _store_identity(conn, candidate_id, outcome.identity)
        version_id = _insert_version(
            conn,
            candidate_id,
            document_id,
            outcome.profile,
            confidence=outcome.confidence,
            origin="ai",
            language=outcome.language.primary,
            evidence=(outcome.evidence_total, outcome.evidence_found),
            run=(outcome.run_id, outcome.model, outcome.prompt_version),
        )
        conn.execute(
            "UPDATE documents SET candidate_id = ?, status = 'done', updated_at = ? WHERE id = ?",
            (candidate_id, now(), document_id),
        )
        reviews: list[str] = []
        if outcome.review_reasons:
            rid = new_id()
            conn.execute(
                "INSERT INTO review_items(id, kind, candidate_id, version_id, document_id, reasons_json)"
                " VALUES (?, 'extraction', ?, ?, ?, ?)",
                (rid, candidate_id, version_id, document_id, json.dumps(outcome.review_reasons)),
            )
            reviews.append(rid)
        if match.kind == "possible":
            rid = new_id()
            conn.execute(
                "INSERT INTO review_items(id, kind, candidate_id, document_id, other_candidate_id,"
                " reasons_json) VALUES (?, 'possible_duplicate', ?, ?, ?, ?)",
                (rid, candidate_id, document_id, match.candidate_id, json.dumps([match.reason])),
            )
            reviews.append(rid)
    return SavedExtraction(candidate_id, version_id, match, reviews)


def create_manual_candidate(
    db: Database, profile: CandidateProfile, identity: IdentityCapture, origin: str = "manual"
) -> SavedExtraction:
    """A candidate from a structured import (CSV/Excel). No AI involved, nothing to review
    except duplicates."""
    with db.transaction() as conn:
        match = find_match(conn, identity)
        if match.kind == "same":
            candidate_id = match.candidate_id
        else:
            candidate_id = new_id()
            conn.execute("INSERT INTO candidates(id) VALUES (?)", (candidate_id,))
        _store_identity(conn, candidate_id, identity)
        version_id = _insert_version(
            conn, candidate_id, None, profile, confidence=1.0, origin=origin, language=None
        )
        reviews = []
        if match.kind == "possible":
            rid = new_id()
            conn.execute(
                "INSERT INTO review_items(id, kind, candidate_id, other_candidate_id, reasons_json)"
                " VALUES (?, 'possible_duplicate', ?, ?, ?)",
                (rid, candidate_id, match.candidate_id, json.dumps([match.reason])),
            )
            reviews.append(rid)
    return SavedExtraction(candidate_id, version_id, match, reviews)


# --- review actions -----------------------------------------------------------------------


def save_reviewed_profile(
    db: Database, review_id: str, profile: CandidateProfile | None
) -> dict[str, Any]:
    """Approve an extraction review. When the reviewer edited the profile, the edit becomes a
    new version and every changed field is stored as a correction for later extractions."""
    item = db.query_one("SELECT * FROM review_items WHERE id = ?", (review_id,))
    if not item or item["kind"] != "extraction" or item["status"] != "open":
        raise LookupError("review item not found or not open")
    corrections: list[Correction] = []
    if profile is not None:
        # Dates or titles may have changed: metrics are recomputed by code, never trusted
        # from the client.
        enrich_experiences(profile.experiences)
        profile.derived = compute_metrics(profile.experiences)
        for s in profile.skills:
            s.last_used_year = skill_recency(s.name, profile.experiences)
    with db.transaction() as conn:
        version_id = item["version_id"]
        if profile is not None:
            old = json.loads(
                conn.execute(
                    "SELECT profile_json FROM candidate_versions WHERE id = ?", (version_id,)
                ).fetchone()["profile_json"]
            )
            corrections = corrections_between(old, profile.model_dump(mode="json"))
            if corrections:
                row = conn.execute(
                    "SELECT confidence FROM candidate_versions WHERE id = ?", (version_id,)
                ).fetchone()
                version_id = _insert_version(
                    conn,
                    item["candidate_id"],
                    item["document_id"],
                    profile,
                    confidence=max(row["confidence"], 0.99),  # a human checked it
                    origin="review",
                    language=None,
                )
                for c in corrections:
                    conn.execute(
                        "INSERT INTO corrections(id, version_id, path, before_value, after_value)"
                        " VALUES (?,?,?,?,?)",
                        (new_id(), version_id, c.path, c.before, c.after),
                    )
        conn.execute(
            "UPDATE review_items SET status = 'resolved', resolution = ?, resolved_at = ? WHERE id = ?",
            ("edited" if corrections else "approved", now(), review_id),
        )
    return {"version_id": version_id, "corrections": len(corrections)}


def resolve_duplicate(db: Database, review_id: str, action: str) -> dict[str, Any]:
    """`merge`: the review's candidate is folded into the other one (documents, versions,
    identity and keys move; the newer profile becomes current). `keep_separate`: closed."""
    item = db.query_one("SELECT * FROM review_items WHERE id = ?", (review_id,))
    if not item or item["kind"] != "possible_duplicate" or item["status"] != "open":
        raise LookupError("review item not found or not open")
    if action not in ("merge", "keep_separate"):
        raise ValueError("action must be merge or keep_separate")
    src, dst = item["candidate_id"], item["other_candidate_id"]
    with db.transaction() as conn:
        if action == "merge":
            ident = conn.execute(
                "SELECT * FROM candidate_identity WHERE candidate_id = ?", (src,)
            ).fetchone()
            if ident:
                _store_identity(
                    conn,
                    dst,
                    IdentityCapture(
                        name=None,
                        emails=json.loads(ident["emails_json"]),
                        phones=json.loads(ident["phones_json"]),
                        links=json.loads(ident["links_json"]),
                        address=ident["address"],
                        id_numbers=json.loads(ident["id_numbers_json"]),
                        protected=json.loads(ident["protected_json"]),
                    ),
                )
            offset = conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS v FROM candidate_versions WHERE candidate_id = ?",
                (dst,),
            ).fetchone()["v"]
            conn.execute(
                "UPDATE candidate_versions SET candidate_id = ?, version = version + ? WHERE candidate_id = ?",
                (dst, offset, src),
            )
            conn.execute("UPDATE documents SET candidate_id = ? WHERE candidate_id = ?", (dst, src))
            conn.execute(
                "UPDATE review_items SET candidate_id = ? WHERE candidate_id = ? AND id != ?",
                (dst, src, review_id),
            )
            latest = conn.execute(
                "SELECT id, profile_json, confidence FROM candidate_versions WHERE candidate_id = ?"
                " ORDER BY created_at DESC, version DESC LIMIT 1",
                (dst,),
            ).fetchone()
            profile = CandidateProfile.model_validate_json(latest["profile_json"])
            conn.execute(
                "UPDATE candidates SET current_version_id = ?, headline = ?, experience_months = ?,"
                " confidence = ?, updated_at = ? WHERE id = ?",
                (
                    latest["id"],
                    profile.headline,
                    profile.derived.total_experience_months,
                    latest["confidence"],
                    now(),
                    dst,
                ),
            )
            conn.execute("UPDATE candidates SET deleted_at = ? WHERE id = ?", (now(), src))
            # Tags and pool memberships follow the person.
            for table in ("candidate_tags", "pool_members"):
                conn.execute(
                    f"UPDATE OR IGNORE {table} SET candidate_id = ? WHERE candidate_id = ?",
                    (dst, src),
                )
                conn.execute(f"DELETE FROM {table} WHERE candidate_id = ?", (src,))
            remove_candidate(conn, src)
            index_candidate(conn, dst)
        conn.execute(
            "UPDATE review_items SET status = 'resolved', resolution = ?, resolved_at = ? WHERE id = ?",
            (action, now(), review_id),
        )
    return {"candidate_id": dst if action == "merge" else src}


def dismiss_review(db: Database, review_id: str) -> None:
    db.execute(
        "UPDATE review_items SET status = 'dismissed', resolved_at = ? WHERE id = ? AND status = 'open'",
        (now(), review_id),
    )
