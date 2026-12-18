"""Synthetic structured profiles (no files, no real people) for Demo Mode and the evaluation.

Each record carries its ground truth (role, years, countries, languages, skills, education,
employers), so a query's expected result set is computed independently of the search SQL.
Titles, skills and places are written in English, Arabic or French, as in real CVs.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from datetime import date

from talentlens_engine.db.database import Database
from talentlens_engine.extraction.derived import compute_metrics, enrich_experiences
from talentlens_engine.extraction.schema import (
    CandidateProfile,
    Education,
    Experience,
    Language,
    Skill,
)
from talentlens_engine.search.index import index_candidate
from talentlens_engine.taxonomy import load_taxonomy

TODAY = date(2026, 12, 1)

# role id -> (skill pool, industries' employers)
ROLES: dict[str, list[str]] = {
    "data_engineer": ["python", "sql", "spark", "airflow", "etl", "aws", "kafka", "dbt", "docker"],
    "software_engineer": [
        "python",
        "java",
        "javascript",
        "react",
        "nodejs",
        "docker",
        "git",
        "rest_api",
    ],
    "data_scientist": ["python", "machine_learning", "deep_learning", "statistics", "sql", "nlp"],
    "data_analyst": ["sql", "excel", "power_bi", "tableau", "data_analysis", "python"],
    "finance_manager": ["ifrs", "financial_reporting", "budgeting", "audit", "excel", "sap", "tax"],
    "accountant": ["accounting", "ifrs", "excel", "quickbooks", "tax", "financial_reporting"],
    "auditor": ["audit", "ifrs", "excel", "financial_reporting", "tax"],
    "hr_manager": [
        "recruitment",
        "compensation",
        "labor_law",
        "performance_management",
        "hris",
        "payroll",
    ],
    "recruiter": ["recruitment", "communication", "hris", "negotiation"],
    "civil_engineer": ["autocad", "etabs", "primavera", "revit", "project_management", "hse"],
    "mechanical_engineer": ["autocad", "hvac", "solidworks", "hse"],
    "sales_manager": ["b2b_sales", "negotiation", "crm", "salesforce", "team_leadership"],
    "digital_marketing_specialist": [
        "digital_marketing",
        "seo",
        "content_marketing",
        "market_research",
    ],
    "security_engineer": [
        "cybersecurity",
        "siem",
        "penetration_testing",
        "iso27001",
        "networking",
        "linux",
    ],
    "network_engineer": ["networking", "linux", "cybersecurity"],
    "nurse": ["clinical_care", "bls_acls", "communication"],
    "teacher": ["curriculum_design", "classroom_management", "communication"],
    "supply_chain_manager": ["supply_chain", "sap", "lean_six_sigma", "negotiation"],
    "lawyer": ["contract_drafting", "corporate_law", "litigation", "data_protection"],
    "it_manager": ["project_management", "team_leadership", "networking", "agile"],
}
NEXT_ROLE = {  # plausible earlier roles
    "finance_manager": ["accountant", "auditor"],
    "data_engineer": ["software_engineer", "data_analyst"],
    "data_scientist": ["data_analyst"],
    "hr_manager": ["recruiter"],
    "it_manager": ["network_engineer", "software_engineer"],
    "sales_manager": ["digital_marketing_specialist"],
}
EMPLOYERS = {
    "big_four": ["Deloitte", "PwC", "EY", "KPMG"],
    "banking": ["Cedar Bank", "Gulf Union Bank", "بنك الأرز", "Banque du Levant"],
    "tech": ["Nimbus Software", "Orbit Systems", "شركة البرمجيات المتقدمة", "Logiciels Atlas"],
    "telecom": ["Levant Telecom", "Gulf Telecom", "اتصالات الخليج"],
    "construction": ["Phoenix Contracting", "شركة المقاولات الحديثة", "Bâtir SA"],
    "healthcare": ["St. Cedar Hospital", "مستشفى الشفاء", "Clinique du Parc"],
    "education": ["Horizon School", "مدرسة المستقبل", "Lycée Atlas"],
    "retail": ["Souk Retail Group", "Distribution Méditerranée"],
}
ROLE_EMPLOYERS = {
    "auditor": ["big_four", "big_four", "banking"],
    "finance_manager": ["banking", "big_four", "retail", "telecom"],
    "accountant": ["banking", "retail", "big_four", "construction"],
    "civil_engineer": ["construction"],
    "mechanical_engineer": ["construction"],
    "nurse": ["healthcare"],
    "teacher": ["education"],
}
CURRENT_COUNTRIES = [
    ("LB", 35),
    ("AE", 15),
    ("SA", 15),
    ("QA", 6),
    ("KW", 5),
    ("BH", 3),
    ("OM", 3),
    ("JO", 5),
    ("FR", 6),
    ("EG", 4),
    ("CA", 3),
]
GULF = ["AE", "SA", "QA", "KW", "BH", "OM"]
CEFR = ["B1", "B2", "C1", "C2"]


@dataclass
class Truth:
    roles: list[str]  # most recent first
    years: float
    countries: list[str]  # experience countries + current
    current_country: str
    languages: dict[str, int]
    skills: list[str]
    education: int
    employer_groups: list[str]
    seniority_title: str = ""
    extra: dict = field(default_factory=dict)


def _label(tax, kind: str, key: str, lang: str) -> str:
    entry = getattr(tax, kind)[key]
    return entry.get(lang) or entry["en"]


def _weighted(rng: random.Random, items: list[tuple[str, int]]) -> str:
    return rng.choices([x for x, _ in items], weights=[w for _, w in items])[0]


def generate(n: int, seed: int = 20261216) -> list[tuple[CandidateProfile, str, Truth]]:
    tax = load_taxonomy()
    rng = random.Random(seed)
    out = []
    role_ids = list(ROLES)
    for i in range(n):
        lang = rng.choices(["en", "ar", "fr"], weights=[55, 30, 15])[0]
        main = rng.choice(role_ids)
        current = _weighted(rng, CURRENT_COUNTRIES)
        years_total = rng.choice([0.5, 1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20])
        n_roles = 1 if years_total < 2 else rng.randint(1, 3)
        chain = [main]
        for _ in range(n_roles - 1):
            chain.append(rng.choice(NEXT_ROLE.get(main, [main])))
        # Split the career into consecutive roles ending now (no gaps).
        months_total = int(years_total * 12)
        cuts = sorted(rng.sample(range(1, months_total), n_roles - 1)) if n_roles > 1 else []
        bounds = [0, *cuts, months_total]
        end_index = TODAY.year * 12 + TODAY.month - 1
        exps: list[Experience] = []
        countries: list[str] = []
        groups: list[str] = []
        for k, role in enumerate(chain):  # k = 0 is the current role
            length = bounds[n_roles - k] - bounds[n_roles - k - 1]
            end = end_index - bounds[k] if k else end_index
            start = end - length + 1
            # Roles abroad: Gulf moves are common.
            country = current if k == 0 else rng.choice([current, current, "LB", rng.choice(GULF)])
            countries.append(country)
            group = rng.choice(ROLE_EMPLOYERS.get(role, ["tech", "banking", "telecom", "retail"]))
            employer = rng.choice(EMPLOYERS[group])
            if group == "big_four":
                groups.append("big_four")
            title = _label(tax, "roles", role, lang)
            if k == 0 and years_total >= 6 and rng.random() < 0.4:
                title = {"en": f"Senior {title}", "ar": f"{title} أول", "fr": f"{title} senior"}[
                    lang
                ]
            exps.append(
                Experience(
                    title=title,
                    employer=employer,
                    industry=None,
                    city=None,
                    country=_label(tax, "countries", country, lang),
                    start=f"{start // 12:04d}-{start % 12 + 1:02d}",
                    end=None if k == 0 else f"{end // 12:04d}-{end % 12 + 1:02d}",
                    is_current=k == 0,
                    responsibilities=[],
                    achievements=[],
                    evidence=title,
                    span=None,
                )
            )
        enrich_experiences(exps, TODAY)
        pool = list(dict.fromkeys(s for r in chain for s in ROLES[r]))
        skills = rng.sample(pool, k=min(len(pool), rng.randint(3, 6)))
        languages = {"ar": 7} if lang != "fr" or rng.random() < 0.7 else {}
        if lang == "fr" or rng.random() < 0.35:
            languages["fr"] = 7 if lang == "fr" else 2 + CEFR.index(rng.choice(CEFR)) + 1
        if rng.random() < 0.9:
            languages["en"] = 2 + CEFR.index(rng.choice(CEFR)) + 1
        cefr_of = {7: "native", 3: "B1", 4: "B2", 5: "C1", 6: "C2"}
        education = rng.choice([4, 4, 4, 5, 5, 6]) if main != "nurse" else rng.choice([3, 4])
        level = {3: "short_cycle", 4: "bachelor", 5: "master", 6: "doctorate"}[education]
        profile = CandidateProfile(
            headline=None,
            city=None,
            country=_label(tax, "countries", current, lang),
            mobility=None,
            work_authorization=None,
            availability=None,
            expected_salary=None,
            experiences=exps,
            education=[
                Education(
                    degree=level,
                    level=level,
                    field=None,
                    institution=None,
                    start=None,
                    end=None,
                    grade=None,
                    evidence=level,
                    span=None,
                )
            ],
            skills=[
                Skill(name=_label(tax, "skills", s, lang), category="hard", evidence=s, span=None)
                for s in skills
            ],
            languages=[
                Language(
                    language=_label(tax, "languages", code, lang),
                    level_as_written=None,
                    cefr=cefr_of[rank],
                    evidence=code,
                    span=None,
                )
                for code, rank in languages.items()
            ],
            certifications=[],
            projects=[],
            awards=[],
            publications=[],
            volunteering=[],
            derived=compute_metrics(exps, TODAY),
            model_confidence=1.0,
            notes=[],
        )
        truth = Truth(
            roles=list(dict.fromkeys(chain)),
            years=profile.derived.total_experience_months / 12,
            countries=list(dict.fromkeys([current, *countries])),
            current_country=current,
            languages=languages,
            skills=skills,
            education=education,
            employer_groups=list(dict.fromkeys(groups)),
        )
        out.append((profile, f"Candidate {i:05d}", truth))
    return out


def load(db: Database, records, batch: int = 1000) -> list[str]:
    """Insert profiles directly (bulk path for evaluation) and index them."""
    tax = load_taxonomy()
    ids: list[str] = []
    for start in range(0, len(records), batch):
        with db.transaction() as conn:
            for k, (profile, name, _truth) in enumerate(records[start : start + batch]):
                cid = f"c{start + k:06d}"
                vid = f"v{start + k:06d}"
                conn.execute("INSERT INTO candidates(id) VALUES (?)", (cid,))
                conn.execute(
                    "INSERT INTO candidate_identity(candidate_id, name) VALUES (?, ?)", (cid, name)
                )
                conn.execute(
                    "INSERT INTO candidate_versions(id, candidate_id, version, profile_json,"
                    " confidence, origin, diff_json) VALUES (?, ?, 1, ?, 1.0, 'manual', '[]')",
                    (vid, cid, profile.model_dump_json()),
                )
                conn.execute(
                    "UPDATE candidates SET current_version_id = ?, experience_months = ? WHERE id = ?",
                    (vid, profile.derived.total_experience_months, cid),
                )
                index_candidate(conn, cid, tax)
                ids.append(cid)
    return ids


def truth_json(records) -> str:
    return json.dumps([t.__dict__ for _, _, t in records], ensure_ascii=False)
