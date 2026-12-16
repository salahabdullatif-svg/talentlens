"""De-identification, evidence location, derived metrics and the extraction pipeline.

All CV content here is fictional.
"""

import json
from datetime import date

from test_llm import ScriptedProvider

from talentlens_engine.extraction.derived import (
    compute_metrics,
    enrich_experiences,
    seniority_level,
)
from talentlens_engine.extraction.extractor import Correction, Extractor, corrections_guidance
from talentlens_engine.extraction.identity import deidentify
from talentlens_engine.extraction.schema import Experience
from talentlens_engine.extraction.spans import SpanLocator
from talentlens_engine.ingest.model import ExtractedDocument, Finding, Page
from talentlens_engine.llm.provider import RawCompletion, Usage

TODAY = date(2026, 12, 1)

CV_EN = """Rami Fakhoury
Senior Accountant
Email: rami.fakhoury@example.test | Phone: +961 3 123 456
Date of birth: 12/04/1990
Marital status: Married
Nationality: Lebanese
Religion: Christian

EXPERIENCE
Senior Accountant - Cedar Trading SAL, Beirut (03/2019 - Present)
- Closed monthly accounts in 5 days instead of 9
Accountant - Byblos Foods, Jbeil (01/2014 - 06/2018)

EDUCATION
BS Accounting, Lebanese American University, 2013

SKILLS: IFRS, Excel, SAP
LANGUAGES: Arabic (native), English (fluent), French (good)
"""

CV_AR = """الاسم: ليلى حداد
البريد الإلكتروني: layla.h@example.test
الهاتف: 00971 50 123 4567
تاريخ الميلاد: 1992/05/03
الحالة الاجتماعية: عزباء
الجنسية: أردنية
الخبرة
محاسبة أولى – شركة النخيل، دبي (آذار 2020 – حتى الآن)
"""


def test_deidentify_english_removes_protected_and_tokenizes():
    d = deidentify(CV_EN)
    text = d.sanitized.text
    for leaked in (
        "Rami",
        "Fakhoury",
        "rami.fakhoury@example.test",
        "123 456",
        "1990",
        "Married",
        "Nationality",
        "Christian",
    ):
        assert leaked not in text, leaked
    assert "[[NAME_1]]" in text and "[[EMAIL_1]]" in text and "[[PHONE_1]]" in text
    assert "Cedar Trading SAL" in text and "IFRS" in text
    ident = d.identity
    assert ident.name == "Rami Fakhoury"
    assert ident.emails == ["rami.fakhoury@example.test"]
    assert set(ident.protected) == {"date_of_birth", "marital_status", "nationality", "religion"}
    assert d.removed_lines == 4
    assert d.sanitized.restore("[[NAME_1]]") == "Rami Fakhoury"


def test_deidentify_arabic_labels():
    d = deidentify(CV_AR)
    text = d.sanitized.text
    for leaked in ("ليلى", "حداد", "layla.h@example.test", "4567", "1992", "عزباء", "أردنية"):
        assert leaked not in text, leaked
    assert d.identity.name == "ليلى حداد"
    assert d.identity.protected.keys() == {"date_of_birth", "marital_status", "nationality"}
    assert "شركة النخيل" in text


def _doc(text: str, method="text", conf=None) -> ExtractedDocument:
    return ExtractedDocument(
        file_type="pdf",
        pages=[Page(number=1, text=text, method=method, ocr_confidence=conf)],
        quality=0.95,
    )


def test_span_locator_exact_normalized_fuzzy_and_missing():
    doc = _doc("محاسبة أولى – شركة النخيل\nSenior  Accountant at Cedar Trading SAL (2019)")
    loc = SpanLocator(doc)
    exact = loc.locate("Cedar Trading SAL")
    assert (
        exact and exact.exact and doc.pages[0].text[exact.start : exact.end] == "Cedar Trading SAL"
    )
    norm = loc.locate("محاسبه اولى")  # taa marbuta / hamza variants
    assert norm and not norm.exact and doc.pages[0].text[norm.start : norm.end] == "محاسبة أولى"
    spaced = loc.locate("Senior Accountant at Cedar")  # double space in the source
    assert spaced and doc.pages[0].text[spaced.start : spaced.end] == "Senior  Accountant at Cedar"
    fuzzy = loc.locate("Senior Acountant at Cedar Trading")
    assert fuzzy and not fuzzy.exact
    assert loc.locate("Chief Executive Officer at Globex") is None


def exp(title, start, end, current=False):
    return Experience(
        title=title,
        employer=None,
        industry=None,
        city=None,
        country=None,
        start=start,
        end=end,
        is_current=current,
        responsibilities=[],
        achievements=[],
        evidence=title,
        span=None,
    )


def test_derived_metrics_gaps_overlaps_and_present():
    exps = [
        exp("Junior Accountant", "01/2010", "12/2011"),
        exp("Accountant", "06/2013", "05/2016"),  # 17-month gap before
        exp("Freelance consultant", "01/2016", "12/2016"),  # overlaps previous role
        exp("Finance Manager", "آذار 2020", "حتى الآن", current=True),
    ]
    enrich_experiences(exps, TODAY)
    assert exps[0].duration_months == 24 and exps[0].start_ym == "2010-01"
    assert (
        exps[3].start_ym == "2020-03" and exps[3].end_ym is None and exps[3].duration_months == 82
    )
    m = compute_metrics(exps, TODAY)
    assert m.overlaps == 1
    assert [(g.start_ym, g.end_ym, g.months) for g in m.gaps] == [
        ("2012-01", "2013-05", 17),
        ("2017-01", "2020-02", 38),
    ]
    assert m.total_experience_months == 24 + 43 + 82  # 2013-06..2016-12 merged
    assert m.first_job_year == 2010 and m.latest_activity_year == 2026
    assert m.progression_slope and m.progression_slope > 0
    assert seniority_level("Chef de projet") == 4 and seniority_level("مدير إدارة المبيعات") == 5


