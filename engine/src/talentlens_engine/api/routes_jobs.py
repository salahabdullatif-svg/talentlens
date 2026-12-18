"""Job Profile Studio (Section 3.5): jobs, versions, AI drafting and sample jobs."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from pydantic import BaseModel, Field

from .. import audit, users
from ..extraction.schema import CandidateProfile
from ..ingest.extract import ExtractionError
from ..ingest.sandbox import extract_isolated
from ..jobs import description, match, rescore, store
from ..jobs.ai_templates import AI_JOBS
from ..jobs.draft import PROMPT_NAME, PROMPT_VERSION, draft_profile
from ..jobs.profile import JobProfile, proxy_warnings
from ..jobs.samples import SAMPLE_JOBS
from ..state import EngineState
from .deps import engine
from .routes_library import NotFound
from .routes_sources import InvalidInput

router = APIRouter()

Origin = Literal["manual", "text", "file", "title", "clone", "sample"]


@router.get("/jobs")
def list_jobs(state: EngineState = Depends(engine)) -> dict[str, Any]:
    items = store.list_jobs(state.db)
    user = state.current_user()
    if user is not None and user["role"] == "hiring_manager":  # only their jobs (M8)
        mine = set(users.assigned_jobs(state.db, user["id"]))
        items = [j for j in items if j["id"] in mine]
    return {"items": items}


class CreateBody(BaseModel):
    profile: JobProfile
    origin: Origin = "manual"
    ai_run_id: str | None = None


@router.post("/jobs")
def create_job(body: CreateBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    job = store.create_job(state.db, body.profile, body.origin, body.ai_run_id)
    audit.record(
        state.db, "job.created", entity_type="job", entity_id=job["id"],
        details={"origin": body.origin, "criteria": len(body.profile.criteria)},
    )  # fmt: skip
    return job


@router.post("/jobs/samples")
def load_samples(
    set: Literal["sample", "ai"] = "sample", state: EngineState = Depends(engine)
) -> dict[str, Any]:
    """Add a built-in set of jobs, skipping any already loaded.

    ``sample`` is the five fictional sample jobs; ``ai`` is the AI and data templates.
    """
    state.require_unlocked()
    have = {
        r["title"]
        for r in state.db.query(
            "SELECT title FROM job_profiles WHERE origin = 'sample' AND deleted_at IS NULL"
        )
    }
    jobs = AI_JOBS if set == "ai" else SAMPLE_JOBS
    created = [store.create_job(state.db, p, "sample")["id"] for p in jobs if p.title not in have]
    if created:
        audit.record(state.db, "job.samples_loaded", details={"set": set, "created": len(created)})
    return {"created": created}


class WarningsBody(BaseModel):
    profile: JobProfile


@router.post("/jobs/warnings")
def warnings(body: WarningsBody) -> dict[str, Any]:
    """Proxy-bias warnings for a profile being edited (code only, nothing is stored)."""
    return {"warnings": [w.model_dump() for w in proxy_warnings(body.profile)]}


class DraftBody(BaseModel):
    text: str = Field(min_length=2, max_length=60_000)
    mode: Literal["text", "title"] = "text"
    language: Literal["ar", "en", "fr"] | None = None
    regenerate: bool = False


def _draft(state: EngineState, text: str, language: str | None, regenerate: bool) -> dict:
    state.require_unlocked()
    lang = language or state.settings().language
    draft = draft_profile(
        text,
        lang,
        state.llm(),
        state.prompts.get(PROMPT_NAME, PROMPT_VERSION),
        use_cache=not regenerate,
    )
    return {
        **draft.model_dump(),
        "warnings": [w.model_dump() for w in proxy_warnings(draft.profile)],
    }


@router.post("/jobs/draft")
def draft(body: DraftBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """Draft a profile with the AI from free text or a title. Nothing is saved: the
    recruiter reviews and edits it, then creates the job."""
    text = body.text.strip()
    if body.mode == "title":
        text = f"Job title only: {text}"
    return {**_draft(state, text, body.language, body.regenerate), "origin": body.mode}


@router.post("/jobs/draft/file")
async def draft_file(
    file: UploadFile = File(...),
    language: Literal["ar", "en", "fr"] | None = Form(None),
    state: EngineState = Depends(engine),
) -> dict[str, Any]:
    state.require_unlocked()
    data = await file.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise InvalidInput("The job description is larger than 20 MB.", code="file_too_large")
    try:
        doc = extract_isolated(data, file.filename or "", state.settings().tesseract_path)
    except ExtractionError as exc:
        raise InvalidInput(f"Cannot read this file: {exc}"[:300], code="unreadable_file") from exc
    text = doc.text.strip()
    if len(text) < 20:
        raise InvalidInput("No readable text was found in this file.", code="empty_file")
    return {**_draft(state, text, language, False), "origin": "file"}


@router.post("/jobs/from-candidate/{candidate_id}")
def from_candidate(candidate_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """ "Find more people like this one": a profile drafted in code from a candidate's
    structured profile (no AI, no personal attributes). Not saved until the recruiter
    creates the job."""
    state.require_unlocked()
    row = state.db.query_one(
        "SELECT v.profile_json FROM candidates c JOIN candidate_versions v"
        " ON v.id = c.current_version_id WHERE c.id = ? AND c.deleted_at IS NULL",
        (candidate_id,),
    )
    if not row:
        raise NotFound("Candidate not found.")
    profile = store.profile_from_candidate(
        CandidateProfile.model_validate_json(row["profile_json"])
    )
    return {
        "profile": profile.model_dump(),
        "warnings": [w.model_dump() for w in proxy_warnings(profile)],
        "ignored": [],
        "unmapped": [],
        "origin": "clone",
    }


@router.get("/jobs/{job_id}")
def get_job(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return store.get_job(state.db, job_id)


class UpdateBody(BaseModel):
    profile: JobProfile


@router.put("/jobs/{job_id}")
def update_job(job_id: str, body: UpdateBody, state: EngineState = Depends(engine)) -> dict:
    state.require_unlocked()
    job, changed = store.update_job(state.db, job_id, body.profile)
    if changed:
        audit.record(
            state.db, "job.updated", entity_type="job", entity_id=job_id,
            details={"version": job["version"]},
        )  # fmt: skip
        on_job_changed(state, job_id)
    return {**job, "changed": changed}


def on_job_changed(state: EngineState, job_id: str) -> None:
    """A new version re-runs the job's latest match in the background."""
    rescore.job_changed(state, job_id)


