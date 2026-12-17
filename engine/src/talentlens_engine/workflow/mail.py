"""Email templates (Arabic and English) and the outbox (Section 3.9).

A message is drafted from a template with the candidate's details filled in locally (no AI),
can be edited, and is sent only by an explicit approval on that message: the approval is
recorded with the message, and a message with unfilled placeholders cannot be approved. The
recruiter can also approve and copy it to their own mail program instead of sending it."""

from __future__ import annotations

import html
import json
import re
import smtplib
import ssl
from collections.abc import Callable
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Any

from .. import audit
from ..db.database import Database
from ..errors import EngineError
from ..jobs import store as jobs
from ..library.store import new_id
from ..security.secrets import SecretStore
from ..settings_store import AppSettings, MailSettings
from .pipeline import NotFound

KINDS = ("acknowledgment", "interview_invite", "regret", "custom")
LANGUAGES = ("ar", "en")
SMTP_PASSWORD = "smtp.password"
PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
VARIABLES = ("candidate_name", "job_title", "company", "sender_name", "interview_date",
             "interview_place", "retention_months")  # fmt: skip
_EMAIL = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+$")

BUILTIN: dict[tuple[str, str], dict[str, str]] = {
    ("acknowledgment", "en"): {
        "name": "Application received",
        "subject": "We received your application — {{job_title}}",
        "body": (
            "Dear {{candidate_name}},\n\n"
            "Thank you for applying for the {{job_title}} position at {{company}}. We have received "
            "your CV and will review it carefully. If your profile matches what we are looking for, "
            "we will contact you about the next step.\n\n"
            "Kind regards,\n{{sender_name}}\n{{company}}"
        ),
    },
    ("acknowledgment", "ar"): {
        "name": "تأكيد استلام الطلب",
        "subject": "استلمنا طلبك — {{job_title}}",
        "body": (
            "حضرة {{candidate_name}}،\n\n"
            "نشكرك على تقدّمك لوظيفة {{job_title}} لدى {{company}}. لقد استلمنا سيرتك الذاتية "
            "وسندرسها بعناية، وسنتواصل معك بشأن الخطوة التالية إذا كان ملفك مطابقاً لما نبحث عنه.\n\n"
            "مع أطيب التحيات،\n{{sender_name}}\n{{company}}"
        ),
    },
    ("interview_invite", "en"): {
        "name": "Interview invitation",
        "subject": "Interview invitation — {{job_title}}",
        "body": (
            "Dear {{candidate_name}},\n\n"
            "Thank you for your interest in the {{job_title}} position at {{company}}. We would like "
            "to invite you to an interview on {{interview_date}} at {{interview_place}}.\n\n"
            "Please reply to confirm that this time suits you, or suggest another. If you need any "
            "adjustment for the interview, let us know.\n\n"
            "Kind regards,\n{{sender_name}}\n{{company}}"
        ),
    },
    ("interview_invite", "ar"): {
        "name": "دعوة إلى مقابلة",
        "subject": "دعوة إلى مقابلة — {{job_title}}",
        "body": (
            "حضرة {{candidate_name}}،\n\n"
            "نشكرك على اهتمامك بوظيفة {{job_title}} لدى {{company}}، ويسعدنا دعوتك إلى مقابلة "
            "بتاريخ {{interview_date}} في {{interview_place}}.\n\n"
            "يُرجى الرد لتأكيد ملاءمة الموعد أو اقتراح موعد آخر، وإن احتجت إلى أي ترتيبات خاصة "
            "للمقابلة فأعلمنا بذلك.\n\n"
            "مع أطيب التحيات،\n{{sender_name}}\n{{company}}"
        ),
    },
    ("regret", "en"): {
        "name": "Regret",
        "subject": "Your application — {{job_title}}",
        "body": (
            "Dear {{candidate_name}},\n\n"
            "Thank you for your interest in the {{job_title}} position at {{company}} and for the "
            "time you gave us. After careful consideration, we will not be moving forward with your "
            "application for this role.\n\n"
            "With your agreement we keep your CV for {{retention_months}} months and may contact you "
            "about future openings; reply to this message if you would like us to delete it sooner.\n\n"
            "We wish you every success.\n{{sender_name}}\n{{company}}"
        ),
    },
    ("regret", "ar"): {
        "name": "اعتذار",
        "subject": "بخصوص طلبك — {{job_title}}",
        "body": (
            "حضرة {{candidate_name}}،\n\n"
            "نشكرك على اهتمامك بوظيفة {{job_title}} لدى {{company}} وعلى الوقت الذي منحتنا إياه. "
            "بعد دراسة متأنية، نأسف لإبلاغك بأننا لن نتابع طلبك لهذه الوظيفة.\n\n"
            "بموافقتك نحتفظ بسيرتك الذاتية لمدة {{retention_months}} شهراً وقد نتواصل معك بشأن "
            "فرص قادمة، ويمكنك الرد على هذه الرسالة إن أردت حذفها قبل ذلك.\n\n"
            "نتمنى لك كل التوفيق.\n{{sender_name}}\n{{company}}"
        ),
    },
}


