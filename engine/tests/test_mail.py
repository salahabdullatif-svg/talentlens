"""Email templates and the outbox (M5): drafts filled in locally, nothing sent without an
explicit approval, unfilled placeholders block sending, real SMTP to a local sink."""

from __future__ import annotations

import json

from evaluation.smtp_sink import SmtpSink
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.workflow import mail


def _candidate(state) -> tuple[str, str]:
    row = state.db.query_one(
        "SELECT candidate_id, name FROM candidate_identity WHERE name IS NOT NULL LIMIT 1"
    )
    state.db.execute(
        "UPDATE candidate_identity SET emails_json = ? WHERE candidate_id = ?",
        (json.dumps(["not-an-email", "lina.saab@example.test"]), row["candidate_id"]),
    )
    return row["candidate_id"], row["name"]


def _setup_mail(client, port: int) -> None:
    s = client.get("/settings").json()
    s["mail"] = {"company_name": "Cedar Analytics", "sender_name": "Rami Haddad",
                 "from_address": "jobs@cedar.example.test", "smtp_host": "127.0.0.1",
                 "smtp_port": port, "smtp_security": "none", "smtp_username": ""}  # fmt: skip
    assert client.put("/settings", json=s).status_code == 200


def test_templates_are_bilingual_editable_and_resettable(client, unlocked):
    items = client.get("/email/templates").json()["items"]
    kinds = {(t["kind"], t["language"]) for t in items if t["builtin"]}
    assert kinds == {(k, lang) for k in ("acknowledgment", "interview_invite", "regret")
                     for lang in ("ar", "en")}  # fmt: skip
    invite = next(t for t in items if t["kind"] == "interview_invite" and t["language"] == "ar")
    assert "interview_date" in invite["variables"]
    edited = client.put(f"/email/templates/{invite['id']}", json={
        "name": "دعوة", "subject": "دعوة — {{job_title}}", "body": "مرحباً {{candidate_name}}",
        "language": "en"}).json()  # fmt: skip
    assert edited["language"] == "ar" and edited["body"] == "مرحباً {{candidate_name}}"
    bad = client.put(f"/email/templates/{invite['id']}", json={
        "subject": "x", "body": "{{salary}}"})  # fmt: skip
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "unknown_placeholder"
    assert client.put(f"/email/templates/{invite['id']}",
                      json={"subject": "a\nBcc: x@y.z", "body": "b"}).status_code == 422  # fmt: skip
    reset = client.post(f"/email/templates/{invite['id']}/reset").json()
    assert reset["body"] == mail.BUILTIN[("interview_invite", "ar")]["body"]
    assert client.delete(f"/email/templates/{invite['id']}").status_code == 422
    custom = client.post("/email/templates", json={
        "name": "Offer call", "subject": "Next step — {{job_title}}",
        "body": "Dear {{candidate_name}}, can we talk?", "language": "en"}).json()  # fmt: skip
    assert custom["kind"] == "custom"
    assert client.delete(f"/email/templates/{custom['id']}").json() == {"ok": True}


