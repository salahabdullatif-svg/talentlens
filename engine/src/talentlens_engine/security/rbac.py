"""Role-based access control, enforced on every API route (Section 5, ADR-055).

Each route needs a level: `open` (no account: health, the vault), `any` (anyone signed in),
`recruiter`, `hr_manager` or `admin`. Hiring managers are view-only and only for the jobs
assigned to them: they reach a short list of read routes, each checked against the job,
match run, memo, kit or candidate it names. In single-user mode there are no accounts and
the one user is the Admin.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from fastapi import Request

from ..errors import Forbidden
from ..users import RANK, assigned_jobs

if TYPE_CHECKING:
    from ..state import EngineState

# (methods, route template regex, level). First match wins; otherwise `recruiter`.
_RULES: list[tuple[str, str, str]] = [
    ("*", r"^/health$", "open"),
    ("*", r"^/vault/", "open"),
    ("POST", r"^/backups/(verify|restore)$", "restore"),
    ("GET", r"^/settings$", "any"),
    ("GET", r"^/taxonomy$", "any"),
    ("GET", r"^/search/status$", "any"),
    ("*", r"^/me(/|$)", "any"),
    ("GET", r"^/users$", "hr_manager"),
    ("*", r"^/users(/|$)", "admin"),
    ("*", r"^/sync(/|$)", "admin"),
    ("*", r"^/backups$", "admin"),
    ("PUT", r"^/settings$", "admin"),
    ("*", r"^/secrets/", "admin"),
    ("*", r"^/sources(/|$)", "admin"),
    ("*", r"^/search/model$", "admin"),
    ("POST", r"^/search/model/install$", "admin"),
    ("POST", r"^/llm/test$", "admin"),
    ("POST", r"^/email/test$", "admin"),
    ("*", r"^/audit(/|\.|$)", "hr_manager"),
    ("*", r"^/fairness(/|$)", "hr_manager"),
    ("*", r"^/privacy/", "hr_manager"),
    ("*", r"^/candidates/\{candidate_id\}/(privacy|export\.zip)$", "hr_manager"),
    ("DELETE", r"^/candidates/\{candidate_id\}$", "hr_manager"),
    ("DELETE", r"^/documents/\{doc_id\}$", "hr_manager"),
    ("DELETE", r"^/jobs/\{job_id\}$", "hr_manager"),
    ("GET", r"^/llm/usage$", "hr_manager"),
    ("PUT", r"^/jobs/\{job_id\}/assignees$", "hr_manager"),
    ("POST", r"^/email/templates", "hr_manager"),
    ("PUT", r"^/email/templates", "hr_manager"),
    ("DELETE", r"^/email/templates", "hr_manager"),
]

# What a hiring manager may read, and which record each route must belong to.
_JOB_PAGES = "versions|runs|market|pipeline|decisions|heatmap|recommendations|memos|assignees"
_HM_READ: list[tuple[str, str]] = [
    (r"^/jobs$", "list"),
    (r"^/jobs/\{job_id\}$", "job"),
    (rf"^/jobs/\{{job_id\}}/({_JOB_PAGES}|description\.docx)$", "job"),
    (r"^/match-runs/\{run_id\}(/results|/shortlist\.xlsx)?$", "run"),
    (r"^/memos/\{memo_id\}(/memo\.pdf|/memo\.docx)?$", "memo"),
    (r"^/pairwise/\{pair_id\}$", "pair"),
    (r"^/kits/\{kit_id\}(/kit\.docx)?$", "kit"),
    (r"^/candidates/\{candidate_id\}(/card)?$", "candidate"),
    (r"^/documents/\{doc_id\}(/pages/\{page\}\.png)?$", "document"),
]

_COMPILED = [(m, re.compile(p), lvl) for m, p, lvl in _RULES]
_HM_COMPILED = [(re.compile(p), kind) for p, kind in _HM_READ]


def level(method: str, template: str) -> str:
    for m, rx, lvl in _COMPILED:
        if (m == "*" or m == method) and rx.search(template):
            return lvl
    return "recruiter"


def _candidate_visible(state: EngineState, candidate_id: str, jobs: list[str]) -> bool:
    if not jobs:
        return False
    marks = ",".join("?" * len(jobs))
    row = state.db.query_one(
        f"SELECT 1 AS ok FROM applications WHERE candidate_id = ? AND job_id IN ({marks})"
        f" UNION SELECT 1 FROM match_results r JOIN match_runs m ON m.id = r.run_id"
        f" WHERE r.candidate_id = ? AND m.job_id IN ({marks}) LIMIT 1",
        (candidate_id, *jobs, candidate_id, *jobs),
    )
    return row is not None


def _job_of(state: EngineState, table: str, key: str) -> str | None:
    row = state.db.query_one(f"SELECT job_id FROM {table} WHERE id = ?", (key,))
    return row["job_id"] if row else None


def hm_allowed(state: EngineState, user: dict[str, Any], template: str,
               params: dict[str, str]) -> bool:  # fmt: skip
    kind = next((k for rx, k in _HM_COMPILED if rx.search(template)), None)
    if kind is None:
        return False
    if kind == "list":
        return True  # the route filters the list
    jobs = assigned_jobs(state.db, user["id"])
    if kind == "job":
        return params.get("job_id") in jobs
    if kind in ("run", "memo", "pair", "kit"):
        table, key = {
            "run": ("match_runs", "run_id"),
            "memo": ("decision_memos", "memo_id"),
            "pair": ("pairwise_results", "pair_id"),
            "kit": ("interview_kits", "kit_id"),
        }[kind]
        return _job_of(state, table, params.get(key, "")) in jobs
    if kind == "candidate":
        return _candidate_visible(state, params.get("candidate_id", ""), jobs)
    if kind == "document":
        row = state.db.query_one(
            "SELECT candidate_id FROM documents WHERE id = ?", (params.get("doc_id", ""),)
        )
        return bool(row and row["candidate_id"]) and _candidate_visible(
            state, row["candidate_id"], jobs
        )
    return False


def authorize(request: Request) -> None:
    """FastAPI dependency added to every router."""
    state: EngineState = request.app.state.engine
    route = request.scope.get("route")
    template = getattr(route, "path", request.url.path)
    need = level(request.method, template)
    if need == "open":
        return
    if need == "restore":
        if not state.unlocked:
            return  # from the lock screen: the backup's password is the check
        need = "admin"
    user = state.current_user()
    if user is None:
        return  # single-user mode: the one user is the Admin
    role = user["role"]
    if need == "any":
        return
    if role == "hiring_manager":
        if request.method == "GET" and hm_allowed(state, user, template, request.path_params):
            return
        raise Forbidden("Your role does not allow this.")
    if RANK[role] < RANK[need]:
        raise Forbidden("Your role does not allow this.")