class MailError(EngineError):
    status_code = 422
    code = "invalid_email"


class MailNotConfigured(EngineError):
    status_code = 409
    code = "mail_not_configured"


class SendFailed(EngineError):
    status_code = 502
    code = "send_failed"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# --- templates ------------------------------------------------------------------------------


def ensure_templates(db: Database) -> None:
    have = {(r["kind"], r["language"]) for r in db.query(
        "SELECT kind, language FROM email_templates WHERE builtin = 1")}  # fmt: skip
    for (kind, lang), t in BUILTIN.items():
        if (kind, lang) not in have:
            db.execute(
                "INSERT INTO email_templates (id, kind, language, name, subject, body, builtin)"
                " VALUES (?, ?, ?, ?, ?, ?, 1)",
                (new_id(), kind, lang, t["name"], t["subject"], t["body"]),
            )


def _template(db: Database, template_id: str) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM email_templates WHERE id = ?", (template_id,))
    if not row:
        raise NotFound("Template not found.")
    return dict(row)


def templates(db: Database) -> list[dict[str, Any]]:
    ensure_templates(db)
    order = {k: i for i, k in enumerate(KINDS)}
    rows = [dict(r) for r in db.query("SELECT * FROM email_templates")]
    for r in rows:
        r["builtin"] = bool(r["builtin"])
        r["variables"] = sorted(set(PLACEHOLDER.findall(r["subject"] + r["body"])))
    return sorted(rows, key=lambda r: (order[r["kind"]], r["language"], r["name"]))


def _check_template(subject: str, body: str) -> None:
    if "\n" in subject or "\r" in subject or not subject.strip():
        raise MailError("The subject must be one non-empty line.")
    if not body.strip():
        raise MailError("The message cannot be empty.")
    unknown = sorted(set(PLACEHOLDER.findall(subject + body)) - set(VARIABLES))
    if unknown:
        raise MailError("Unknown placeholders: " + ", ".join(unknown), code="unknown_placeholder")


def save_template(
    db: Database,
    *,
    name: str,
    subject: str,
    body: str,
    language: str,
    template_id: str | None = None,
) -> dict[str, Any]:
    if language not in LANGUAGES:
        raise MailError("Templates are in Arabic or English.")
    _check_template(subject, body)
    name = name.strip()[:120] or "Template"
    if template_id:
        t = _template(db, template_id)
        db.execute(
            "UPDATE email_templates SET name = ?, subject = ?, body = ?, language = ?,"
            " updated_at = ? WHERE id = ?",
            (name, subject.strip(), body, t["language"] if t["builtin"] else language, _now(),
             template_id),
        )  # fmt: skip
        tid = template_id
    else:
        tid = new_id()
        db.execute(
            "INSERT INTO email_templates (id, kind, language, name, subject, body)"
            " VALUES (?, 'custom', ?, ?, ?, ?)",
            (tid, language, name, subject.strip(), body),
        )
    return next(t for t in templates(db) if t["id"] == tid)


def reset_template(db: Database, template_id: str) -> dict[str, Any]:
    t = _template(db, template_id)
    if not t["builtin"]:
        raise MailError("Only built-in templates can be reset.")
    b = BUILTIN[(t["kind"], t["language"])]
    db.execute(
        "UPDATE email_templates SET name = ?, subject = ?, body = ?, updated_at = ? WHERE id = ?",
        (b["name"], b["subject"], b["body"], _now(), template_id),
    )
    return next(x for x in templates(db) if x["id"] == template_id)


def delete_template(db: Database, template_id: str) -> None:
    t = _template(db, template_id)
    if t["builtin"]:
        raise MailError("Built-in templates can be edited or reset, not deleted.")
    db.execute("DELETE FROM email_templates WHERE id = ?", (template_id,))


# --- drafts ---------------------------------------------------------------------------------


