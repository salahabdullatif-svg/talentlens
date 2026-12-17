"""20 gold natural-language queries (10 Arabic, 10 English) for the M2 acceptance test.

Each query has the filters the interpreter must produce and an independent predicate over
the synthetic ground truth (search_corpus.Truth). A query passes when the interpretation
matches and the search returns exactly the candidates the predicate selects.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .search_corpus import GULF, Truth

MORE_5 = 5 + 1 / 12


def lang(t: Truth, code: str, level: int = 0) -> bool:
    return t.languages.get(code, -1) >= level


@dataclass
class GoldQuery:
    id: str
    language: str
    text: str
    expect: dict  # subset of Filters.model_dump(); values compared exactly
    predicate: Callable[[Truth], bool]
    ignored: int = 0  # how many protected-attribute phrases must be ignored


def months(t: Truth) -> int:
    return round(t.years * 12)


QUERIES: list[GoldQuery] = [
    # --- English -------------------------------------------------------------------------
    GoldQuery(
        "en01",
        "en",
        "data engineers with more than 5 years of experience in the Gulf who know Python and English",
        {
            "roles": ["data_engineer"],
            "min_years": MORE_5,
            "countries": ["GCC"],
            "skills_all": ["python"],
            "languages": [{"code": "en", "min_level": 0}],
        },
        lambda t: (
            "data_engineer" in t.roles
            and months(t) >= 61
            and bool(set(t.countries) & set(GULF))
            and "python" in t.skills
            and lang(t, "en")
        ),
    ),
    GoldQuery(
        "en02",
        "en",
        "finance managers with IFRS and Big Four background",
        {"roles": ["finance_manager"], "skills_all": ["ifrs"], "employer_groups": ["big_four"]},
        lambda t: (
            "finance_manager" in t.roles and "ifrs" in t.skills and "big_four" in t.employer_groups
        ),
    ),
    GoldQuery(
        "en03",
        "en",
        "accountants based in Lebanon with fluent French",
        {
            "roles": ["accountant"],
            "countries": ["LB"],
            "country_scope": "current",
            "languages": [{"code": "fr", "min_level": 5}],
        },
        lambda t: "accountant" in t.roles and t.current_country == "LB" and lang(t, "fr", 5),
    ),
    GoldQuery(
        "en04",
        "en",
        "Python or Java software engineers",
        {"roles": ["software_engineer"], "skills_any": ["python", "java"]},
        lambda t: "software_engineer" in t.roles and bool({"python", "java"} & set(t.skills)),
    ),
    GoldQuery(
        "en05",
        "en",
        "civil engineers with at least 10 years in Saudi Arabia",
        {"roles": ["civil_engineer"], "min_years": 10.0, "countries": ["SA"]},
        lambda t: "civil_engineer" in t.roles and months(t) >= 120 and "SA" in t.countries,
    ),
    GoldQuery(
        "en06",
        "en",
        "HR managers with a master's degree",
        {"roles": ["hr_manager"], "education_min": 5},
        lambda t: "hr_manager" in t.roles and t.education >= 5,
    ),
    GoldQuery(
        "en07",
        "en",
        "fresh graduate data analysts with SQL",
        {"roles": ["data_analyst"], "max_years": 1, "skills_all": ["sql"]},
        lambda t: "data_analyst" in t.roles and months(t) <= 12 and "sql" in t.skills,
    ),
    GoldQuery(
        "en08",
        "en",
        "cybersecurity engineers with Linux in the UAE",
        {"roles": ["security_engineer"], "skills_all": ["linux"], "countries": ["AE"]},
        lambda t: "security_engineer" in t.roles and "linux" in t.skills and "AE" in t.countries,
    ),
    GoldQuery(
        "en09",
        "en",
        "nurses with between 3 and 7 years of experience",
        {"roles": ["nurse"], "min_years": 3.0, "max_years": 7.0},
        lambda t: "nurse" in t.roles and 36 <= months(t) <= 84,
    ),
    GoldQuery(
        "en10",
        "en",
        "female teachers under 35 years old in Qatar",
        {"roles": ["teacher"], "countries": ["QA"], "min_years": None, "max_years": None},
        lambda t: "teacher" in t.roles and "QA" in t.countries,
        ignored=2,
    ),
    # --- Arabic --------------------------------------------------------------------------
    GoldQuery(
        "ar01",
        "ar",
        "مهندسو بيانات بخبرة أكثر من 5 سنوات في الخليج ويجيدون Python والإنجليزية",
        {
            "roles": ["data_engineer"],
            "min_years": MORE_5,
            "countries": ["GCC"],
            "skills_all": ["python"],
            "languages": [{"code": "en", "min_level": 4}],
        },
        lambda t: (
            "data_engineer" in t.roles
            and months(t) >= 61
            and bool(set(t.countries) & set(GULF))
            and "python" in t.skills
            and lang(t, "en", 4)
        ),
    ),
    GoldQuery(
        "ar02",
        "ar",
        "محاسبين في لبنان يتقنون الفرنسية",
        {
            "roles": ["accountant"],
            "countries": ["LB"],
            "languages": [{"code": "fr", "min_level": 4}],
        },
        lambda t: "accountant" in t.roles and "LB" in t.countries and lang(t, "fr", 4),
    ),
    GoldQuery(
        "ar03",
        "ar",
        "مدير مالي لديه خبرة في المعايير الدولية لإعداد التقارير المالية وعمل لدى الأربعة الكبار",
        {"roles": ["finance_manager"], "skills_all": ["ifrs"], "employer_groups": ["big_four"]},
        lambda t: (
            "finance_manager" in t.roles and "ifrs" in t.skills and "big_four" in t.employer_groups
        ),
    ),
    GoldQuery(
        "ar04",
        "ar",
        "مهندسين مدنيين بخبرة لا تقل عن 10 سنوات في السعودية",
        {"roles": ["civil_engineer"], "min_years": 10.0, "countries": ["SA"]},
        lambda t: "civil_engineer" in t.roles and months(t) >= 120 and "SA" in t.countries,
    ),
    GoldQuery(
        "ar05",
        "ar",
        "مطورين يجيدون بايثون أو جافا",
        {"roles": ["software_engineer"], "skills_any": ["python", "java"]},
        lambda t: "software_engineer" in t.roles and bool({"python", "java"} & set(t.skills)),
    ),
    GoldQuery(
        "ar06",
        "ar",
        "مدير موارد بشرية حاصل على ماجستير في دول الخليج",
        {"roles": ["hr_manager"], "education_min": 5, "countries": ["GCC"]},
        lambda t: (
            "hr_manager" in t.roles and t.education >= 5 and bool(set(t.countries) & set(GULF))
        ),
    ),
    GoldQuery(
        "ar07",
        "ar",
        "محللي بيانات حديثي التخرج يعرفون SQL",
        {"roles": ["data_analyst"], "max_years": 1, "skills_all": ["sql"]},
        lambda t: "data_analyst" in t.roles and months(t) <= 12 and "sql" in t.skills,
    ),
    GoldQuery(
        "ar08",
        "ar",
        "مهندسي أمن معلومات يتقنون لينكس في الإمارات",
        {"roles": ["security_engineer"], "skills_all": ["linux"], "countries": ["AE"]},
        lambda t: "security_engineer" in t.roles and "linux" in t.skills and "AE" in t.countries,
    ),
    GoldQuery(
        "ar09",
        "ar",
        "ممرضين بخبرة بين 3 و 7 سنوات",
        {"roles": ["nurse"], "min_years": 3.0, "max_years": 7.0},
        lambda t: "nurse" in t.roles and 36 <= months(t) <= 84,
    ),
    GoldQuery(
        "ar10",
        "ar",
        "معلمات في قطر أعمارهن أقل من 35 سنة",
        {"roles": ["teacher"], "countries": ["QA"], "min_years": None, "max_years": None},
        lambda t: "teacher" in t.roles and "QA" in t.countries,
        ignored=1,
    ),
]
