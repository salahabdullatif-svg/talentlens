"""Conversational talent assistant (Section 3.10): answers grounded only in the local
database, with citations to candidate and job records.

Retrieval is code: the question is read with the local search rules (roles, skills, years,
places…), jobs it names are found by title or role, and the records are built from the index,
the latest match results (with verified quotes), gap counts and pool statistics. The model sees
de-identified records labelled C1…, J1…, S1… and must cite them; code checks every citation
and every quote against the records it was given. Questions about protected attributes, with no
link to hiring, or with nothing found are refused locally without calling the model."""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from .. import audit
from ..db.database import Database
from ..extraction.identity import deidentify
from ..jobs import insights
from ..jobs.match import retrieve
from ..jobs.profile import JobProfile
from ..library.store import new_id
from ..llm.provider import ModelTier
from ..privacy.redact import Sanitizer
from ..search.engine import SearchContext, search
from ..search.nl import interpret_rules
from ..taxonomy import load_taxonomy
from ..text.arabic import normalize_arabic
from . import pipeline

PROMPT_NAME = "rag_assistant"
PROMPT_VERSION = 1
MAX_CANDIDATES = 8
MAX_JOBS = 3
_LANGUAGE_NAME = {"ar": "Arabic (Modern Standard)", "en": "English", "fr": "French"}
_MARKER = re.compile(r"\[([CJS])(\d{1,2})\]")
_CEFR = {1: "A1", 2: "A2", 3: "B1", 4: "B2", 5: "C1", 6: "C2", 7: "native"}

# Words that tie a question to hiring data (Arabic forms are normalized first).
_HR_WORDS = re.compile(
    r"\b(candidates?|applicants?|cvs?|resumes?|profiles?|hire|hiring|recruit\w*|jobs?|roles?|"
    r"positions?|vacanc\w*|openings?|skills?|experience|years|pipeline|interview\w*|shortlist\w*|"
    r"best|top|strongest|gaps?|talent|pool|team|staff|employees?|engineers?|managers?|"
    r"accountants?|developers?|analysts?|qualified|match\w*|score\w*|ranking|ranked|"
    r"مرشح\w*|متقدم\w*|سير\w*|سيره|وظيف\w*|وظائف|مهار\w*|خبر\w*|توظيف|مقابل\w*|فجو\w*|"
    r"افضل|اقوى|مواهب|فريق|موظف\w*|مهندس\w*|مدير\w*|محاسب\w*|مطور\w*|محلل\w*|مطابق\w*|نتيج\w*)\b",
    re.IGNORECASE,
)
_AGGREGATE = re.compile(
    r"\b(most common|how many|common|distribution|average|share|percentage|gaps?|trend|"
    r"الاكثر|الأكثر|كم عدد|كم|شائع\w*|توزيع|متوسط|نسب\w*|فجو\w*|اتجاه)\b",
    re.IGNORECASE,
)


class Citation(BaseModel):
    record: str = Field(max_length=8)
    quote: str = Field(default="", max_length=400)


class AssistantOutput(BaseModel):
    answer: str = Field(max_length=6000)
    citations: list[Citation] = Field(default_factory=list, max_length=30)
    refused: bool = False
    refusal: Literal["", "outside_data", "not_enough_data", "protected_attribute"] = ""
    confidence: float = 0.5


# --- retrieval ------------------------------------------------------------------------------


def _norm(text: str) -> str:
    return normalize_arabic(text or "").lower()


