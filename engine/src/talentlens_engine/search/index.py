"""Search index maintenance: classification facets, keyword (FTS5) rows and embeddings,
all keyed by `candidate_facets.rid` and derived from the current profile version.

Indexing is pure code (no AI): it runs inside the transaction that stores a version, so
the index never lags behind the profile. Embeddings are added later by the embedding
worker, because the model may not be installed.
"""

from __future__ import annotations

import json
from typing import Any

from ..db.database import Database
from ..extraction.schema import CandidateProfile
from ..taxonomy import Taxonomy, _strip_clitic, load_taxonomy, tokens
from ..taxonomy.classify import Classification, classify

INDEX_FORMAT = 1  # bump when the indexed text or facets change shape
INDEX_SETTING = "search.index_version"


def index_version(tax: Taxonomy | None = None) -> str:
    return f"{INDEX_FORMAT}:{(tax or load_taxonomy()).version}"


def norm_text(*parts: str | None) -> str:
    """Normalized tokens for FTS: Arabic-normalized, case-folded, accents removed, plus
    each Arabic word without its clitic prefix (و، ب، ال…) so both forms are found."""
    out: list[str] = []
    for part in parts:
        if not part:
            continue
        for tok in tokens(part):
            out.append(tok)
            out.extend(_strip_clitic(tok))
    return " ".join(out)


def _labels(entry: dict) -> list[str]:
    return [entry.get("en") or "", entry.get("ar") or "", entry.get("fr") or ""]


def document_texts(
    profile: CandidateProfile, cls: Classification, tax: Taxonomy
) -> tuple[str, str, str]:
    titles = [e.title for e in profile.experiences]
    if profile.headline:
        titles.insert(0, profile.headline)
    for rid in cls.roles:  # role names in all three languages: cross-language search
        titles += _labels(tax.roles[rid]) + tax.roles[rid]["aliases"][:3]
    if cls.isco and (unit := tax.units.get(cls.isco)):
        titles += _labels(unit)
    skills = [s.name for s in profile.skills]
    for sid in cls.skills:
        skills += _labels(tax.skills[sid])
    skills += [c.name for c in profile.certifications]
    body: list[str | None] = []
    for e in profile.experiences:
        body += [e.employer, e.industry, e.city, e.country, *e.responsibilities, *e.achievements]
    for ed in profile.education:
        body += [ed.degree, ed.field, ed.institution]
    for item in [*profile.projects, *profile.awards, *profile.publications, *profile.volunteering]:
        body += [item.title, item.description]
    body += [lg.language for lg in profile.languages]
    for code in cls.countries:
        body += _labels(tax.countries[code])
    for ind in cls.industries:
        body += _labels(tax.industries[ind])
    body += [profile.city, profile.country]
    return norm_text(*titles), norm_text(*skills), norm_text(*body)


def embedding_text(profile: CandidateProfile, cls: Classification, tax: Taxonomy) -> str:
    """Short professional summary for the embedding model (no identity, no contact)."""
    lines: list[str] = []
    if profile.headline:
        lines.append(profile.headline)
    for e in profile.experiences[:5]:
        role = " — ".join(x for x in (e.title, e.employer, e.industry) if x)
        details = "; ".join([*e.responsibilities[:2], *e.achievements[:1]])
        lines.append(f"{role}. {details}" if details else role)
    if profile.skills:
        lines.append(", ".join(s.name for s in profile.skills[:30]))
    for ed in profile.education[:3]:
        lines.append(" ".join(x for x in (ed.degree, ed.field) if x))
    for c in profile.certifications[:5]:
        lines.append(c.name)
    if cls.role:
        lines.append(tax.roles[cls.role]["en"])
    return "\n".join(lines)[:2000]


