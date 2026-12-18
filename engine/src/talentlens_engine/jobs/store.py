"""Jobs and their immutable versions."""

from __future__ import annotations

import json
from typing import Any

from ..db.database import Database
from ..errors import EngineError
from ..extraction.schema import CandidateProfile
from ..library.store import new_id, now, stable_id
from ..search.query import Filters, LanguageReq
from ..taxonomy import load_taxonomy
from ..taxonomy.classify import CEFR_RANK, classify
from .profile import Criterion, JobProfile, proxy_warnings, rebalance


class JobNotFound(EngineError):
    status_code = 404
    code = "not_found"


def _row(db: Database, job_id: str) -> dict[str, Any]:
    row = db.query_one(
        "SELECT j.*, v.version, v.profile_json, v.warnings_json, v.created_at AS version_created_at,"
        " v.description_json FROM job_profiles j JOIN job_versions v ON v.id = j.current_version_id"
        " WHERE j.id = ? AND j.deleted_at IS NULL",
        (job_id,),
    )
    if not row:
        raise JobNotFound("Job not found.")
    row["profile"] = json.loads(row.pop("profile_json"))
    row["warnings"] = json.loads(row.pop("warnings_json"))
    desc = row.pop("description_json")
    row["description"] = json.loads(desc) if desc else None
    return row


def get_job(db: Database, job_id: str) -> dict[str, Any]:
    return _row(db, job_id)


def list_jobs(db: Database) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT j.id, j.title, j.status, j.origin, j.updated_at, v.version, v.warnings_json,"
        " (SELECT r.id FROM match_runs r WHERE r.job_id = j.id AND r.kind = 'rank' ORDER BY r.started_at DESC LIMIT 1)"
        " AS last_run_id"
        " FROM job_profiles j JOIN job_versions v ON v.id = j.current_version_id"
        " WHERE j.deleted_at IS NULL ORDER BY j.updated_at DESC"
    )
    for r in rows:
        r["warnings"] = len(json.loads(r.pop("warnings_json")))
    return rows


def create_job(
    db: Database, profile: JobProfile, origin: str, ai_run_id: str | None = None
) -> dict[str, Any]:
    job_id = new_id()
    vid = stable_id("jv", job_id, "1")
    warnings = [w.model_dump() for w in proxy_warnings(profile)]
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO job_profiles (id, title, origin, current_version_id) VALUES (?, ?, ?, ?)",
            (job_id, profile.title, origin, vid),
        )
        conn.execute(
            "INSERT INTO job_versions (id, job_id, version, profile_json, warnings_json, ai_run_id)"
            " VALUES (?, ?, 1, ?, ?, ?)",
            (vid, job_id, profile.model_dump_json(), json.dumps(warnings), ai_run_id),
        )
    return _row(db, job_id)


def update_job(db: Database, job_id: str, profile: JobProfile) -> tuple[dict[str, Any], bool]:
    """Store a new version if the profile changed. Returns (job, changed)."""
    current = _row(db, job_id)
    if JobProfile.model_validate(current["profile"]) == profile:
        return current, False
    vid = stable_id("jv", job_id, str(current["version"] + 1))
    warnings = [w.model_dump() for w in proxy_warnings(profile)]
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO job_versions (id, job_id, version, profile_json, warnings_json)"
            " VALUES (?, ?, ?, ?, ?)",
            (vid, job_id, current["version"] + 1, profile.model_dump_json(), json.dumps(warnings)),
        )
        conn.execute(
            "UPDATE job_profiles SET current_version_id = ?, title = ?, updated_at = ? WHERE id = ?",
            (vid, profile.title, now(), job_id),
        )
    return _row(db, job_id), True


def set_status(db: Database, job_id: str, status: str) -> dict[str, Any]:
    _row(db, job_id)
    db.execute(
        "UPDATE job_profiles SET status = ?, updated_at = ? WHERE id = ?", (status, now(), job_id)
    )
    return _row(db, job_id)


def delete_job(db: Database, job_id: str) -> None:
    db.execute(
        "UPDATE job_profiles SET deleted_at = ?, status = 'closed' WHERE id = ?", (now(), job_id)
    )


def versions(db: Database, job_id: str) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT id, version, profile_json, warnings_json, created_at FROM job_versions"
        " WHERE job_id = ? ORDER BY version DESC",
        (job_id,),
    )
    for r in rows:
        r["profile"] = json.loads(r.pop("profile_json"))
        r["warnings"] = json.loads(r.pop("warnings_json"))
    return rows


# --- "find more people like this" ------------------------------------------------------------


def profile_from_candidate(profile: CandidateProfile) -> JobProfile:
    """A job profile drafted by code from one candidate's structured profile: their role,
    most recent skills, experience level, languages and education. Nothing about the
    person (name, age, nationality …) is used; the recruiter reviews it before matching."""
    tax = load_taxonomy()
    cls = classify(profile, tax)
    crits: list[Criterion] = []
    weights: list[int] = []
    if cls.role:
        role = tax.roles[cls.role]
        crits.append(
            Criterion(
                id="role", kind="role", label=role["en"], must_have=False, weight=0,
                check=Filters(roles=[cls.role]),
            )
        )  # fmt: skip
        weights.append(25)
    years = round(cls.experience_months / 12 * 0.7)
    if years >= 1:
        crits.append(
            Criterion(
                id="experience", kind="experience", label=f"{years}+ years of relevant experience",
                must_have=True, weight=0, check=Filters(min_years=years),
            )
        )  # fmt: skip
        weights.append(20)
    recent = sorted(cls.skills.items(), key=lambda kv: -(kv[1] or 0))[:6]
    for sid, _year in recent:
        crits.append(
            Criterion(
                id=f"skill_{sid}"[:40], kind="skill", label=tax.skills[sid]["en"], weight=0,
                check=Filters(skills_all=[sid]),
            )
        )  # fmt: skip
        weights.append(8)
    for code, rank in list(cls.languages.items())[:3]:
        level = min(rank, CEFR_RANK["C1"])  # never "native": a proxy for origin
        if level <= 0:
            continue
        crits.append(
            Criterion(
                id=f"lang_{code}", kind="language", label=tax.languages[code]["en"], weight=0,
                check=Filters(languages=[LanguageReq(code=code, min_level=level)]),
            )
        )  # fmt: skip
        weights.append(5)
    if cls.education:
        crits.append(
            Criterion(
                id="education", kind="education", label="Relevant degree", weight=0,
                check=Filters(education_min=cls.education),
            )
        )  # fmt: skip
        weights.append(7)
    if not crits:
        crits.append(Criterion(id="fit", kind="other", label="Similar background", weight=0))
        weights.append(100)
    for c, w in zip(crits, rebalance(weights), strict=True):
        c.weight = w
    title = tax.roles[cls.role]["en"] if cls.role else (profile.headline or "Similar profile")
    return JobProfile(
        title=title,
        language="en",
        purpose="Find more people like this profile.",
        min_years=years or None,
        roles=[cls.role] if cls.role else [],
        criteria=crits,
    )