def find_jobs(db: Database, question: str, role_ids: list[str]) -> list[dict[str, Any]]:
    """Jobs named in the question (title words) or sharing a role with it."""
    q = _norm(question)
    words = set(re.findall(r"\w{3,}", q))
    found = []
    for j in db.query(
        "SELECT j.id, j.title, j.status, v.profile_json FROM job_profiles j"
        " JOIN job_versions v ON v.id = j.current_version_id WHERE j.deleted_at IS NULL"
        " ORDER BY j.status = 'open' DESC, j.updated_at DESC"
    ):
        title = _norm(j["title"])
        title_words = set(re.findall(r"\w{3,}", title))
        profile = JobProfile.model_validate_json(j["profile_json"])
        hit = title in q or (title_words and title_words <= words)
        # "engineering" finds "Data Engineer"; "محاسبين" finds "محاسب أول".
        partial = any(
            qw.startswith(tw) or tw.startswith(qw)
            for tw in title_words if len(tw) >= 4 for qw in words if len(qw) >= 4
        )  # fmt: skip
        role = bool(set(profile.roles) & set(role_ids))
        if hit or role or partial:
            found.append({**dict(j), "profile": profile,
                          "strength": 2 if hit else 1 if role else 0})  # fmt: skip
    found.sort(key=lambda x: -x["strength"])
    exact = [f for f in found if f["strength"] == 2]
    return (exact or found)[:MAX_JOBS]


def _cand_line(row, cls: dict[str, Any], tax, lang: str) -> str:
    label = "ar" if lang == "ar" else "en"
    role = tax.roles.get(cls.get("role") or "", {}).get(label) or row["headline"] or "—"
    skills = [tax.skills[s][label] for s in list(cls.get("skills", {}))[:10] if s in tax.skills]
    langs = [f"{c} {_CEFR.get(v, '')}".strip() for c, v in cls.get("languages", {}).items()]
    country = tax.countries.get(cls.get("current_country") or "", {}).get(label, "")
    years = round((row["experience_months"] or 0) / 12, 1)
    return (f"role: {role}; experience: {years} years; country: {country or '—'}; "
            f"skills: {', '.join(skills) or '—'}; languages: {', '.join(langs) or '—'}")  # fmt: skip


def _candidate_rows(db: Database, ids: list[str]) -> dict[str, Any]:
    rows = db.query(
        "SELECT f.candidate_id, f.experience_months, c.headline, k.classification_json, i.name"
        " FROM candidate_facets f JOIN candidates c ON c.id = f.candidate_id"
        " JOIN candidate_classification k ON k.rid = f.rid"
        " LEFT JOIN candidate_identity i ON i.candidate_id = f.candidate_id"
        " WHERE f.candidate_id IN (SELECT value FROM json_each(?)) AND c.deleted_at IS NULL",
        (json.dumps(ids),),
    )
    return {r["candidate_id"]: r for r in rows}


