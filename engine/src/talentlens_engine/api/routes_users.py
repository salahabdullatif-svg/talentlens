"""User accounts, roles and job assignments (M8, ADR-055)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import users
from ..security import secrets as sk
from ..state import EngineState
from .deps import engine

router = APIRouter()

Role = Literal["admin", "hr_manager", "recruiter", "hiring_manager"]


@router.get("/me")
def me(state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    user = state.current_user()
    return {
        "accounts": users.enabled(state.db),
        "user": user,
        "role": user["role"] if user else "admin",
        "jobs": users.assigned_jobs(state.db, user["id"]) if user else [],
    }


class ChangePassword(BaseModel):
    current: str = Field(min_length=1, max_length=1024)
    password: str = Field(min_length=1, max_length=1024)


@router.post("/me/password")
def change_my_password(body: ChangePassword, state: EngineState = Depends(engine)) -> dict:
    user = state.current_user()
    if user is None:
        raise users.UserError("Turn on user accounts first.")
    users.check_password(state.db, user["id"], body.current)
    users.set_password(state.db, state.vault, state.key, user["id"], body.password,
                       by_admin=False)  # fmt: skip
    return {"status": "changed"}


@router.get("/users")
def list_users(state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"enabled": users.enabled(state.db), "items": users.list_users(state.db)}


class EnableBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    display_name: str = Field(default="", max_length=64)
    password: str = Field(min_length=1, max_length=1024)


@router.post("/users/enable")
def enable_accounts(body: EnableBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """Single-user mode → user accounts. The caller becomes the first Admin and stays
    signed in; the remembered device key is forgotten (each session needs a sign-in)."""
    state.refuse_in_demo("User accounts")
    user = users.enable(state.db, state.vault, state.key, username=body.username,
                        display_name=body.display_name, password=body.password)  # fmt: skip
    state.secrets.delete(sk.DB_KEY)
    state.signed_in(user["id"], user["username"])
    return user


class CreateBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    display_name: str = Field(default="", max_length=64)
    role: Role
    password: str = Field(min_length=1, max_length=1024)


@router.post("/users")
def create_user(body: CreateBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return users.create(state.db, state.vault, state.key, username=body.username,
                        display_name=body.display_name, role=body.role,
                        password=body.password)  # fmt: skip


class UpdateBody(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    role: Role | None = None
    active: bool | None = None


@router.put("/users/{user_id}")
def update_user(user_id: str, body: UpdateBody,
                state: EngineState = Depends(engine)) -> dict[str, Any]:  # fmt: skip
    return users.update(state.db, state.vault, user_id, display_name=body.display_name,
                        role=body.role, active=body.active)  # fmt: skip


class ResetBody(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


@router.post("/users/{user_id}/password")
def reset_password(user_id: str, body: ResetBody, state: EngineState = Depends(engine)) -> dict:
    users.set_password(state.db, state.vault, state.key, user_id, body.password,
                       by_admin=True)  # fmt: skip
    return {"status": "changed"}


@router.get("/jobs/{job_id}/assignees")
def job_assignees(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": users.job_assignees(state.db, job_id)}


class AssigneesBody(BaseModel):
    user_ids: list[str] = Field(default_factory=list, max_length=200)


@router.put("/jobs/{job_id}/assignees")
def set_job_assignees(job_id: str, body: AssigneesBody,
                      state: EngineState = Depends(engine)) -> dict[str, Any]:  # fmt: skip
    return {"items": users.set_assignees(state.db, job_id, body.user_ids)}