def render(text: str, values: dict[str, str]) -> str:
    """Fill the known placeholders that have a value; the rest stay visible as {{name}}."""

    def sub(m: re.Match) -> str:
        v = values.get(m.group(1), "")
        return v if v.strip() else m.group(0)

    return PLACEHOLDER.sub(sub, text)


def unresolved(subject: str, body: str) -> list[str]:
    return sorted(set(PLACEHOLDER.findall(subject + "\n" + body)))


def _view(row) -> dict[str, Any]:
    d = dict(row)
    d["unresolved"] = unresolved(d["subject"], d["body"])
    return d


def get(db: Database, email_id: str) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM emails WHERE id = ?", (email_id,))
    if not row:
        raise NotFound("Message not found.")
    return _view(row)


def draft(
    db: Database,
    settings: AppSettings,
    *,
    candidate_id: str,
    template_id: str,
    job_id: str | None = None,
    values: dict[str, str] | None = None,
) -> dict[str, Any]:
    t = _template(db, template_id)
    row = db.query_one(
        "SELECT i.name, i.emails_json FROM candidates c"
        " LEFT JOIN candidate_identity i ON i.candidate_id = c.id"
        " WHERE c.id = ? AND c.deleted_at IS NULL",
        (candidate_id,),
    )
    if not row:
        raise NotFound("Candidate not found.")
    emails = json.loads(row["emails_json"] or "[]")
    to_addr = next((e for e in emails if _EMAIL.match(e or "")), "")
    job_title = jobs.get_job(db, job_id)["title"] if job_id else ""
    m: MailSettings = settings.mail
    given = {k: str(v)[:300] for k, v in (values or {}).items() if k in VARIABLES}
    vals = {
        "candidate_name": row["name"] or "",
        "job_title": job_title,
        "company": m.company_name,
        "sender_name": m.sender_name,
        "retention_months": str(settings.retention_months),
        **given,
    }
    subject, body = render(t["subject"], vals), render(t["body"], vals)
    eid = new_id()
    db.execute(
        "INSERT INTO emails (id, candidate_id, job_id, template_id, kind, language, to_addr,"
        " subject, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (eid, candidate_id, job_id, template_id, t["kind"], t["language"], to_addr, subject, body),
    )
    return get(db, eid)


def _editable(db: Database, email_id: str) -> dict[str, Any]:
    e = get(db, email_id)
    if e["status"] not in ("draft", "failed"):
        raise MailError("This message was already sent or discarded.", code="not_a_draft")
    return e


def update_draft(db: Database, email_id: str, *, to_addr: str, subject: str, body: str) -> dict:
    _editable(db, email_id)
    if "\n" in subject or "\r" in subject:
        raise MailError("The subject must be one line.")
    db.execute(
        "UPDATE emails SET to_addr = ?, subject = ?, body = ?, status = 'draft', error = NULL"
        " WHERE id = ?",
        (to_addr.strip(), subject.strip(), body, email_id),
    )
    return get(db, email_id)


def discard(db: Database, email_id: str) -> dict[str, Any]:
    _editable(db, email_id)
    db.execute("UPDATE emails SET status = 'discarded' WHERE id = ?", (email_id,))
    return get(db, email_id)


def outbox(db: Database, candidate_id: str | None = None, limit: int = 200) -> list[dict]:
    where, params = "status != 'discarded'", []
    if candidate_id:
        where += " AND candidate_id = ?"
        params.append(candidate_id)
    return [_view(r) for r in db.query(
        f"SELECT * FROM emails WHERE {where} ORDER BY created_at DESC LIMIT ?",
        (*params, limit))]  # fmt: skip


# --- approval and sending -------------------------------------------------------------------


def _ready(e: dict[str, Any]) -> None:
    if not _EMAIL.match(e["to_addr"] or ""):
        raise MailError("The recipient address is missing or not valid.", code="invalid_recipient")
    if e["unresolved"]:
        raise MailError("Fill in: " + ", ".join(e["unresolved"]), code="unfilled_placeholders")


def build_message(e: dict[str, Any], m: MailSettings) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((m.sender_name or m.company_name, m.from_address))
    msg["To"] = e["to_addr"]
    msg["Subject"] = e["subject"]
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=m.from_address.split("@")[-1] or "talentlens.local")
    msg["Content-Language"] = e["language"]
    msg.set_content(e["body"])
    direction = "rtl" if e["language"] == "ar" else "ltr"
    paragraphs = "".join(
        f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in e["body"].split("\n\n")
    )
    msg.add_alternative(
        f'<html lang="{e["language"]}" dir="{direction}"><body dir="{direction}" '
        f'style="font-family:Tahoma,Arial,sans-serif;font-size:14px">{paragraphs}</body></html>',
        subtype="html",
    )
    return msg