class Records:
    """The labelled records shown to the model, and what each label stands for locally."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []
        self.by_cand: dict[str, str] = {}
        self.names: list[str] = []

    def candidate(self, cid: str, name: str | None, text: str) -> str:
        if cid in self.by_cand:
            label = self.by_cand[cid]
            next(i for i in self.items if i["label"] == label)["text"] += "\n  " + text
            return label
        label = f"C{sum(1 for i in self.items if i['kind'] == 'candidate') + 1}"
        self.by_cand[cid] = label
        if name:
            self.names.append(name)
        self.items.append({"label": label, "kind": "candidate", "candidate_id": cid, "text": text})
        return label

    def add(self, kind: str, prefix: str, text: str, **ref: Any) -> str:
        label = f"{prefix}{sum(1 for i in self.items if i['kind'] == kind) + 1}"
        self.items.append({"label": label, "kind": kind, "text": text, **ref})
        return label

    def block(self) -> str:
        return "\n\n".join(f"[{i['label']}] {i['text']}" for i in self.items)


def _job_records(db: Database, rec: Records, job: dict[str, Any], tax, lang: str) -> None:
    profile: JobProfile = job["profile"]
    crit = "; ".join(f"{c.label} ({c.weight}%{', must-have' if c.must_have else ''})"
                     for c in profile.criteria)  # fmt: skip
    counts = pipeline.board(db, job["id"], blind=True)["columns"]
    pipe = ", ".join(f"{s}: {len(v)}" for s, v in counts.items() if v) or "empty"
    jl = rec.add("job", "J", f"Job \"{job['title']}\" ({job['status']}). Criteria: {crit}. "
                 f"Pipeline: {pipe}.", job_id=job["id"])  # fmt: skip
    run = db.query_one(
        "SELECT id FROM match_runs WHERE job_id = ? AND kind = 'rank' ORDER BY started_at DESC LIMIT 1",
        (job["id"],),
    )
    results = []
    if run:
        results = db.query(
            "SELECT candidate_id, score, tier, result_json FROM match_results WHERE run_id = ?"
            " AND status = 'done' ORDER BY score DESC LIMIT ?",
            (run["id"], MAX_CANDIDATES),
        )
    rows = _candidate_rows(db, [r["candidate_id"] for r in results])
    labels = {c.id: c.label for c in profile.criteria}
    for r in results:
        row = rows.get(r["candidate_id"])
        if not row:
            continue
        res = json.loads(r["result_json"])
        quotes = []
        for cid, s in sorted(res["criteria"].items(), key=lambda kv: -kv[1]["score"])[:3]:
            q = next((e["quote"] for e in s.get("evidence", []) if e.get("verified")), "")
            quotes.append(f"{labels.get(cid, cid)} {s['score']}/4" + (f' "{q}"' if q else ""))
        gaps = ", ".join(labels.get(g, g) for g in res.get("gaps", [])) or "none"
        rec.candidate(
            r["candidate_id"], row["name"],
            f"Candidate · {_cand_line(row, json.loads(row['classification_json']), tax, lang)}\n"
            f"  AI match for [{jl}]: score {r['score']}, tier {r['tier']}; evidence: "
            f"{'; '.join(quotes)}; gaps: {gaps}. Summary: {res.get('recommendation', '')}",
        )  # fmt: skip
    if not results:
        # No AI evaluation yet: the code ranking (knock-outs and structured fit).
        _, passed, short = retrieve(SearchContext(db=db, blind=True), profile, MAX_CANDIDATES)
        rows = _candidate_rows(db, [s["candidate_id"] for s in short])
        for s in short:
            row = rows.get(s["candidate_id"])
            if row:
                rec.candidate(
                    s["candidate_id"], row["name"],
                    f"Candidate · {_cand_line(row, json.loads(row['classification_json']), tax, lang)}\n"
                    f"  Code ranking for [{jl}] (not evaluated by AI): rank {s['retrieval_rank']} of "
                    f"{passed} who pass the must-haves, structured fit {s['prescore']}/100.",
                )  # fmt: skip
    hm = insights.gap_heatmap(db, job["id"])
    cells = "; ".join(
        f"{c['label']}: {c['meet']} of {c['of']} ({c['source']})" for c in hm["cells"] if c["meet"] is not None
    )  # fmt: skip
    rec.add("stat", "S", f"Coverage of [{jl}] criteria in the archive: {cells}.", job_id=job["id"])


def _gap_stats(db: Database, rec: Records, jobs: list[dict[str, Any]]) -> None:
    counts: Counter[str] = Counter()
    evaluated = 0
    titles = []
    for j in jobs:
        labels = {c.id: c.label for c in j["profile"].criteria}
        run = db.query_one(
            "SELECT id FROM match_runs WHERE job_id = ? AND kind = 'rank' ORDER BY started_at DESC"
            " LIMIT 1",
            (j["id"],),
        )
        if not run:
            continue
        titles.append(j["title"])
        for r in db.query(
            "SELECT result_json FROM match_results WHERE run_id = ? AND status = 'done'",
            (run["id"],),
        ):
            evaluated += 1
            for g in json.loads(r["result_json"]).get("gaps", []):
                counts[labels.get(g, g)] += 1
    if evaluated:
        top = ", ".join(f"{k}: {v} of {evaluated}" for k, v in counts.most_common(8)) or "none"
        rec.add("stat", "S", f"Most frequent gaps among {evaluated} AI-evaluated applicants for "
                f"{', '.join(titles)}: {top}.")  # fmt: skip


def _pool_stats(db: Database, rec: Records, lang: str) -> None:
    a = insights.pool_analytics(db, None, lang=lang)
    skills = ", ".join(f"{s['label']} {s['count']}" for s in a["skills"][:10])
    exp = ", ".join(
        f"{b['from']}-{b['to']} years: {b['count']}" if b["to"] is not None
        else f"{b['from']}+ years: {b['count']}" for b in a["experience"]
    )  # fmt: skip
    rec.add("stat", "S", f"Whole archive: {a['total']} active candidates. Most common skills: "
            f"{skills}. Experience bands: {exp}.")  # fmt: skip


def gather(db: Database, question: str, *, lang: str, today: date | None = None) -> dict[str, Any]:
    tax = load_taxonomy()
    interp = interpret_rules(question, tax)
    roles = list(interp.query.filters.roles)
    rec = Records()
    out: dict[str, Any] = {"records": rec, "ignored": interp.ignored, "jobs": []}
    # A candidate named in the question.
    q = _norm(question)
    for r in db.query("SELECT candidate_id, name FROM candidate_identity WHERE name IS NOT NULL"):
        n = _norm(r["name"])
        if len(n) >= 6 and n in q:
            row = _candidate_rows(db, [r["candidate_id"]]).get(r["candidate_id"])
            if row:
                rec.candidate(r["candidate_id"], r["name"], "Candidate named in the question · "
                              + _cand_line(row, json.loads(row["classification_json"]), tax, lang))  # fmt: skip
    named = bool(rec.by_cand)
    jobs = find_jobs(db, question, roles)
    out["jobs"] = [j["id"] for j in jobs]
    for j in jobs:
        _job_records(db, rec, j, tax, lang)
    aggregate = bool(_AGGREGATE.search(question) or _AGGREGATE.search(q))
    if aggregate:
        _gap_stats(db, rec, jobs)
        _pool_stats(db, rec, lang)
    has_filters = bool(interp.chips)
    if has_filters or not jobs:
        query = interp.query.model_copy(update={"limit": MAX_CANDIDATES})
        if not has_filters and interp.remainder.strip():
            query = query.model_copy(update={"text": " OR ".join(
                w for w in re.findall(r"\w{3,}", interp.remainder) if not _HR_WORDS.fullmatch(w)
            )})  # fmt: skip
        if has_filters or query.text:
            res = search(SearchContext(db=db, blind=True, today=today), query)
            out["search_total"] = res["total"]
            rows = _candidate_rows(db, [it["id"] for it in res["items"]])
            for it in res["items"]:
                row = rows.get(it["id"])
                if row:
                    rec.candidate(it["id"], row["name"], "Candidate found by search · " + _cand_line(
                        row, json.loads(row["classification_json"]), tax, lang))  # fmt: skip
            if has_filters:
                chips = ", ".join(f"{c.kind}={c.source}" for c in interp.chips)
                rec.add("stat", "S", f"Search for ({chips}): {res['total']} candidates match in the"
                        " archive; the best ones are listed as candidate records.")  # fmt: skip
    # A place alone ("the capital of France") does not make a question about hiring.
    hr_chips = any(c.kind not in ("country", "region", "place") for c in interp.chips)
    out["in_scope"] = bool(_HR_WORDS.search(question) or _HR_WORDS.search(q) or jobs
                           or hr_chips or named)  # fmt: skip
    return out


# --- answering ------------------------------------------------------------------------------


def _refusal(kind: str, lang: str) -> str:
    text = {
        "protected_attribute": {
            "ar": "لا أستطيع البحث أو الترتيب حسب العمر أو الجنس أو الجنسية أو الدين أو الحالة "
                  "العائلية أو الصحة؛ هذه الصفات مستبعدة من التقييم. يمكنني الإجابة عن المهارات "
                  "والخبرة والمؤهلات.",
            "en": "I can't search or rank by age, gender, nationality, religion, marital status or "
                  "health; these are excluded from evaluation. I can answer about skills, "
                  "experience and qualifications.",
        },
        "outside_data": {
            "ar": "أجيب فقط عن المرشحين والوظائف المحفوظة في TalentLens، وهذا السؤال خارج هذه البيانات.",
            "en": "I only answer about the candidates and jobs stored in TalentLens; this question "
                  "is outside that data.",
        },
        "not_enough_data": {
            "ar": "لم أجد في قاعدة البيانات سجلات تكفي للإجابة عن هذا السؤال.",
            "en": "I found no records in the database that answer this question.",
        },
    }  # fmt: skip
    return text[kind]["ar" if lang == "ar" else "en"]


def verify(out: AssistantOutput, rec: Records, restore) -> dict[str, Any]:
    known = {i["label"]: i for i in rec.items}
    restored_records = {i["label"]: _norm(restore(i["text"])) for i in rec.items}
    invalid: list[str] = []

    def keep(m: re.Match) -> str:
        label = m.group(1) + m.group(2)
        if label in known:
            return m.group(0)
        invalid.append(label)
        return ""

    answer = _MARKER.sub(keep, restore(out.answer)).strip()
    cited = sorted({m.group(1) + m.group(2) for m in _MARKER.finditer(answer)})
    citations, dropped = [], 0
    for c in out.citations:
        label = c.record.strip("[] ")
        if label not in known:
            invalid.append(label)
            continue
        quote = restore(c.quote).strip().strip('"«»')
        if quote and _norm(quote) not in restored_records[label]:
            dropped += 1
            quote = ""
        citations.append({"record": label, "quote": quote})
        if label not in cited:
            cited.append(label)
    return {
        "answer": answer,
        "citations": citations,
        "cited": sorted(set(cited)),
        "invalid_citations": sorted(set(invalid)),
        "dropped_quotes": dropped,
        "uncited": not out.refused and not cited,
    }


def _record_refs(rec: Records) -> list[dict[str, Any]]:
    return [{k: v for k, v in i.items() if k != "text"} for i in rec.items]


def ask(
    db: Database,
    llm,
    prompt,
    question: str,
    *,
    language: str,
    local_only: bool,
    thread_id: str | None = None,
    use_cache: bool = True,
    today: date | None = None,
) -> dict[str, Any]:
    question = question.strip()[:2000]
    thread_id = thread_id or new_id()
    db.execute(
        "INSERT INTO assistant_messages (id, thread_id, role, content_json) VALUES (?, ?, 'user', ?)",
        (new_id(), thread_id, json.dumps({"text": question}, ensure_ascii=False)),
    )
    g = gather(db, question, lang=language, today=today)
    rec: Records = g["records"]
    content: dict[str, Any] = {"records": _record_refs(rec), "jobs": g["jobs"]}
    refusal = None
    if g["ignored"]:
        refusal = "protected_attribute"
        content["ignored"] = g["ignored"]
    elif not g["in_scope"]:
        refusal = "outside_data"
    elif not rec.items:
        refusal = "not_enough_data"
    ai_run_id = None
    if refusal:
        content.update(mode="refused", refused=True, refusal=refusal,
                       answer=_refusal(refusal, language), citations=[], records=[])  # fmt: skip
    elif local_only or llm is None:
        content.update(mode="retrieval_only", refused=False, refusal="", answer="", citations=[],
                       reason="local_only" if local_only else "no_api_key")  # fmt: skip
    else:
        clean_q = deidentify(question).sanitized.text
        combined = Sanitizer().sanitize(clean_q + "\n<<<RECORDS>>>\n" + rec.block(),
                                        {"name": rec.names})  # fmt: skip
        q_text, records_text = combined.text.split("\n<<<RECORDS>>>\n", 1)
        suffix = "\n\n".join([
            "Today: " + (today or date.today()).isoformat(),
            "The recruiter's question (de-identified): " + q_text,
            f"Output language: {_LANGUAGE_NAME.get(language, 'English')}.",
        ])  # fmt: skip
        data = type(combined)(records_text, combined.mapping)
        res = llm.run(
            operation=PROMPT_NAME,
            prompt=prompt,
            data=data,
            output_model=AssistantOutput,
            tier=ModelTier.DEEP,
            max_tokens=4000,
            system_suffix=suffix,
            use_cache=use_cache,
        )
        ai_run_id = res.run_id
        out: AssistantOutput = res.value
        checked = verify(out, rec, combined.restore)
        content.update(
            mode="answer",
            refused=out.refused,
            refusal=out.refusal if out.refused else "",
            confidence=max(0.0, min(1.0, out.confidence)),
            meta={
                "model": res.model,
                "prompt": res.prompt_name,
                "prompt_version": res.prompt_version,
                "at": res.at,
                "cached": res.cached,
            },  # fmt: skip
            **checked,
        )
        if out.refused and not checked["answer"]:
            content["answer"] = _refusal(out.refusal or "not_enough_data", language)
    mid = new_id()
    db.execute(
        "INSERT INTO assistant_messages (id, thread_id, role, content_json, ai_run_id)"
        " VALUES (?, ?, 'assistant', ?, ?)",
        (mid, thread_id, json.dumps(content, ensure_ascii=False), ai_run_id),
    )
    audit.record(db, "assistant.asked", entity_type="thread", entity_id=thread_id,
                 details={"mode": content["mode"], "records": len(rec.items)})  # fmt: skip
    return message(db, mid, blind=False)


def _display(db: Database, refs: list[dict[str, Any]], blind: bool) -> list[dict[str, Any]]:
    ids = [r["candidate_id"] for r in refs if r.get("candidate_id")]
    names = {r["candidate_id"]: r for r in db.query(
        "SELECT c.id AS candidate_id, c.headline, i.name FROM candidates c"
        " LEFT JOIN candidate_identity i ON i.candidate_id = c.id"
        " WHERE c.id IN (SELECT value FROM json_each(?)) AND c.deleted_at IS NULL",
        (json.dumps(ids),))}  # fmt: skip
    jobs = {r["id"]: r["title"] for r in db.query("SELECT id, title FROM job_profiles")}
    out = []
    for r in refs:
        d = dict(r)
        if r.get("candidate_id"):
            row = names.get(r["candidate_id"])
            if row is None:
                continue  # erased since
            d["name"] = None if blind else row["name"]
            d["headline"] = row["headline"]
        if r.get("job_id"):
            d["title"] = jobs.get(r["job_id"])
        out.append(d)
    return out


def message(db: Database, message_id: str, *, blind: bool) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM assistant_messages WHERE id = ?", (message_id,))
    if not row:
        raise pipeline.NotFound("Message not found.")
    return _message_view(db, row, blind)


def _message_view(db: Database, row, blind: bool) -> dict[str, Any]:
    content = json.loads(row["content_json"])
    if row["role"] == "assistant":
        content["records"] = _display(db, content.get("records", []), blind)
    return {"id": row["id"], "thread_id": row["thread_id"], "role": row["role"],
            "created_at": row["created_at"], "ai_run_id": row["ai_run_id"], **content}  # fmt: skip


def thread(db: Database, thread_id: str, *, blind: bool) -> list[dict[str, Any]]:
    return [_message_view(db, r, blind) for r in db.query(
        "SELECT * FROM assistant_messages WHERE thread_id = ? ORDER BY created_at, rowid",
        (thread_id,))]  # fmt: skip


def threads(db: Database) -> list[dict[str, Any]]:
    return [dict(r) for r in db.query(
        "SELECT thread_id, min(created_at) AS started_at, max(created_at) AS updated_at,"
        " (SELECT json_extract(content_json, '$.text') FROM assistant_messages m2"
        "  WHERE m2.thread_id = m.thread_id AND role = 'user' ORDER BY created_at LIMIT 1) AS title,"
        " count(*) AS messages FROM assistant_messages m GROUP BY thread_id"
        " ORDER BY updated_at DESC LIMIT 100")]  # fmt: skip


def delete_thread(db: Database, thread_id: str) -> None:
    db.execute("DELETE FROM assistant_messages WHERE thread_id = ?", (thread_id,))


def erase_candidate(conn, candidate_id: str, name: str | None) -> None:
    """Remove conversations that cite or name the candidate (called inside erasure)."""
    like = [f"%{candidate_id}%"] + ([f"%{name}%"] if name else [])
    for pattern in like:
        conn.execute(
            "DELETE FROM assistant_messages WHERE thread_id IN (SELECT thread_id FROM"
            " assistant_messages WHERE content_json LIKE ?)",
            (pattern,),
        )