class StatusBody(BaseModel):
    status: Literal["draft", "open", "closed"]


@router.post("/jobs/{job_id}/status")
def set_status(job_id: str, body: StatusBody, state: EngineState = Depends(engine)) -> dict:
    return store.set_status(state.db, job_id, body.status)


@router.delete("/jobs/{job_id}")
def delete_job(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    store.get_job(state.db, job_id)
    store.delete_job(state.db, job_id)
    audit.record(state.db, "job.deleted", entity_type="job", entity_id=job_id)
    return {"deleted": True}


@router.get("/jobs/{job_id}/versions")
def job_versions(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    store.get_job(state.db, job_id)
    return {"items": store.versions(state.db, job_id)}


# --- matching (Section 3.6) ------------------------------------------------------------------


class MatchBody(BaseModel):
    deep: bool = True
    top_n: int = Field(default=match.DEFAULT_TOP_N, ge=1, le=match.MAX_TOP_N)
    pool_id: str | None = None
    regenerate: bool = False


@router.post("/jobs/{job_id}/match")
def start_match(job_id: str, body: MatchBody, state: EngineState = Depends(engine)) -> dict:
    """Stages 1–2 now; stage 3 (AI) in the background. Poll the run for progress."""
    state.require_unlocked()
    store.get_job(state.db, job_id)
    run_id = rescore.launch(
        state, job_id, deep=body.deep, top_n=body.top_n, pool_id=body.pool_id,
        regenerate=body.regenerate,
    )  # fmt: skip
    audit.record(
        state.db, "match.started", entity_type="job", entity_id=job_id,
        details={"run_id": run_id, "deep": body.deep, "top_n": body.top_n},
    )  # fmt: skip
    return match.get_run(state.db, run_id)


@router.get("/jobs/{job_id}/market")
def market(job_id: str, pool_id: str | None = None, state: EngineState = Depends(engine)) -> dict:
    job = store.get_job(state.db, job_id)
    return match.market_check(state.db, JobProfile.model_validate(job["profile"]), pool_id)


class MarketBody(BaseModel):
    profile: JobProfile
    pool_id: str | None = None


@router.post("/jobs/market")
def market_preview(body: MarketBody, state: EngineState = Depends(engine)) -> dict:
    """The market check for a profile being edited (nothing is stored)."""
    state.require_unlocked()
    return match.market_check(state.db, body.profile, body.pool_id)


@router.get("/jobs/{job_id}/runs")
def runs(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    store.get_job(state.db, job_id)
    return {"items": match.list_runs(state.db, job_id)}


@router.get("/match-runs/{run_id}")
def get_run(run_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return match.get_run(state.db, run_id)


@router.get("/match-runs/{run_id}/results")
def run_results(run_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    settings = state.settings()
    return {
        "run": match.get_run(state.db, run_id),
        "items": match.run_results(state.db, run_id, settings.blind_mode, settings.language),
    }


@router.post("/match-runs/{run_id}/cancel")
def cancel(run_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return match.cancel_run(state.db, run_id)


@router.get("/candidates/{candidate_id}/jobs")
def reverse(candidate_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """Reverse matching: the best open jobs for one candidate."""
    if not state.db.query_one(
        "SELECT 1 AS ok FROM candidates WHERE id = ? AND deleted_at IS NULL", (candidate_id,)
    ):
        raise NotFound("Candidate not found.")
    return {"items": match.jobs_for_candidate(state.db, candidate_id)}


# --- bilingual job description -----------------------------------------------------------------


@router.post("/jobs/{job_id}/description")
def make_description(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """Generate the Arabic + English advert for the current version and store it."""
    state.require_unlocked()
    job = store.get_job(state.db, job_id)
    desc, run_id = description.generate(
        JobProfile.model_validate(job["profile"]),
        state.llm(),
        state.prompts.get(description.PROMPT_NAME, description.PROMPT_VERSION),
    )
    state.db.execute(
        "UPDATE job_versions SET description_json = ? WHERE id = ?",
        (desc.model_dump_json(), job["current_version_id"]),
    )
    return {"description": desc.model_dump(), "ai_run_id": run_id}


@router.get("/jobs/{job_id}/description.docx")
def description_docx(job_id: str, state: EngineState = Depends(engine)) -> Response:
    job = store.get_job(state.db, job_id)
    if not job["description"]:
        raise NotFound("Generate the job description first.")
    data = description.to_docx(description.Description.model_validate(job["description"]))
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="job-description.docx"'},
    )