def index_candidate(conn: Any, candidate_id: str, tax: Taxonomy | None = None) -> int | None:
    """(Re)index one candidate from its current version; returns its rid."""
    tax = tax or load_taxonomy()
    row = conn.execute(
        "SELECT c.current_version_id AS vid, c.updated_at, v.profile_json, i.name FROM candidates c"
        " JOIN candidate_versions v ON v.id = c.current_version_id"
        " LEFT JOIN candidate_identity i ON i.candidate_id = c.id"
        " WHERE c.id = ? AND c.deleted_at IS NULL AND c.status = 'active'",
        (candidate_id,),
    ).fetchone()
    if not row:
        remove_candidate(conn, candidate_id)
        return None
    profile = CandidateProfile.model_validate_json(row["profile_json"])
    cls = classify(profile, tax)
    existing = conn.execute(
        "SELECT rid FROM candidate_facets WHERE candidate_id = ?", (candidate_id,)
    ).fetchone()
    values = (
        row["vid"],
        cls.isco,
        cls.role,
        cls.seniority,
        cls.experience_months,
        cls.education,
        cls.current_country,
        cls.latest_activity_year,
        tax.version,
        row["updated_at"],
    )
    if existing:
        rid = existing["rid"]
        conn.execute(
            "UPDATE candidate_facets SET version_id = ?, isco = ?, role = ?, seniority = ?,"
            " experience_months = ?, education = ?, current_country = ?,"
            " latest_activity_year = ?, taxonomy_version = ?,"
            " updated_at = ?, indexed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE rid = ?",
            (*values, rid),
        )
        conn.execute("DELETE FROM candidate_fts WHERE rowid = ?", (rid,))
    else:
        rid = conn.execute(
            "INSERT INTO candidate_facets(version_id, isco, role, seniority, experience_months,"
            " education, current_country, latest_activity_year, taxonomy_version, updated_at,"
            " candidate_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (*values, candidate_id),
        ).lastrowid
    conn.execute(
        "INSERT OR REPLACE INTO candidate_classification(rid, classification_json) VALUES (?, ?)",
        (rid, cls.model_dump_json()),
    )
    conn.execute("DELETE FROM candidate_facet_values WHERE candidate_id = ?", (candidate_id,))
    facet_rows: list[tuple[str, str, int | None]] = []
    facet_rows += [("role", r, None) for r in cls.roles]
    facet_rows += [("skill", s, y) for s, y in cls.skills.items()]
    facet_rows += [("country", c, cls.months_by_country.get(c, 0)) for c in cls.countries]
    facet_rows += [("language", lg, rank) for lg, rank in cls.languages.items()]
    facet_rows += [("industry", i, None) for i in cls.industries]
    facet_rows += [("employer_group", g, None) for g in cls.employer_groups]
    conn.executemany(
        "INSERT OR REPLACE INTO candidate_facet_values(kind, value, candidate_id, num)"
        " VALUES (?,?,?,?)",
        [(k, v, candidate_id, n) for k, v, n in facet_rows],
    )
    titles, skills, body = document_texts(profile, cls, tax)
    conn.execute(
        "INSERT INTO candidate_fts(rowid, titles, skills, body, names) VALUES (?,?,?,?,?)",
        (rid, titles, skills, body, norm_text(row["name"])),
    )
    return rid


def remove_candidate(conn: Any, candidate_id: str) -> None:
    """Delete a candidate's index entries (virtual tables are not covered by cascades)."""
    row = conn.execute(
        "SELECT rid FROM candidate_facets WHERE candidate_id = ?", (candidate_id,)
    ).fetchone()
    if not row:
        return
    conn.execute("DELETE FROM candidate_fts WHERE rowid = ?", (row["rid"],))
    conn.execute("DELETE FROM candidate_vectors WHERE rid = ?", (row["rid"],))
    conn.execute("DELETE FROM candidate_facet_values WHERE candidate_id = ?", (candidate_id,))
    conn.execute("DELETE FROM candidate_facets WHERE rid = ?", (row["rid"],))


def rebuild_if_stale(db: Database, batch: int = 500) -> int:
    """Re-index every active candidate when the taxonomy or index format changed (and once
    after the M2 migration). Returns how many were indexed."""
    tax = load_taxonomy()
    wanted = index_version(tax)
    row = db.query_one("SELECT value_json FROM settings WHERE key = ?", (INDEX_SETTING,))
    if row and json.loads(row["value_json"]) == wanted:
        return 0
    ids = [
        r["id"]
        for r in db.query(
            "SELECT id FROM candidates WHERE deleted_at IS NULL AND current_version_id IS NOT NULL"
        )
    ]
    for i in range(0, len(ids), batch):
        with db.transaction() as conn:
            for cid in ids[i : i + batch]:
                index_candidate(conn, cid, tax)
    db.execute(
        "INSERT INTO settings(key, value_json) VALUES (?, ?) ON CONFLICT(key) DO UPDATE"
        " SET value_json = excluded.value_json, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
        (INDEX_SETTING, json.dumps(wanted)),
    )
    return len(ids)
