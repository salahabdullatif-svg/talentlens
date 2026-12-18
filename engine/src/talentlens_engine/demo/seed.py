"""Fill a fresh demo database with a synthetic talent pool (Section 11: Demo Mode).

Everything here is invented: names are combined at random from common first and family
names, employers and schools are fictional, and no contact details are created. Nothing is
scored by AI here: match results appear only when the user runs a match.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

from ..db.database import Database
from ..jobs import store as jobs
from ..jobs.samples import SAMPLE_JOBS
from ..library.store import new_id
from ..workflow import pipeline
from .synthetic import generate, load

DEMO_SIZE = 300
DEMO_SEED = 20261218

FIRST = {
    "ar": ["لينا", "كريم", "رنا", "سامي", "نور", "هادي", "مايا", "زياد", "ريم", "طارق", "سلمى",
           "باسل", "دانة", "يوسف", "جنى", "عمر", "ليال", "فادي", "هبة", "وسيم"],
    "en": ["Lina", "Karim", "Rana", "Sami", "Nour", "Hadi", "Maya", "Ziad", "Reem", "Tarek",
           "Salma", "Basel", "Dana", "Youssef", "Jana", "Omar", "Layal", "Fadi", "Hiba", "Wassim"],
    "fr": ["Léa", "Karim", "Inès", "Samir", "Nadia", "Hadi", "Maya", "Ziad", "Rim", "Tarek",
           "Selma", "Bassel", "Dana", "Youssef", "Yasmine", "Omar", "Layal", "Fadi", "Hiba", "Rami"],
}  # fmt: skip
LAST = {
    "ar": ["سعادة", "عون", "صالح", "حداد", "خوري", "نصر", "شمس", "عيسى", "فرح", "يونس", "الأمين",
           "بركات", "سليمان", "منصور", "زين"],
    "en": ["Saab", "Aoun", "Saleh", "Haddad", "Khoury", "Nasr", "Shams", "Issa", "Farah", "Younes",
           "Al-Amin", "Barakat", "Suleiman", "Mansour", "Zein"],
    "fr": ["Saab", "Aoun", "Saleh", "Haddad", "Khoury", "Nasr", "Chams", "Issa", "Farah", "Younès",
           "El-Amine", "Barakat", "Sleiman", "Mansour", "Zein"],
}  # fmt: skip

TAGS = [("Strong communicator", "emerald"), ("Relocation-ready", "sky"), ("Follow up", "amber")]
NOTES = [
    "Clear examples of month-end close ownership; ask about team size.",
    "Good portfolio. Check availability for an on-site interview.",
    "Referred by a former colleague. Wants a hybrid role.",
    "Strong technical answers in the screening call.",
    "Salary expectation may be above the band; confirm early.",
]
STAGE_PLAN = [("new", 6), ("screened", 4), ("shortlisted", 3), ("interview", 2), ("offer", 1)]


def _script(profile_json: str) -> str:
    """Pick the name language from the CV language so names read naturally."""
    if any("\u0600" <= ch <= "\u06ff" for ch in profile_json):
        return "ar"
    if any(ch in profile_json for ch in "éèàçô"):
        return "fr"
    return "en"


def seed(db: Database, n: int = DEMO_SIZE, rng_seed: int = DEMO_SEED,
         today: date | None = None) -> dict[str, Any]:  # fmt: skip
    """Load `n` synthetic candidates, the five sample jobs, a hiring pipeline with notes and
    reminders, tags and a pool. Returns counts."""
    rng = random.Random(rng_seed)
    today = today or date.today()
    records = generate(n, seed=rng_seed)
    named = []
    used: set[str] = set()
    for profile, _, truth in records:
        lang = _script(profile.model_dump_json())
        while True:
            name = f"{rng.choice(FIRST[lang])} {rng.choice(LAST[lang])}"
            if name not in used or len(used) > 250:
                break
        used.add(name)
        named.append((profile, name, truth))
    ids = load(db, named)
    with db.transaction() as conn:
        for cid in ids:
            conn.execute(
                "UPDATE candidates SET consent_status = ?, consent_at = ? WHERE id = ?",
                (rng.choice(["given", "given", "given", "unknown"]), today.isoformat(), cid),
            )

    job_ids = [jobs.create_job(db, p, origin="sample")["id"] for p in SAMPLE_JOBS]
    by_role: dict[str, list[str]] = {}
    for cid, (_, _, truth) in zip(ids, named, strict=True):
        by_role.setdefault(truth.roles[0], []).append(cid)

    applications = notes = reminders = 0
    for job_id, profile in zip(job_ids, SAMPLE_JOBS, strict=True):
        roles = profile.roles
        pool = [c for r in roles for c in by_role.get(r, [])] or ids
        rng.shuffle(pool)
        wanted = sum(k for _, k in STAGE_PLAN)
        chosen = pool[:wanted]
        if not chosen:
            continue
        pipeline.add(db, job_id, chosen, source="search", reason="Demo: from a skills search")
        board = db.query("SELECT id, candidate_id FROM applications WHERE job_id = ?", (job_id,))
        apps = {r["candidate_id"]: r["id"] for r in board}
        at = 0
        for stage, k in STAGE_PLAN:
            for cid in chosen[at : at + k]:
                if stage != "new":
                    pipeline.move(db, apps[cid], stage, "Demo: meets the must-have criteria")
            at += k
        applications += len(chosen)
        for cid in chosen[:3]:
            pipeline.add_note(db, cid, rng.choice(NOTES), job_id=job_id, rating=rng.randint(2, 4))
            notes += 1
        due = (today + timedelta(days=rng.randint(1, 5))).isoformat()
        pipeline.add_reminder(
            db, chosen[0], due, "Call back about the interview slot", job_id=job_id
        )
        reminders += 1

    with db.transaction() as conn:
        for name, color in TAGS:
            tid = new_id()
            conn.execute("INSERT INTO tags (id, name, color) VALUES (?, ?, ?)", (tid, name, color))
            for cid in rng.sample(ids, k=min(len(ids), 25)):
                conn.execute("INSERT INTO candidate_tags (candidate_id, tag_id) VALUES (?, ?)",
                             (cid, tid))  # fmt: skip
        pid = new_id()
        conn.execute("INSERT INTO pools (id, name, description) VALUES (?, ?, ?)",
                     (pid, "Gulf-ready finance talent", "Demo pool"))  # fmt: skip
        finance = [
            c for r in ("finance_manager", "accountant", "auditor") for c in by_role.get(r, [])
        ]
        for cid in finance[:30]:
            conn.execute(
                "INSERT INTO pool_members (pool_id, candidate_id) VALUES (?, ?)", (pid, cid)
            )
    return {"candidates": len(ids), "jobs": len(job_ids), "applications": applications,
            "notes": notes, "reminders": reminders, "tags": len(TAGS), "pools": 1}  # fmt: skip