def test_nothing_is_sent_without_explicit_approval(client, corpus):
    state, _ = corpus
    cid, name = _candidate(state)
    job_id = client.post("/jobs", json={"profile": SAMPLE_JOBS[1].model_dump()}).json()["id"]
    t = next(x for x in client.get("/email/templates").json()["items"]
             if x["kind"] == "interview_invite" and x["language"] == "en")  # fmt: skip
    d = client.post("/emails", json={"candidate_id": cid, "template_id": t["id"],
                                     "job_id": job_id}).json()  # fmt: skip
    assert d["status"] == "draft" and d["to_addr"] == "lina.saab@example.test"
    assert name in d["body"] and "Data Engineer" in d["subject"]
    # Company and sender are not set yet, nor the interview details.
    assert set(d["unresolved"]) == {"company", "interview_date", "interview_place", "sender_name"}

    with SmtpSink() as sink:
        # Not configured: refused before anything else happens.
        r = client.post(f"/emails/{d['id']}/send", json={"approved": True})
        assert r.status_code == 422 and r.json()["error"]["code"] == "unfilled_placeholders"
        _setup_mail(client, sink.port)
        d = client.post("/emails", json={"candidate_id": cid, "template_id": t["id"],
                                         "job_id": job_id, "values": {
                                             "interview_date": "Tuesday 5 January, 10:00"}}).json()  # fmt: skip
        assert d["unresolved"] == ["interview_place"]
        # No approval flag: refused, and nothing reaches the server.
        r = client.post(f"/emails/{d['id']}/send", json={})
        assert r.status_code == 422 and r.json()["error"]["code"] == "approval_required"
        r = client.post(f"/emails/{d['id']}/send", json={"approved": True})
        assert r.json()["error"]["code"] == "unfilled_placeholders"
        assert sink.messages == []
        body = d["body"].replace("{{interview_place}}", "our Beirut office")
        d = client.put(f"/emails/{d['id']}", json={"to_addr": d["to_addr"], "subject": d["subject"],
                                                    "body": body}).json()  # fmt: skip
        assert d["unresolved"] == []
        bad_to = client.put(f"/emails/{d['id']}", json={"to_addr": "x", "subject": d["subject"],
                                                         "body": body}).json()  # fmt: skip
        assert client.post(f"/emails/{bad_to['id']}/send", json={"approved": True}).json()[
            "error"]["code"] == "invalid_recipient"  # fmt: skip
        client.put(f"/emails/{d['id']}", json={"to_addr": "lina.saab@example.test",
                                               "subject": d["subject"], "body": body})  # fmt: skip
        sent = client.post(f"/emails/{d['id']}/send", json={"approved": True}).json()
        assert sent["status"] == "sent" and sent["approved_by"] == "local-admin"
        assert sent["approved_at"] and sent["sent_at"]
        assert len(sink.messages) == 1
        msg = sink.messages[0]
        assert msg["To"] == "lina.saab@example.test" and "Rami Haddad" in msg["From"]
        assert "our Beirut office" in msg.get_body(("plain",)).get_content()
        # A sent message cannot be edited or sent twice.
        assert client.post(f"/emails/{d['id']}/send", json={"approved": True}).json()[
            "error"]["code"] == "not_a_draft"  # fmt: skip

    # Arabic messages carry a right-to-left HTML part.
    ar = next(x for x in client.get("/email/templates").json()["items"]
              if x["kind"] == "regret" and x["language"] == "ar")  # fmt: skip
    r = client.post(
        "/emails", json={"candidate_id": cid, "template_id": ar["id"], "job_id": job_id}
    ).json()
    assert r["unresolved"] == [] and "24 شهراً" in r["body"]
    m = mail.build_message(r, state.settings().mail)
    assert 'dir="rtl"' in m.get_body(("html",)).get_content()
    # Approve and copy (sent from the recruiter's own mail program).
    copied = client.post(f"/emails/{r['id']}/copied", json={"approved": True}).json()
    assert copied["status"] == "copied" and copied["approved_at"]

    # The server is down: the message is marked failed and can be retried later.
    d2 = client.post(
        "/emails", json={"candidate_id": cid, "template_id": ar["id"], "job_id": job_id}
    ).json()
    failed = client.post(f"/emails/{d2['id']}/send", json={"approved": True})
    assert failed.status_code == 502 and failed.json()["error"]["code"] == "send_failed"
    assert client.get(f"/emails/{d2['id']}").json()["status"] == "failed"
    assert client.post(f"/emails/{d2['id']}/discard").json()["status"] == "discarded"

    out = client.get(f"/emails?candidate_id={cid}").json()["items"]
    assert {e["status"] for e in out} == {"draft", "sent", "copied"}
    kinds = [e["kind"] for e in client.get(f"/candidates/{cid}/timeline").json()["items"]]
    assert kinds.count("email") == 2
    actions = {r["action"] for r in state.db.query("SELECT action FROM audit_log")}
    assert {"email.sent", "email.copied", "email.failed"} <= actions


def test_smtp_password_goes_to_the_secret_store(client, unlocked):
    s = client.get("/settings").json()
    s["mail"].update({"smtp_host": "mail.example.test", "from_address": "a@b.test",
                      "smtp_username": "jobs"})  # fmt: skip
    client.put("/settings", json=s)
    assert client.get("/email/status").json() == {"ready": False, "missing": ["password"],
                                                  "password_set": False}  # fmt: skip
    client.put("/secrets/smtp", json={"password": "s3cret-pass"})
    assert client.get("/email/status").json()["ready"] is True
    assert "s3cret-pass" not in json.dumps(client.get("/settings").json())
    rows = unlocked.db.query("SELECT value_json FROM settings")
    assert not any("s3cret-pass" in r["value_json"] for r in rows)
    assert unlocked.secrets.get(mail.SMTP_PASSWORD) == "s3cret-pass"
    client.delete("/secrets/smtp")
    assert client.get("/email/status").json()["password_set"] is False
