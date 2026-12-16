"""CV → structured profile (Section 6, step 2).

Pipeline for one extracted document:
1. de-identify locally (identifiers become tokens, protected-attribute lines removed);
2. one structured call to the fast tier with the versioned `cv_extraction` prompt and the
   reviewer's recent corrections as guidance; identical inputs are answered from cache;
3. evidence quotes are mapped back to the original text by code (`SpanLocator`);
4. dates, durations, seniority and metrics are computed by code;
5. a confidence score decides whether a human must review the result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ..ingest.model import ExtractedDocument, Finding
from ..llm.provider import ModelTier
from ..llm.service import LLMService
from ..privacy.redact import Sanitizer
from ..prompts import Prompt
from ..security.injection import is_flagged
from ..text.language import LanguageInfo, detect_language
from .derived import compute_metrics, enrich_experiences, skill_recency
from .identity import IdentityCapture, deidentify
from .schema import (
    CandidateProfile,
    Certification,
    Education,
    Experience,
    ExtractedProfile,
    Item,
    Language,
    Skill,
)
from .spans import SpanLocator

PROMPT_NAME = "cv_extraction"
PROMPT_VERSION = 1
REVIEW_THRESHOLD = 0.7
MAX_TOKENS = 16000
MAX_CORRECTIONS = 12


@dataclass
class Correction:
    """A reviewer's fix to an extracted field, reused as guidance for later CVs."""

    path: str  # e.g. "experiences[0].title"
    before: str | None
    after: str | None


@dataclass
class ExtractionOutcome:
    profile: CandidateProfile
    identity: IdentityCapture
    language: LanguageInfo
    confidence: float
    review_reasons: list[str]
    evidence_total: int
    evidence_found: int
    run_id: str
    model: str
    prompt_version: int
    cached: bool
    cost_usd: float
    findings: list[Finding] = field(default_factory=list)

    @property
    def needs_review(self) -> bool:
        return bool(self.review_reasons)


def corrections_guidance(corrections: list[Correction]) -> str:
    """Reviewer corrections as extra system guidance. Values pass the sanitizer so no
    identifier from an earlier CV can leak into a later prompt."""
    if not corrections:
        return ""
    s = Sanitizer()
    lines = ["Corrections a human reviewer made to earlier extractions. Apply the same judgement:"]
    for c in corrections[:MAX_CORRECTIONS]:
        before = s.sanitize(c.before or "∅").text[:160]
        after = s.sanitize(c.after or "∅").text[:160]
        lines.append(f"- {c.path}: extracted {before!r}, correct value {after!r}")
    return "\n".join(lines)


def text_reliability(doc: ExtractedDocument) -> float:
    confs = [
        p.ocr_confidence for p in doc.pages if p.method == "ocr" and p.ocr_confidence is not None
    ]
    if confs:
        return min(doc.quality, sum(confs) / len(confs)) if doc.quality else sum(confs) / len(confs)
    return doc.quality


def _completeness(p: ExtractedProfile) -> float:
    parts = [
        bool(p.experiences or p.education),
        bool(p.skills),
        bool(p.languages),
        bool(p.headline),
    ]
    return sum(parts) / len(parts)


class Extractor:
    def __init__(self, llm: LLMService, prompt: Prompt):
        self.llm = llm
        self.prompt = prompt

    def extract(
        self,
        doc: ExtractedDocument,
        findings: list[Finding],
        corrections: list[Correction] | None = None,
        today: date | None = None,
    ) -> ExtractionOutcome:
        text = doc.text
        deid = deidentify(text)
        result = self.llm.run(
            operation="cv_extraction",
            prompt=self.prompt,
            data=deid.sanitized,
            output_model=ExtractedProfile,
            tier=ModelTier.FAST,
            max_tokens=MAX_TOKENS,
            system_suffix=corrections_guidance(corrections or []),
            use_cache=True,
        )
        return build_outcome(doc, findings, deid, result.value, result, today)


def build_outcome(
    doc, findings, deid, extracted: ExtractedProfile, result, today=None
) -> ExtractionOutcome:
    """Turn the model's answer into the stored profile. Pure code; separated for tests."""
    restore = deid.sanitized.restore
    locator = SpanLocator(doc)
    stats = {"total": 0, "found": 0}

    def located(item, cls):
        data = item.model_dump()
        for key, value in data.items():
            if isinstance(value, str):
                data[key] = restore(value)
            elif isinstance(value, list):
                data[key] = [restore(v) if isinstance(v, str) else v for v in value]
        span = locator.locate(data["evidence"])
        stats["total"] += 1
        stats["found"] += span is not None
        return cls(**data, span=span)

    experiences = [located(x, Experience) for x in extracted.experiences]
    enrich_experiences(experiences, today)
    skills = [located(x, Skill) for x in extracted.skills]
    for s in skills:
        s.last_used_year = skill_recency(s.name, experiences, today)
    profile = CandidateProfile(
        headline=restore(extracted.headline) if extracted.headline else None,
        city=extracted.city,
        country=extracted.country,
        mobility=extracted.mobility,
        work_authorization=extracted.work_authorization,
        availability=extracted.availability,
        expected_salary=extracted.expected_salary,
        experiences=experiences,
        education=[located(x, Education) for x in extracted.education],
        skills=skills,
        languages=[located(x, Language) for x in extracted.languages],
        certifications=[located(x, Certification) for x in extracted.certifications],
        projects=[located(x, Item) for x in extracted.projects],
        awards=[located(x, Item) for x in extracted.awards],
        publications=[located(x, Item) for x in extracted.publications],
        volunteering=[located(x, Item) for x in extracted.volunteering],
        derived=compute_metrics(experiences, today),
        model_confidence=max(0.0, min(1.0, extracted.confidence)),
        notes=[restore(n) for n in extracted.notes],
    )
    found_ratio = stats["found"] / stats["total"] if stats["total"] else 0.0
    confidence = round(
        0.35 * text_reliability(doc)
        + 0.35 * found_ratio
        + 0.2 * profile.model_confidence
        + 0.1 * _completeness(extracted),
        3,
    )
    reasons: list[str] = []
    if confidence < REVIEW_THRESHOLD:
        reasons.append("low_confidence")
    if is_flagged(findings):
        reasons.append("injection_suspected")
    if stats["found"] < stats["total"]:
        reasons.append("unverified_evidence")
    if not stats["total"]:
        reasons.append("nothing_extracted")
    return ExtractionOutcome(
        profile=profile,
        identity=deid.identity,
        language=detect_language(doc.text),
        confidence=confidence,
        review_reasons=reasons,
        evidence_total=stats["total"],
        evidence_found=stats["found"],
        run_id=result.run_id,
        model=result.model,
        prompt_version=result.prompt_version,
        cached=result.cached,
        cost_usd=result.cost_usd,
        findings=findings,
    )
