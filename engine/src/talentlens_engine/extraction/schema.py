"""Candidate profile schemas.

`ExtractedProfile` is what the model returns (de-identified, every item with a verbatim
evidence quote). `CandidateProfile` is what TalentLens stores: the same content with
evidence located in the original text, normalized dates and code-computed metrics.
Protected attributes are never part of either; they live only in the identity table.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EducationLevel = Literal[
    "secondary", "vocational", "short_cycle", "bachelor", "master", "doctorate", "other", "unknown"
]
Cefr = Literal["A1", "A2", "B1", "B2", "C1", "C2", "native"]
SkillCategory = Literal["hard", "soft", "tool"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class XExperience(_Strict):
    title: str
    employer: str | None
    industry: str | None
    city: str | None
    country: str | None
    start: str | None = Field(description="Start date exactly as written in the CV")
    end: str | None = Field(description="End date as written, or the CV's word for 'present'")
    is_current: bool
    responsibilities: list[str]
    achievements: list[str] = Field(description="Only results with numbers or measurable outcomes")
    evidence: str = Field(
        description="Verbatim quote from the CV that shows this role (title line)"
    )


class XEducation(_Strict):
    degree: str
    level: EducationLevel
    field: str | None
    institution: str | None
    start: str | None
    end: str | None
    grade: str | None
    evidence: str


class XSkill(_Strict):
    name: str
    category: SkillCategory
    evidence: str


class XLanguage(_Strict):
    language: str
    level_as_written: str | None
    cefr: Cefr | None
    evidence: str


class XCertification(_Strict):
    name: str
    issuer: str | None
    date: str | None
    expiry: str | None
    evidence: str


class XItem(_Strict):
    title: str
    description: str | None
    date: str | None
    evidence: str


class ExtractedProfile(_Strict):
    name_token: str | None = Field(description="The [[NAME_n]] token of the candidate, if present")
    headline: str | None
    city: str | None
    country: str | None
    mobility: str | None = Field(description="Only if stated (e.g. willing to relocate)")
    work_authorization: str | None = Field(description="Only if stated")
    availability: str | None = Field(description="Only if stated (notice period, start date)")
    expected_salary: str | None = Field(description="Only if stated, as written")
    experiences: list[XExperience]
    education: list[XEducation]
    skills: list[XSkill]
    languages: list[XLanguage]
    certifications: list[XCertification]
    projects: list[XItem]
    awards: list[XItem]
    publications: list[XItem]
    volunteering: list[XItem]
    confidence: float = Field(description="0..1, how complete and unambiguous the CV text was")
    notes: list[str] = Field(description="Problems reading the CV (garbled text, ambiguous dates)")


# --- stored canonical profile ----------------------------------------------------------


class SourceSpan(BaseModel):
    page: int
    start: int  # character offsets within that page's text
    end: int
    exact: bool  # False when located by fuzzy matching


class Located(BaseModel):
    evidence: str
    span: SourceSpan | None  # None: the quote was not found in the CV (flag for review)


class Experience(XExperience, Located):
    model_config = ConfigDict(extra="ignore")
    start_ym: str | None = None  # "YYYY-MM" or "YYYY"
    end_ym: str | None = None
    duration_months: int | None = None
    seniority: int | None = None  # 0 intern … 6 executive (code heuristic)


class Education(XEducation, Located):
    model_config = ConfigDict(extra="ignore")


class Skill(XSkill, Located):
    model_config = ConfigDict(extra="ignore")
    last_used_year: int | None = None


class Language(XLanguage, Located):
    model_config = ConfigDict(extra="ignore")


class Certification(XCertification, Located):
    model_config = ConfigDict(extra="ignore")


class Item(XItem, Located):
    model_config = ConfigDict(extra="ignore")


class Gap(BaseModel):
    start_ym: str
    end_ym: str
    months: int


class DerivedMetrics(BaseModel):
    total_experience_months: int
    roles_count: int
    average_tenure_months: float | None
    longest_tenure_months: int | None
    progression_slope: float | None  # seniority levels gained per year
    gaps: list[Gap]  # > 6 months, flagged for review, never penalised
    overlaps: int  # pairs of concurrent roles (common for consultants; review only)
    first_job_year: int | None
    latest_activity_year: int | None


class CandidateProfile(BaseModel):
    headline: str | None
    city: str | None
    country: str | None
    mobility: str | None
    work_authorization: str | None
    availability: str | None
    expected_salary: str | None
    experiences: list[Experience]
    education: list[Education]
    skills: list[Skill]
    languages: list[Language]
    certifications: list[Certification]
    projects: list[Item]
    awards: list[Item]
    publications: list[Item]
    volunteering: list[Item]
    derived: DerivedMetrics
    model_confidence: float
    notes: list[str]
