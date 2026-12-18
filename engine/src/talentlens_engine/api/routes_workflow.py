"""Hiring workflow (Section 3.9): pipeline board, decision log, notes, reminders, the
candidate timeline, dashboard health and talent re-discovery."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from .. import audit
from ..errors import LLMNotConfigured
from ..state import EngineState
from ..workflow import assistant, kit, mail, pipeline
from .deps import engine
from .routes_compare import DOCX, _cloud

router = APIRouter()


class AddBody(BaseModel):
    candidate_ids: list[str] = Field(min_length=1, max_length=500)
    source: str = "manual"
    reason: str = Field(default="", max_length=2000)


class MoveBody(BaseModel):
    stage: str
    reason: str = Field(default="", max_length=2000)
    before_id: str | None = None


class NoteBody(BaseModel):
    body: str = Field(max_length=10_000)
    job_id: str | None = None
    rating: int | None = None


class NoteEdit(BaseModel):
    body: str = Field(max_length=10_000)
    rating: int | None = None


class ReminderBody(BaseModel):
    due_at: str
    text: str = Field(max_length=500)
    job_id: str | None = None


class DoneBody(BaseModel):
    done: bool = True


def _blind(state: EngineState) -> bool:
    return state.settings().blind_mode


@router.get("/jobs/{job_id}/pipeline")
def board(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return pipeline.board(state.db, job_id, blind=_blind(state))


@router.post("/jobs/{job_id}/pipeline")
def add(job_id: str, body: AddBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return pipeline.add(state.db, job_id, body.candidate_ids, source=body.source,
                        reason=body.reason)  # fmt: skip


@router.post("/applications/{app_id}/move")
def move(app_id: str, body: MoveBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return pipeline.move(state.db, app_id, body.stage, body.reason, before_id=body.before_id)


@router.get("/jobs/{job_id}/decisions")
def job_decisions(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": pipeline.decision_log(state.db, job_id=job_id, blind=_blind(state))}


@router.get("/jobs/{job_id}/rediscovery")
def rediscovery(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return pipeline.rediscovery(state.db, job_id, blind=_blind(state))


@router.get("/candidates/{candidate_id}/applications")
def applications(candidate_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": pipeline.for_candidate(state.db, candidate_id)}


@router.get("/candidates/{candidate_id}/timeline")
def timeline(candidate_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": pipeline.timeline(state.db, candidate_id)}


@router.get("/candidates/{candidate_id}/notes")
def notes(candidate_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": pipeline.notes(state.db, candidate_id)}


@router.post("/candidates/{candidate_id}/notes")
def add_note(candidate_id: str, body: NoteBody, state: EngineState = Depends(engine)) -> dict:
    return pipeline.add_note(state.db, candidate_id, body.body, job_id=body.job_id,
                             rating=body.rating)  # fmt: skip


@router.put("/notes/{note_id}")
def edit_note(note_id: str, body: NoteEdit, state: EngineState = Depends(engine)) -> dict:
    return pipeline.update_note(state.db, note_id, body.body, body.rating)


@router.delete("/notes/{note_id}")
def delete_note(note_id: str, state: EngineState = Depends(engine)) -> dict[str, bool]:
    pipeline.delete_note(state.db, note_id)
    return {"ok": True}


@router.get("/reminders")
def reminders(open_only: bool = True, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": pipeline.reminders(state.db, open_only=open_only, blind=_blind(state))}


@router.get("/candidates/{candidate_id}/reminders")
def candidate_reminders(candidate_id: str, state: EngineState = Depends(engine)) -> dict:
    return {"items": pipeline.reminders(state.db, candidate_id=candidate_id)}


@router.post("/candidates/{candidate_id}/reminders")
def add_reminder(candidate_id: str, body: ReminderBody, state: EngineState = Depends(engine)):
    return pipeline.add_reminder(state.db, candidate_id, body.due_at, body.text,
                                 job_id=body.job_id)  # fmt: skip


@router.post("/reminders/{reminder_id}/done")
def done(reminder_id: str, body: DoneBody, state: EngineState = Depends(engine)) -> dict:
    return pipeline.complete_reminder(state.db, reminder_id, body.done)


@router.delete("/reminders/{reminder_id}")
def delete_reminder(reminder_id: str, state: EngineState = Depends(engine)) -> dict[str, bool]:
    pipeline.delete_reminder(state.db, reminder_id)
    return {"ok": True}


@router.get("/pipeline/health")
def health(state: EngineState = Depends(engine)) -> dict[str, Any]:
    return pipeline.health(state.db)


# --- interview kits and scorecards ------------------------------------------------------------


class KitBody(BaseModel):
    job_id: str
    regenerate: bool = False


class ScorecardBody(BaseModel):
    interviewer: str = Field(max_length=120)
    ratings: dict[str, dict[str, Any]] = Field(default_factory=dict)
    recommendation: str | None = None
    summary: str = Field(default="", max_length=4000)


@router.post("/candidates/{candidate_id}/kits")
def create_kit(candidate_id: str, body: KitBody, state: EngineState = Depends(engine)) -> dict:
    state.require_unlocked()
    _cloud(state, "the interview kit")
    return kit.create(
        state.db, state.llm(), state.prompts.get(kit.PROMPT_NAME, kit.PROMPT_VERSION),
        body.job_id, candidate_id, language=state.settings().language,
        use_cache=not body.regenerate,
    )  # fmt: skip


@router.get("/candidates/{candidate_id}/kits")
def kits(candidate_id: str, job_id: str | None = None, state: EngineState = Depends(engine)):
    return {"items": kit.for_candidate(state.db, candidate_id, job_id)}


@router.get("/kits/{kit_id}")
def get_kit(kit_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return kit.get(state.db, kit_id)


@router.get("/kits/{kit_id}/kit.docx")
def kit_docx(kit_id: str, state: EngineState = Depends(engine)) -> Response:
    k = kit.get(state.db, kit_id)
    blind = state.settings().blind_mode
    row = state.db.query_one(
        "SELECT name FROM candidate_identity WHERE candidate_id = ?", (k["candidate_id"],)
    )
    label = (row["name"] if row and not blind else None) or (
        "المرشح" if k["language"] == "ar" else "Candidate"
    )
    audit.record(state.db, "kit.exported", entity_type="kit", entity_id=kit_id)
    return Response(kit.to_docx(k, label), media_type=DOCX,
                    headers={"Content-Disposition": 'attachment; filename="interview-kit.docx"'})  # fmt: skip


@router.post("/kits/{kit_id}/scorecards")
def add_scorecard(kit_id: str, body: ScorecardBody, state: EngineState = Depends(engine)):
    return kit.save_scorecard(state.db, kit_id, interviewer=body.interviewer, ratings=body.ratings,
                              recommendation=body.recommendation, summary=body.summary)  # fmt: skip


@router.put("/kits/{kit_id}/scorecards/{scorecard_id}")
def edit_scorecard(kit_id: str, scorecard_id: str, body: ScorecardBody,
                   state: EngineState = Depends(engine)):  # fmt: skip
    return kit.save_scorecard(state.db, kit_id, interviewer=body.interviewer, ratings=body.ratings,
                              recommendation=body.recommendation, summary=body.summary,
                              scorecard_id=scorecard_id)  # fmt: skip


# --- email templates, drafts and sending ------------------------------------------------------


class TemplateBody(BaseModel):
    name: str = Field(default="", max_length=120)
    subject: str = Field(max_length=300)
    body: str = Field(max_length=20_000)
    language: str = "en"


class DraftBody(BaseModel):
    candidate_id: str
    template_id: str
    job_id: str | None = None
    values: dict[str, str] = Field(default_factory=dict)


class DraftEdit(BaseModel):
    to_addr: str = Field(max_length=254)
    subject: str = Field(max_length=300)
    body: str = Field(max_length=20_000)


class ApproveBody(BaseModel):
    approved: bool = False


class PasswordBody(BaseModel):
    password: str = Field(min_length=1, max_length=512)


@router.get("/email/templates")
def templates(state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": mail.templates(state.db), "variables": list(mail.VARIABLES)}


@router.post("/email/templates")
def new_template(body: TemplateBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return mail.save_template(state.db, name=body.name, subject=body.subject, body=body.body,
                              language=body.language)  # fmt: skip


@router.put("/email/templates/{template_id}")
def edit_template(template_id: str, body: TemplateBody, state: EngineState = Depends(engine)):
    return mail.save_template(state.db, name=body.name, subject=body.subject, body=body.body,
                              language=body.language, template_id=template_id)  # fmt: skip


@router.post("/email/templates/{template_id}/reset")
def reset_template(template_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return mail.reset_template(state.db, template_id)


@router.delete("/email/templates/{template_id}")
def delete_template(template_id: str, state: EngineState = Depends(engine)) -> dict[str, bool]:
    mail.delete_template(state.db, template_id)
    return {"ok": True}


@router.post("/emails")
def draft(body: DraftBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return mail.draft(state.db, state.settings(), candidate_id=body.candidate_id,
                      template_id=body.template_id, job_id=body.job_id, values=body.values)  # fmt: skip


@router.get("/emails")
def outbox(candidate_id: str | None = None, state: EngineState = Depends(engine)) -> dict:
    return {"items": mail.outbox(state.db, candidate_id)}


@router.get("/emails/{email_id}")
def get_email(email_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return mail.get(state.db, email_id)


@router.put("/emails/{email_id}")
def edit_email(email_id: str, body: DraftEdit, state: EngineState = Depends(engine)) -> dict:
    return mail.update_draft(state.db, email_id, to_addr=body.to_addr, subject=body.subject,
                             body=body.body)  # fmt: skip


@router.post("/emails/{email_id}/send")
def send(email_id: str, body: ApproveBody, state: EngineState = Depends(engine)) -> dict:
    state.require_unlocked()
    state.refuse_in_demo("Sending email")
    return mail.approve_and_send(state.db, email_id, state.settings(), state.secrets,
                                 approved=body.approved, transport=state.mail_transport)  # fmt: skip


@router.post("/emails/{email_id}/copied")
def copied(email_id: str, body: ApproveBody, state: EngineState = Depends(engine)) -> dict:
    return mail.approve_and_copy(state.db, email_id, approved=body.approved)


@router.post("/emails/{email_id}/discard")
def discard(email_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return mail.discard(state.db, email_id)


@router.get("/email/status")
def mail_status(state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    return mail.configured(state.settings().mail, state.secrets)


@router.put("/secrets/smtp")
def set_smtp_password(body: PasswordBody, state: EngineState = Depends(engine)) -> dict:
    state.require_unlocked()
    state.secrets.set(mail.SMTP_PASSWORD, body.password)
    audit.record(state.db, "secret.smtp_password.set")
    return mail.configured(state.settings().mail, state.secrets)


@router.delete("/secrets/smtp")
def delete_smtp_password(state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    state.secrets.delete(mail.SMTP_PASSWORD)
    audit.record(state.db, "secret.smtp_password.deleted")
    return mail.configured(state.settings().mail, state.secrets)


@router.post("/email/test")
def test_mail(state: EngineState = Depends(engine)) -> dict[str, bool]:
    state.require_unlocked()
    mail.test_connection(state.settings().mail, state.secrets)
    return {"ok": True}


# --- talent assistant ---------------------------------------------------------------------------


class AskBody(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    thread_id: str | None = None
    regenerate: bool = False


@router.post("/assistant/ask")
def ask(body: AskBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    settings = state.settings()
    llm = None
    if not settings.local_only:
        try:
            state.provider_factory()
            llm = state.llm()
        except LLMNotConfigured:
            llm = None
    msg = assistant.ask(
        state.db, llm, state.prompts.get(assistant.PROMPT_NAME, assistant.PROMPT_VERSION),
        body.question, language=settings.language, local_only=settings.local_only,
        thread_id=body.thread_id, use_cache=not body.regenerate,
    )  # fmt: skip
    return assistant.message(state.db, msg["id"], blind=settings.blind_mode)


@router.get("/assistant/threads")
def threads(state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": assistant.threads(state.db)}


@router.get("/assistant/threads/{thread_id}")
def thread(thread_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return {"items": assistant.thread(state.db, thread_id, blind=state.settings().blind_mode)}


@router.delete("/assistant/threads/{thread_id}")
def delete_thread(thread_id: str, state: EngineState = Depends(engine)) -> dict[str, bool]:
    assistant.delete_thread(state.db, thread_id)
    return {"ok": True}