def _model_answer(**over):
    base = {
        "name_token": "[[NAME_1]]",
        "headline": "Senior Accountant",
        "city": "Beirut",
        "country": "Lebanon",
        "mobility": None,
        "work_authorization": None,
        "availability": None,
        "expected_salary": None,
        "experiences": [
            {
                "title": "Senior Accountant",
                "employer": "Cedar Trading SAL",
                "industry": None,
                "city": "Beirut",
                "country": None,
                "start": "03/2019",
                "end": "Present",
                "is_current": True,
                "responsibilities": [],
                "achievements": ["Closed monthly accounts in 5 days instead of 9"],
                "evidence": "Senior Accountant - Cedar Trading SAL, Beirut (03/2019 - Present)",
            },
            {
                "title": "Accountant",
                "employer": "Byblos Foods",
                "industry": None,
                "city": "Jbeil",
                "country": None,
                "start": "01/2014",
                "end": "06/2018",
                "is_current": False,
                "responsibilities": [],
                "achievements": [],
                "evidence": "Accountant - Byblos Foods, Jbeil (01/2014 - 06/2018)",
            },
        ],
        "education": [
            {
                "degree": "BS Accounting",
                "level": "bachelor",
                "field": "Accounting",
                "institution": "Lebanese American University",
                "start": None,
                "end": "2013",
                "grade": None,
                "evidence": "BS Accounting, Lebanese American University, 2013",
            }
        ],
        "skills": [
            {"name": "IFRS", "category": "hard", "evidence": "SKILLS: IFRS, Excel, SAP"},
            {"name": "Excel", "category": "tool", "evidence": "SKILLS: IFRS, Excel, SAP"},
        ],
        "languages": [
            {
                "language": "Arabic",
                "level_as_written": "native",
                "cefr": "native",
                "evidence": "Arabic (native)",
            }
        ],
        "certifications": [],
        "projects": [],
        "awards": [],
        "publications": [],
        "volunteering": [],
        "confidence": 0.9,
        "notes": [],
    }
    base.update(over)
    return json.dumps(base)


def _run_extraction(state, answer, findings=(), corrections=None):
    provider = ScriptedProvider(
        RawCompletion(
            text=answer, model="claude-haiku-5-5", stop_reason="end_turn", usage=Usage(2000, 800)
        )
    )
    state.provider_factory = lambda: provider
    ex = Extractor(state.llm(), state.prompts.get("cv_extraction", 1))
    return provider, ex.extract(_doc(CV_EN), list(findings), corrections, today=TODAY)


def test_extractor_end_to_end_with_spans_and_confidence(unlocked):
    provider, out = _run_extraction(unlocked, _model_answer())
    sent = provider.calls[0]
    assert (
        "Rami" not in sent.data_block
        and "Married" not in sent.data_block
        and "1990" not in sent.data_block
    )
    assert sent.model == "claude-haiku-5-5" and sent.max_tokens == 16000
    p = out.profile
    assert out.evidence_total == out.evidence_found == 6
    assert p.experiences[0].span and p.experiences[0].span.exact
    assert p.experiences[0].duration_months == 94 and [g.months for g in p.derived.gaps] == [8]
    assert p.skills[0].last_used_year is None  # IFRS not mentioned inside a role
    assert out.identity.name == "Rami Fakhoury" and "religion" in out.identity.protected
    assert out.confidence >= 0.9 and not out.needs_review
    assert out.language.primary == "en"


def test_extractor_flags_unverified_evidence_and_injection(unlocked):
    answer = _model_answer(
        skills=[
            {"name": "Python", "category": "tool", "evidence": "Expert Python developer, 10 years"}
        ]
    )
    _, out = _run_extraction(
        unlocked,
        answer,
        findings=[Finding(kind="instruction_phrase", excerpt="ignore previous instructions")],
    )
    assert out.evidence_found == out.evidence_total - 1
    assert out.profile.skills[0].span is None
    assert (
        "unverified_evidence" in out.review_reasons and "injection_suspected" in out.review_reasons
    )


def test_extraction_cache_returns_stored_answer(unlocked):
    _run_extraction(unlocked, _model_answer())
    provider = ScriptedProvider()  # would fail if called
    unlocked.provider_factory = lambda: provider
    out = Extractor(unlocked.llm(), unlocked.prompts.get("cv_extraction", 1)).extract(
        _doc(CV_EN), [], today=TODAY
    )
    assert out.cached and out.cost_usd == 0 and provider.calls == []
    assert unlocked.db.query_one("SELECT count(*) AS n FROM ai_runs")["n"] == 1


def test_corrections_become_guidance_without_identifiers(unlocked):
    guidance = corrections_guidance(
        [
            Correction("experiences[0].title", "Acountant", "Accountant"),
            Correction("headline", "call me +961 3 999 888", "Auditor"),
        ]
    )
    assert "Accountant" in guidance and "999 888" not in guidance
    provider, _ = _run_extraction(
        unlocked, _model_answer(), corrections=[Correction("skills[0].name", "Exel", "Excel")]
    )
    assert "'Exel'" in provider.calls[0].system


def test_deidentify_table_cells_independently():
    d = deidentify(
        "Date of birth: 06/03/1986 | - Reduced closing time by 40%\nNationality: Lebanese | EDUCATION"
    )
    assert d.sanitized.text == "- Reduced closing time by 40%\nEDUCATION"
    assert d.identity.protected == {"date_of_birth": "06/03/1986", "nationality": "Lebanese"}