Transport = Callable[[MailSettings, str, EmailMessage], None]


def smtp_transport(m: MailSettings, password: str, msg: EmailMessage) -> None:
    context = ssl.create_default_context()
    if m.smtp_security == "ssl":
        server: smtplib.SMTP = smtplib.SMTP_SSL(m.smtp_host, m.smtp_port, timeout=30,
                                                context=context)  # fmt: skip
    else:
        server = smtplib.SMTP(m.smtp_host, m.smtp_port, timeout=30)
    with server:
        if m.smtp_security == "starttls":
            server.starttls(context=context)
        if m.smtp_username:
            server.login(m.smtp_username, password)
        server.send_message(msg)


def configured(m: MailSettings, secrets: SecretStore) -> dict[str, Any]:
    missing = [k for k in ("smtp_host", "from_address") if not getattr(m, k).strip()]
    if m.smtp_username and not secrets.get(SMTP_PASSWORD):
        missing.append("password")
    return {"ready": not missing, "missing": missing,
            "password_set": bool(secrets.get(SMTP_PASSWORD))}  # fmt: skip


def approve_and_send(
    db: Database,
    email_id: str,
    settings: AppSettings,
    secrets: SecretStore,
    *,
    approved: bool,
    transport: Transport = smtp_transport,
) -> dict[str, Any]:
    """Send one message. `approved` must be the recruiter's explicit confirmation."""
    if approved is not True:
        raise MailError("Sending needs your explicit approval.", code="approval_required")
    e = _editable(db, email_id)
    _ready(e)
    m = settings.mail
    status = configured(m, secrets)
    if not status["ready"]:
        raise MailNotConfigured("Set up outgoing mail in Settings: " + ", ".join(status["missing"]))
    db.execute(
        "UPDATE emails SET status = 'sending', approved_by = 'local-admin', approved_at = ?"
        " WHERE id = ?",
        (_now(), email_id),
    )
    try:
        transport(m, secrets.get(SMTP_PASSWORD) or "", build_message(e, m))
    except Exception as exc:  # the server's message can name the host; keep it short
        reason = type(exc).__name__
        db.execute(
            "UPDATE emails SET status = 'failed', error = ? WHERE id = ?", (reason, email_id)
        )
        audit.record(db, "email.failed", entity_type="email", entity_id=email_id,
                     details={"error": reason})  # fmt: skip
        raise SendFailed(f"The mail server did not accept the message ({reason}).") from exc
    db.execute("UPDATE emails SET status = 'sent', sent_at = ? WHERE id = ?", (_now(), email_id))
    audit.record(db, "email.sent", entity_type="email", entity_id=email_id,
                 details={"kind": e["kind"], "candidate_id": e["candidate_id"]})  # fmt: skip
    return get(db, email_id)


def approve_and_copy(db: Database, email_id: str, *, approved: bool) -> dict[str, Any]:
    """The recruiter sends it from their own mail program; recorded as approved and copied."""
    if approved is not True:
        raise MailError("Copying needs your explicit approval.", code="approval_required")
    e = _editable(db, email_id)
    _ready(e)
    db.execute(
        "UPDATE emails SET status = 'copied', approved_by = 'local-admin', approved_at = ?,"
        " sent_at = ? WHERE id = ?",
        (_now(), _now(), email_id),
    )
    audit.record(db, "email.copied", entity_type="email", entity_id=email_id,
                 details={"kind": e["kind"], "candidate_id": e["candidate_id"]})  # fmt: skip
    return get(db, email_id)


def test_connection(m: MailSettings, secrets: SecretStore) -> None:
    """Connect and log in without sending anything."""
    status = configured(m, secrets)
    if not status["ready"]:
        raise MailNotConfigured("Set up outgoing mail in Settings: " + ", ".join(status["missing"]))
    context = ssl.create_default_context()
    try:
        if m.smtp_security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(m.smtp_host, m.smtp_port, timeout=15,
                                                    context=context)  # fmt: skip
        else:
            server = smtplib.SMTP(m.smtp_host, m.smtp_port, timeout=15)
        with server:
            if m.smtp_security == "starttls":
                server.starttls(context=context)
            if m.smtp_username:
                server.login(m.smtp_username, secrets.get(SMTP_PASSWORD) or "")
            server.noop()
    except Exception as exc:
        raise SendFailed(f"Could not connect to the mail server ({type(exc).__name__}).") from exc
