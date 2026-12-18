"""Dashboard alerts (Section 7): what needs a person's attention, computed on request."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends

from .. import backup
from ..privacy import data
from ..privacy.maintenance import backup_dir
from ..state import EngineState
from .deps import engine

router = APIRouter()

SOON_DAYS = 30
BACKUP_STALE_H = 48


def collect(state: EngineState, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or datetime.now(UTC)
    db, s = state.db, state.settings()
    out: list[dict[str, Any]] = []

    due_now = data.due(db, s, now.date())["items"]
    if due_now:
        out.append({"kind": "retention_due", "severity": "info" if s.retention_auto else "warn",
                    "count": len(due_now), "link": "/privacy"})  # fmt: skip
    ids_now = {i["candidate_id"] for i in due_now}
    soon = [i for i in data.due(db, s, (now + timedelta(days=SOON_DAYS)).date())["items"]
            if i["candidate_id"] not in ids_now]  # fmt: skip
    if soon:
        out.append({"kind": "retention_soon", "severity": "info", "count": len(soon),
                    "days": SOON_DAYS, "link": "/privacy"})  # fmt: skip

    if not state.demo:
        dest = backup_dir(s, state.data_dir)
        items = backup.list_backups(dest) if dest.exists() else []
        last = datetime.fromisoformat(items[0]["created_at"]) if items else None
        if not s.backup_auto:
            out.append({"kind": "backup_off", "severity": "warn", "link": "/settings#backups"})
        elif last is None or now - last > timedelta(hours=BACKUP_STALE_H):
            out.append({"kind": "backup_stale", "severity": "warn",
                        "since": last.isoformat() if last else None,
                        "link": "/settings#backups"})  # fmt: skip

    failed = db.query_one(
        "SELECT count(*) AS n FROM documents WHERE status = 'failed' AND deleted_at IS NULL"
    )["n"]
    if failed:
        out.append({"kind": "documents_failed", "severity": "warn", "count": failed,
                    "link": "/review"})  # fmt: skip

    cap = s.llm.monthly_cap_usd
    if cap > 0 and not s.local_only:
        spent = state.llm().month_to_date_cost()
        if spent >= 0.8 * cap:
            out.append({"kind": "ai_budget", "severity": "warn" if spent < cap else "danger",
                        "percent": round(100 * spent / cap), "link": "/settings"})  # fmt: skip
    return out


@router.get("/alerts")
def alerts(state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": collect(state)}
