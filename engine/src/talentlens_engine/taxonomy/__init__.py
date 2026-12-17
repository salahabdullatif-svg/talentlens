"""Taxonomies (ISCO-08 occupations, skills, countries/regions, languages, industries) and a
phrase matcher over Arabic, English and French text.

The data files live in /taxonomies (bundled with the sidecar). Matching works on
`match_key`-normalized tokens, so Arabic letter variants, diacritics, Latin accents and
case do not matter. Arabic clitics (و، ب، ل، ف، ال) in front of a word are tolerated.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ..text.arabic import match_key

_TOKEN = re.compile(r"[\w#+&./'-]+")
_ARABIC = re.compile("[\u0600-\u06ff]")
# Longest first. Applied to the first token of a phrase only.
_AR_PREFIXES = ("وبال", "وال", "بال", "فال", "كال", "لل", "ال", "و", "ب", "ل", "ف")

# Too short or too common in ordinary prose to be found in free text; they still match a
# field that holds exactly the skill name ("R", "Go", "Word").
_AMBIGUOUS = {
    "r",
    "c",
    "go",
    "word",
    "safe",
    "lean",
    "ux",
    "ml",
    "qa",
    "qs",
    "ts",
    "js",
    "py",
    "node",
    "rest",
    "express",
    "spark",
    "hive",
    "ias",
    "sem",
    "dba",
    "bdm",
    "sre",
    "daf",
    "kanban",
    "rails",
    "inventor",
    "touch",
    "alfa",
    "du",
    "ey",
    "un",
    "e&",
    "us",
    "eu",
    "uk",
    "power",
}


def tokens(text: str) -> list[str]:
    out = []
    for t in _TOKEN.findall(match_key(text)):
        t = t.strip("'-/")
        if t.endswith(".") and not t.startswith("."):
            t = t.rstrip(".")
        if t.startswith(".") and not re.match(r"\.[a-z]", t):
            t = t.lstrip(".")
        if t:
            out.append(t)
    return out


def _strip_clitic(token: str) -> list[str]:
    if not _ARABIC.match(token):
        return []
    return [
        token[len(p) :] for p in _AR_PREFIXES if token.startswith(p) and len(token) - len(p) >= 2
    ]


def lemma(token: str) -> str | None:
    """Rough singular of a plural word (fallback only, tried after the exact form)."""
    if _ARABIC.match(token):
        for suffix in ("ون", "ين", "ات"):
            if token.endswith(suffix) and len(token) - len(suffix) >= 3:
                return token[: -len(suffix)]
        if token.endswith(("و", "ي")) and len(token) >= 4:  # construct: مهندسو، محللي
            return token[:-1]
        return None
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("s") and not token.endswith("ss") and len(token) > 3:
        return token[:-1]
    if token.endswith("x") and len(token) > 4:  # French: travaux -> travail is rare; skip
        return None
    return None


def _window_keys(window: list[str]) -> list[tuple[str, ...]]:
    keys = [tuple(window)]
    keys += [(v, *window[1:]) for v in _strip_clitic(window[0])]
    first, last = lemma(window[0]), lemma(window[-1])
    if first:
        keys.append((first, *window[1:]))
        keys += [(v, *window[1:]) for v in _strip_clitic(first)]
    if last and len(window) > 1:
        keys.append((*window[:-1], last))
        if first:
            keys.append((first, *window[1:-1], last))
    elif last and len(window) == 1 and last != first:
        keys.append((last,))
    return keys


def find_taxonomies_dir(explicit: Path | None = None) -> Path:
    if explicit:
        return explicit
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle and (Path(bundle) / "taxonomies").is_dir():
        return Path(bundle) / "taxonomies"
    for parent in Path(__file__).resolve().parents:
        if (parent / "taxonomies").is_dir() and (parent / "engine").is_dir():
            return parent / "taxonomies"
    raise FileNotFoundError("taxonomies directory not found")


@dataclass
class Hit:
    target: str  # id/code of the matched entry
    start: int  # token index
    end: int  # exclusive
    alias: str


@dataclass
class PhraseIndex:
    """Maps normalized alias token tuples to a target id."""

    entries: dict[tuple[str, ...], str] = field(default_factory=dict)
    max_len: int = 1

    def add(self, alias: str, target: str) -> None:
        key = tuple(tokens(alias))
        if not key:
            return
        self.entries.setdefault(key, target)
        if _ARABIC.match(key[0]) and key[0].startswith("ال") and len(key[0]) > 3:
            self.entries.setdefault((key[0][2:], *key[1:]), target)  # without the article
        self.max_len = max(self.max_len, len(key))

    def find(self, text: str | list[str], free_text: bool = True) -> list[Hit]:
        """Longest non-overlapping matches, left to right. With `free_text`, ambiguous
        short aliases are skipped."""
        toks = tokens(text) if isinstance(text, str) else text
        hits: list[Hit] = []
        i = 0
        while i < len(toks):
            found = None
            for n in range(min(self.max_len, len(toks) - i), 0, -1):
                window = toks[i : i + n]
                for key in _window_keys(window):
                    target = self.entries.get(key)
                    if target is None:
                        continue
                    alias = " ".join(key)
                    if free_text and alias in _AMBIGUOUS:
                        continue
                    if found is None or (
                        found.target.startswith("isco:") and not target.startswith("isco:")
                    ):
                        found = Hit(target, i, i + n, alias)  # a specific role beats a unit
                    if not target.startswith("isco:"):
                        break
                if found:
                    break
            if found:
                hits.append(found)
                i = found.end
            else:
                i += 1
        return hits

    def exact(self, text: str) -> str | None:
        key = tokens(text)
        if not key:
            return None
        for k in _window_keys(key):
            if k in self.entries:
                return self.entries[k]
        return None


@dataclass
class Taxonomy:
    isco: dict
    roles: dict[str, dict]
    employer_groups: dict[str, dict]
    skills: dict[str, dict]
    skill_groups: dict[str, dict]
    countries: dict[str, dict]
    regions: dict[str, dict]
    languages: dict[str, dict]
    industries: dict[str, dict]
    occupation_index: PhraseIndex  # title phrase -> role id, or "isco:<code>"
    employer_group_index: PhraseIndex  # "big four" -> group id
    employer_index: PhraseIndex  # employer name -> group id
    skill_index: PhraseIndex
    country_index: PhraseIndex  # country names and cities -> ISO code
    region_index: PhraseIndex
    language_index: PhraseIndex
    industry_index: PhraseIndex
    version: str

    @property
    def units(self) -> dict[str, dict]:
        return {u["code"]: u for u in self.isco["units"]}

    def role_isco(self, target: str) -> str:
        return target[5:] if target.startswith("isco:") else self.roles[target]["isco"]

    def occupation_label(self, code: str, lang: str = "en") -> str | None:
        unit = self.units.get(code)
        if unit:
            return unit.get(lang) or unit["en"]
        sub = self.isco["sub_major"].get(code[:2])
        return (sub.get(lang) or sub["en"]) if sub else None

    def region_countries(self, region: str) -> list[str]:
        return list(self.regions.get(region, {}).get("countries", []))


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def load_taxonomy(root: str | None = None) -> Taxonomy:
    base = find_taxonomies_dir(Path(root) if root else None)
    isco = _load(base / "isco08.json")
    roles = _load(base / "roles.json")["roles"]
    sk = _load(base / "skills.json")
    geo = _load(base / "geo.json")
    ind = _load(base / "industries.json")

    occ = PhraseIndex()
    for role in roles:  # specific roles first: they win over a unit's generic aliases
        for alias in [role["en"], role["ar"], role["fr"], *role["aliases"]]:
            occ.add(alias, role["id"])
    for unit in isco["units"]:
        for alias in [unit["en"], *unit["aliases"]]:
            occ.add(alias, f"isco:{unit['code']}")

    skills_index = PhraseIndex()
    for s in sk["skills"]:
        for alias in [s["id"].replace("_", " "), s["en"], s.get("ar", ""), *s["aliases"]]:
            if alias:
                skills_index.add(alias, s["id"])

    country_index = PhraseIndex()
    for c in geo["countries"]:
        for alias in [c["en"], c["ar"], c["fr"], *c["aliases"]]:
            country_index.add(alias, c["code"])
    for c in geo["countries"]:  # cities after names, so a name always wins
        for city in c["cities"]:
            country_index.add(city, c["code"])

    region_index = PhraseIndex()
    for code, r in geo["regions"].items():
        for alias in [r["en"], r["ar"], r["fr"], *r["aliases"]]:
            region_index.add(alias, code)

    lang_index = PhraseIndex()
    for lg in geo["languages"]:
        for alias in [lg["en"], lg["ar"], lg["fr"], *lg["aliases"]]:
            lang_index.add(alias, lg["code"])

    industry_index = PhraseIndex()
    for i in ind["industries"]:
        for alias in [i["en"], i["ar"], i["fr"], *i["keywords"]]:
            industry_index.add(alias, i["id"])

    groups = ind.get("employer_groups", {})
    group_index, employer_index = PhraseIndex(), PhraseIndex()
    for gid, g in groups.items():
        for alias in [g["en"], g["ar"], g["fr"], *g["aliases"]]:
            group_index.add(alias, gid)
        for name in g["employers"]:
            employer_index.add(name, gid)

    version = ".".join(str(x["version"]) for x in (isco, sk, geo, ind)) + ".r1"
    return Taxonomy(
        isco=isco,
        roles={r["id"]: r for r in roles},
        employer_groups=groups,
        skills={s["id"]: s for s in sk["skills"]},
        skill_groups=sk["groups"],
        countries={c["code"]: c for c in geo["countries"]},
        regions=geo["regions"],
        languages={lg["code"]: lg for lg in geo["languages"]},
        industries={i["id"]: i for i in ind["industries"]},
        occupation_index=occ,
        employer_group_index=group_index,
        employer_index=employer_index,
        skill_index=skills_index,
        country_index=country_index,
        region_index=region_index,
        language_index=lang_index,
        industry_index=industry_index,
        version=version,
    )
