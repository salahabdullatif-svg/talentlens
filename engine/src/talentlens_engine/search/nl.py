"""Natural-language search (Arabic, English, French) → structured filters + ranking text.

Two interpreters produce the same `Interpretation`:
- `interpret_rules`: deterministic, local, instant (works in Local-only mode);
- `interpret_ai`: the `nl_to_filter` prompt for phrasings the rules miss; its free-text
  answer is mapped to taxonomy ids locally, so the model never invents an id.
Both refuse to turn protected attributes (age, gender, nationality, religion, marital
status, health) into filters: such words are reported back as ignored (Section 4).
The recruiter sees every interpreted filter as a chip and can remove or edit it.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..taxonomy import Taxonomy, _strip_clitic, load_taxonomy, tokens
from ..taxonomy.classify import CEFR_RANK
from ..text.arabic import match_key
from .query import Filters, LanguageReq, SearchQuery


class Chip(BaseModel):
    kind: str  # role | isco | skill | years | seniority | country | language | education |
    #            industry | employer_group | ignored
    value: Any
    source: str  # the words of the query it came from


class Interpretation(BaseModel):
    query: SearchQuery
    chips: list[Chip]
    remainder: str  # words not turned into a filter
    method: Literal["rules", "ai"]
    ignored: list[str] = Field(default_factory=list)  # protected-attribute phrases
    model: str | None = None
    cached: bool = False


# --- number words -----------------------------------------------------------------------

_NUM_WORDS = {
    # en
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    # fr
    "un": 1,
    "une": 1,
    "deux": 2,
    "trois": 3,
    "quatre": 4,
    "cinq": 5,
    "sept": 7,
    "huit": 8,
    "neuf": 9,
    "dix": 10,
    "douze": 12,
    "quinze": 15,
    "vingt": 20,
    # ar (after match_key: ta marbuta → ha)
    "واحد": 1,
    "واحده": 1,
    "سنتين": 2,
    "سنتان": 2,
    "عامين": 2,
    "ثلاث": 3,
    "ثلاثه": 3,
    "اربع": 4,
    "اربعه": 4,
    "خمس": 5,
    "خمسه": 5,
    "ست": 6,
    "سته": 6,
    "سبع": 7,
    "سبعه": 7,
    "ثمان": 8,
    "ثماني": 8,
    "ثمانيه": 8,
    "تسع": 9,
    "تسعه": 9,
    "عشر": 10,
    "عشره": 10,
}
_YEAR_UNIT = r"(?:years?|yrs?|ans?|annees?|سنوات|سنه|سنين|اعوام|عام|عاما)"
_NUM = r"(\d+(?:[.,]\d+)?|" + "|".join(sorted(_NUM_WORDS, key=len, reverse=True)) + r")"
_MORE = r"(?:more than|over|above|greater than|plus de|plus d'|اكثر من|ما يزيد عن|ما يزيد على|تزيد عن|فوق)"
_LEAST = r"(?:at least|minimum|min|a minimum of|au moins|au minimum|على الاقل|لا تقل عن|لا يقل عن|حد ادنى)"
_LESS = r"(?:less than|under|below|fewer than|moins de|اقل من|دون)"
_MOST = r"(?:at most|up to|maximum|max|jusqu'a|au plus|حتى|بحد اقصى|لا تزيد عن)"
_AGE = r"(?:old|of age|age|aged|d'age|ans d'age|من العمر|عمر|العمر|عمره|عمرها|سن)"


def _num(text: str) -> float:
    text = text.replace(",", ".")
    return float(_NUM_WORDS.get(text, text)) if text in _NUM_WORDS else float(text)


# --- protected attributes ----------------------------------------------------------------

_PROTECTED = [
    r"\b(?:male|female|men|women|man|woman|gender|ladies|gentlemen|homme|hommes|femme|femmes"
    r"|ذكر|ذكور|انثى|اناث|رجال|نساء|سيدات|شباب|فتيات|شابات)\b",
    r"\b(?:married|single|divorced|widowed|unmarried|marie|mariee|celibataire|متزوج|متزوجه"
    r"|متزوجات|متزوجين|متزوجون|اعزب|عزاب|عزباء|مطلق|مطلقه|مطلقات|ارمل|ارمله|ارامل)\b",
    r"\b(?:muslim|muslims|christian|christians|sunni|shia|shiite|druze|jewish|catholic"
    r"|orthodox|maronite|musulmans?|musulmanes?|chretiens?|chretiennes?|مسلم|مسلمه|مسلمين|مسلمون|مسلمات"
    r"|مسيحي|مسيحيه|مسيحيين|مسيحيون|سني|شيعي|شيعه|درزي|دروز|يهودي|يهود"
    r"|ماروني|كاثوليك|ارثوذكس)\b",
    r"\b(?:nationality|nationals?|citizens?|citizenship|ethnicity|race|nationalite|جنسيه"
    r"|الجنسيه|مواطن|مواطنين|عرق)\b",
    r"\b(?:lebanese|saudis|emirati|emiratis|qatari|kuwaiti|bahraini|omani|jordanian|syrian"
    r"|palestinian|egyptian|iraqi|libanais|libanaise|لبناني|لبنانيه|لبنانيين|سعوديين|اماراتي"
    r"|اماراتيين|قطري|كويتي|بحريني|عماني|اردني|سوري|فلسطيني|مصري|عراقي)\b",
    r"\b(?:disabled|disability|pregnant|pregnancy|handicap|handicape|enceinte|حامل|اعاقه|معاق)\b",
    r"\b(?:young|younger|old|older|age|aged|يافع|شاب|شابه|كبير السن|عمر)\b",
    rf"(?:{_LESS}|{_MORE}|{_MOST}|{_LEAST}|between|entre|بين)?\s*{_NUM}\s*(?:-|to|a|و|الى)?\s*{_NUM}?\s*{_YEAR_UNIT}?\s*{_AGE}\b",
    r"\b(?:born|nee?|nes|nees|مواليد|مولود|مولودين)\s+(?:in|en|عام|after|before|since|apres|avant|depuis|بعد|قبل|منذ)?\s*(?:عام\s*)?\d{4}\b",
    rf"(?:\bages?d?\b|\bages?\b|اعمار\w*|\bعمر\w*|\bسن\b)\s*(?:{_LESS}|{_MORE}|{_MOST}|{_LEAST}|between|entre|بين|من)?\s*{_NUM}(?:\s*(?:-|to|a|و|الى)\s*{_NUM})?\s*{_YEAR_UNIT}?",
]


def _protected_spans(norm: str) -> list[tuple[int, int]]:
    spans = []
    for rx in _PROTECTED:
        for m in re.finditer(rx, norm):
            if m.group(0).strip():
                spans.append(m.span())
    return spans


# --- other cue words ---------------------------------------------------------------------

_SENIOR = r"\b(?:senior|seniors|experienced|expert|experts|confirme|confirmes|خبير|خبراء|اول|ذوي الخبره|ذو خبره|متمرس|متمرسين)\b"
_JUNIOR = r"\b(?:junior|juniors|entry level|entry-level|debutant|debutants|مبتدئ|مبتدئين)\b"
_GRAD = r"\b(?:fresh graduates?|new graduates?|recent graduates?|jeunes? diplomes?|حديثي التخرج|حديث التخرج|خريجين جدد|خريج جديد)\b"
_MANAGERIAL = r"\b(?:managers?|management level|managerial|cadres?|مدراء|مديرين|مدير|اداريين)\b"
_EDU = [
    (6, r"\b(?:phd|ph\.d|doctorate|doctoral|doctorat|دكتوراه|دكتوراة)\b"),
    (5, r"\b(?:masters?|master's|mba|msc|m\.sc|ma|ماجستير|ماستر)\b"),
    (
        4,
        r"\b(?:bachelors?|bachelor's|bsc|b\.sc|ba|degree|licence|بكالوريوس|اجازه جامعيه|شهاده جامعيه)\b",
    ),
]
_FLUENT = r"(?:fluent|fluently|fluency|excellent|proficient|proficiency|courant|couramment|bilingue|bilingual|بطلاقه|ممتاز|متمكن)"
_GOOD = r"(?:good|very good|bon|bonne|جيد|جيده|يجيد|يجيدون|يتقن|يتقنون|يتحدث|يتحدثون|speaks?|speaking|parle|parlant|maitrise)"
_NATIVE = r"(?:native|mother tongue|langue maternelle|لغه ام|اللغه الام)"
_CURRENT = r"(?:based in|living in|located in|resident in|residing in|currently in|base a|basee a|residant|مقيم في|مقيمين في|يقيم في|يقيمون في|المقيمين في|متواجد في)"
_EXPERIENCE_IN = (
    r"(?:experience in|worked in|work experience in|experience en|خبره في|عمل في|عملوا في)"
)
_OR = {"or", "ou", "او", "أو"}
_STOP = set(
    "a an the with and or of in at for who whose having has have know knows knowing that "
    "speak speaks speaking experience experienced years year yrs candidates candidate people "
    "profiles profile looking need needs want find show me all any some from to on as "
    "de des du la le les et ou avec en a dans pour qui ans annees experience candidats "
    "في من على الى ذوي ذو الذين اللذين التي الذي مع و او بخبره خبره سنوات سنه عام اعوام "
    "يجيدون يجيد يتقنون يتقن يعرفون يعرف مرشحين مرشح ابحث اريد اعرض لدى لديهم لديه عن بين "
    "background based located degree d'experience حاصل حاصلين حاصله خلفيه".split()
)


def _cefr_for(norm: str, end: int) -> int:
    """Level asked for a language ending at `end`, from the words just before it."""
    before = norm[max(0, end - 60) : end]
    after = norm[end : end + 25]
    if re.search(_NATIVE, before + " " + after):
        return CEFR_RANK["native"]
    if re.search(_FLUENT, before + " " + after):
        return CEFR_RANK["C1"]
    if re.search(_GOOD, before):
        return CEFR_RANK["B2"]
    return 0


def interpret_rules(query: str, tax: Taxonomy | None = None) -> Interpretation:
    tax = tax or load_taxonomy()
    norm = match_key(query)
    f = Filters()
    chips: list[Chip] = []
    consumed: list[tuple[int, int]] = []  # character spans of `norm` already used

    def free(a: int, b: int) -> bool:
        return all(b <= x or a >= y for x, y in consumed)

    def use(a: int, b: int) -> None:
        consumed.append((a, b))

    ignored: list[str] = []
    for a, b in sorted(_protected_spans(norm), key=lambda s: (s[0], -s[1])):  # longest first
        if free(a, b):
            use(a, b)
            ignored.append(norm[a:b].strip())
            chips.append(
                Chip(kind="ignored", value="protected_attribute", source=norm[a:b].strip())
            )

    # Years of experience.
    patterns = [
        (
            rf"(?:between|entre|بين|من)\s*{_NUM}\s*(?:and|to|-|et|a|و|الى|حتى)\s*{_NUM}\s*{_YEAR_UNIT}",
            "range",
        ),
        (rf"{_NUM}\s*(?:-|to|a|الى)\s*{_NUM}\s*{_YEAR_UNIT}", "range"),
        (rf"{_MORE}\s*{_NUM}\s*{_YEAR_UNIT}", "more"),
        (rf"{_LEAST}\s*{_NUM}\s*{_YEAR_UNIT}", "least"),
        (rf"{_LESS}\s*{_NUM}\s*{_YEAR_UNIT}", "less"),
        (rf"{_MOST}\s*{_NUM}\s*{_YEAR_UNIT}", "most"),
        (rf"{_NUM}\s*\+\s*{_YEAR_UNIT}|{_NUM}\s*{_YEAR_UNIT}\s*\+", "least"),
        (
            rf"{_NUM}\s*{_YEAR_UNIT}\s*(?:or more|and more|and above|plus|ou plus|او اكثر|فاكثر|فما فوق)",
            "least",
        ),
        (
            rf"(?<![\d.])({_NUM[1:-1]})\s*{_YEAR_UNIT}(?:\s*(?:of\s+)?(?:experience|d'experience|خبره|من الخبره))?",
            "least",
        ),
    ]
    for rx, kind in patterns:
        for m in re.finditer(rx, norm):
            if not free(*m.span()):
                continue
            nums = [g for g in m.groups() if g]
            try:
                values = [_num(n) for n in nums]
            except ValueError:
                continue
            if kind == "range" and len(values) >= 2:
                f.min_years, f.max_years = min(values[:2]), max(values[:2])
            elif kind == "more":
                f.min_years = values[0] + 1 / 12
            elif kind == "least":
                f.min_years = values[0]
            elif kind == "less":
                f.max_years = values[0] - 1 / 12
            elif kind == "most":
                f.max_years = values[0]
            use(*m.span())
            chips.append(
                Chip(
                    kind="years",
                    value={"min": f.min_years, "max": f.max_years},
                    source=m.group(0).strip(),
                )
            )
            break

    # Fresh graduates / seniority words.
    if (m := re.search(_GRAD, norm)) and free(*m.span()):
        f.max_years = 1 if f.max_years is None else min(f.max_years, 1)
        use(*m.span())
        chips.append(
            Chip(kind="years", value={"min": f.min_years, "max": f.max_years}, source=m.group(0))
        )

    # Token-level matching on what is left (roles, skills, languages, places…).
    toks_with_pos = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[\w#+&./'-]+", norm)]
    tok_list = [t for t, _, _ in toks_with_pos]

    def hits_of(index, kind: str):
        out = []
        for h in index.find(tok_list):
            a, b = toks_with_pos[h.start][1], toks_with_pos[h.end - 1][2]
            if free(a, b):
                out.append((h, a, b))
        return out

    for h, a, b in hits_of(tax.employer_group_index, "employer_group"):
        f.employer_groups.append(h.target)
        use(a, b)
        chips.append(Chip(kind="employer_group", value=h.target, source=norm[a:b]))

    senior_in_title = False
    for h, a, b in hits_of(tax.occupation_index, "role"):
        senior_in_title = senior_in_title or bool(re.search(_SENIOR, norm[a:b]))
        if h.target.startswith("isco:"):
            f.isco.append(h.target[5:])
            chips.append(Chip(kind="isco", value=h.target[5:], source=norm[a:b]))
        else:
            f.roles.append(h.target)
            chips.append(Chip(kind="role", value=h.target, source=norm[a:b]))
        use(a, b)

    if senior_in_title:  # "senior accountants": the level was part of the matched title
        f.seniority_min = 3
        chips.append(Chip(kind="seniority", value={"min": 3}, source="senior"))
    elif (m := re.search(_SENIOR, norm)) and free(*m.span()):
        f.seniority_min = 3
        use(*m.span())
        chips.append(Chip(kind="seniority", value={"min": 3}, source=m.group(0)))
    elif (m := re.search(_JUNIOR, norm)) and free(*m.span()):
        f.seniority_max = 1
        use(*m.span())
        chips.append(Chip(kind="seniority", value={"max": 1}, source=m.group(0)))
    elif (m := re.search(_MANAGERIAL, norm)) and free(*m.span()):
        f.seniority_min = 4
        use(*m.span())
        chips.append(Chip(kind="seniority", value={"min": 4}, source=m.group(0)))

    skill_hits = hits_of(tax.skill_index, "skill")
    any_mode = False
    for (_, _, b1), (_, a2, _) in zip(skill_hits, skill_hits[1:], strict=False):
        between = set(tokens(norm[b1:a2]))
        if between & _OR:
            any_mode = True
    for h, a, b in skill_hits:
        (f.skills_any if any_mode else f.skills_all).append(h.target)
        use(a, b)
        chips.append(Chip(kind="skill", value=h.target, source=norm[a:b]))
    f.skills_all = list(dict.fromkeys(f.skills_all))
    f.skills_any = list(dict.fromkeys(f.skills_any))

    for h, a, b in hits_of(tax.language_index, "language"):
        level = _cefr_for(norm, a + (b - a))
        if h.target not in [lg.code for lg in f.languages]:
            f.languages.append(LanguageReq(code=h.target, min_level=level))
            chips.append(
                Chip(
                    kind="language", value={"code": h.target, "min_level": level}, source=norm[a:b]
                )
            )
        use(a, b)

    scope = "any"
    if re.search(_CURRENT, norm):
        scope = "current"
    elif re.search(_EXPERIENCE_IN + r"\s*\S+", norm):
        scope = "any"
    for h, a, b in hits_of(tax.region_index, "region"):
        f.countries.append(h.target)
        use(a, b)
        chips.append(Chip(kind="country", value=h.target, source=norm[a:b]))
    for h, a, b in hits_of(tax.country_index, "country"):
        if h.target not in f.countries:
            f.countries.append(h.target)
            chips.append(Chip(kind="country", value=h.target, source=norm[a:b]))
        use(a, b)
    if f.countries:
        f.country_scope = scope  # type: ignore[assignment]

    for level, rx in _EDU:
        if (m := re.search(rx, norm)) and free(*m.span()):
            f.education_min = level
            use(*m.span())
            chips.append(Chip(kind="education", value=level, source=m.group(0)))
            break

    for h, a, b in hits_of(tax.industry_index, "industry"):
        if h.target not in f.industries:
            f.industries.append(h.target)
            chips.append(Chip(kind="industry", value=h.target, source=norm[a:b]))
        use(a, b)

    remainder = " ".join(
        t
        for t, a, b in toks_with_pos
        if free(a, b)
        and t not in _STOP
        and not t.isdigit()
        and not re.fullmatch(f"{_FLUENT}|{_GOOD}|{_NATIVE}", t)
        and not any(v in _STOP for v in _strip_clitic(t))
    )
    return Interpretation(
        query=SearchQuery(semantic=query.strip(), filters=f),
        chips=chips,
        remainder=remainder,
        method="rules",
        ignored=ignored,
    )


# --- AI interpreter ----------------------------------------------------------------------

PROMPT_NAME = "nl_to_filter"
PROMPT_VERSION = 1


class AiLanguage(BaseModel):
    language: str
    level: Literal["any", "good", "fluent", "native"]


class AiFilters(BaseModel):
    """What the model returns: plain words, mapped to taxonomy ids locally."""

    occupations: list[str] = Field(description="Job titles or occupations asked for")
    skills: list[str]
    skills_mode: Literal["all", "any"]
    min_years: float | None
    max_years: float | None
    seniority: Literal["none", "junior", "senior", "manager", "director", "executive"]
    places: list[str] = Field(description="Countries, cities or regions")
    place_scope: Literal["any", "current", "experience"]
    languages: list[AiLanguage]
    education: Literal["none", "bachelor", "master", "doctorate"]
    industries: list[str]
    employer_groups: list[Literal["big_four"]]
    keywords: list[str] = Field(description="Remaining meaningful words")
    ignored_protected: list[str] = Field(
        description="Words asking for age, gender, nationality, religion, marital status or health"
    )


_SENIORITY_MIN = {"senior": 3, "manager": 4, "director": 5, "executive": 6}
_LEVEL = {
    "any": 0,
    "good": CEFR_RANK["B2"],
    "fluent": CEFR_RANK["C1"],
    "native": CEFR_RANK["native"],
}
_EDU_LEVEL = {"bachelor": 4, "master": 5, "doctorate": 6}


def from_ai(query: str, out: AiFilters, tax: Taxonomy | None = None) -> Interpretation:
    tax = tax or load_taxonomy()
    f = Filters()
    chips: list[Chip] = []
    unmapped: list[str] = []
    for occ in out.occupations:
        target = tax.occupation_index.exact(occ) or next(
            (h.target for h in tax.occupation_index.find(occ, free_text=False)), None
        )
        if target is None:
            unmapped.append(occ)
        elif target.startswith("isco:"):
            f.isco.append(target[5:])
            chips.append(Chip(kind="isco", value=target[5:], source=occ))
        else:
            f.roles.append(target)
            chips.append(Chip(kind="role", value=target, source=occ))
    for sk in out.skills:
        sid = tax.skill_index.exact(sk) or next(
            (h.target for h in tax.skill_index.find(sk, free_text=False)), None
        )
        if sid is None:
            unmapped.append(sk)
            continue
        (f.skills_any if out.skills_mode == "any" else f.skills_all).append(sid)
        chips.append(Chip(kind="skill", value=sid, source=sk))
    f.min_years, f.max_years = out.min_years, out.max_years
    if out.min_years is not None or out.max_years is not None:
        chips.append(
            Chip(kind="years", value={"min": out.min_years, "max": out.max_years}, source="")
        )
    if out.seniority == "junior":
        f.seniority_max = 1
        chips.append(Chip(kind="seniority", value={"max": 1}, source=out.seniority))
    elif out.seniority in _SENIORITY_MIN:
        f.seniority_min = _SENIORITY_MIN[out.seniority]
        chips.append(Chip(kind="seniority", value={"min": f.seniority_min}, source=out.seniority))
    for place in out.places:
        code = (
            tax.region_index.exact(place)
            or tax.country_index.exact(place)
            or next((h.target for h in tax.country_index.find(place, free_text=False)), None)
        )
        if code and code not in f.countries:
            f.countries.append(code)
            chips.append(Chip(kind="country", value=code, source=place))
        elif not code:
            unmapped.append(place)
    if f.countries:
        f.country_scope = out.place_scope
    for lg in out.languages:
        code = tax.language_index.exact(lg.language)
        if code:
            f.languages.append(LanguageReq(code=code, min_level=_LEVEL[lg.level]))
            chips.append(
                Chip(
                    kind="language",
                    value={"code": code, "min_level": _LEVEL[lg.level]},
                    source=lg.language,
                )
            )
    if out.education in _EDU_LEVEL:
        f.education_min = _EDU_LEVEL[out.education]
        chips.append(Chip(kind="education", value=f.education_min, source=out.education))
    for ind in out.industries:
        iid = tax.industry_index.exact(ind) or next(
            (h.target for h in tax.industry_index.find(ind, free_text=False)), None
        )
        if iid and iid not in f.industries:
            f.industries.append(iid)
            chips.append(Chip(kind="industry", value=iid, source=ind))
    for g in out.employer_groups:
        if g in tax.employer_groups:
            f.employer_groups.append(g)
            chips.append(Chip(kind="employer_group", value=g, source=g))
    for p in out.ignored_protected:
        chips.append(Chip(kind="ignored", value="protected_attribute", source=p))
    remainder = " ".join([*out.keywords, *unmapped])
    return Interpretation(
        query=SearchQuery(semantic=query.strip(), filters=f),
        chips=chips,
        remainder=remainder,
        method="ai",
        ignored=list(out.ignored_protected),
    )


def interpret_ai(query: str, llm, prompt) -> Interpretation:
    """Ask the fast model to read the query. Contact details in it (an e-mail or phone a
    recruiter pasted) are tokenized first, and the query travels as untrusted data."""
    from ..llm.provider import ModelTier
    from ..privacy.redact import Sanitizer

    result = llm.run(
        operation=PROMPT_NAME,
        prompt=prompt,
        data=Sanitizer().sanitize(query, {}),
        output_model=AiFilters,
        tier=ModelTier.FAST,
        max_tokens=1500,
        use_cache=True,
    )
    interp = from_ai(query, result.value)
    interp.model = result.model
    interp.cached = result.cached
    # Rules always run too: protected-attribute words they detect are ignored even if the
    # model missed them, and a filter must never be built from them.
    rules = interpret_rules(query)
    for word in rules.ignored:
        if word not in interp.ignored:
            interp.ignored.append(word)
            interp.chips.append(Chip(kind="ignored", value="protected_attribute", source=word))
    return interp
