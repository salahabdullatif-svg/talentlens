"""Append-only audit trail of security- and decision-relevant actions."""

from __future__ import annotations

import json
from typing import Any

from ulid import ULID

from .db.database import Database

LOCAL_USER = "local-admin"  # single-user mode (ADR-001)


def record(
    db: Database,
    action: str,
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    details: dict[str, Any] | None = None,
    actor: str = LOCAL_USER,
) -> None:
    db.execute(
        "INSERT INTO audit_log(id, actor, action, entity_type, entity_id, details_json) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (str(ULID()), actor, action, entity_type, entity_id, json.dumps(details or {})),
    )
