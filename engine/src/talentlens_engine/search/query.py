"""Search request model and the power-user boolean syntax.

Boolean syntax (both languages):
    python AND (spark OR airflow) NOT php
    "data engineer" -intern            phrase, exclusion with a leading minus
    بايثون أو جافا ليس php             أو = OR, ليس / بدون = NOT
    title:"finance manager" skill:ifrs  restrict a term to titles or skills
    analy*                              prefix
Juxtaposed terms are ANDed. Anything the parser cannot read is searched as plain words, so
a query never fails with a syntax error.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from ..taxonomy import _strip_clitic, tokens


class LanguageReq(BaseModel):
    code: str
    min_level: int = 0  # CEFR rank: 1 A1 … 6 C2, 7 native; 0 = listed


class Filters(BaseModel):
    roles: list[str] = Field(default_factory=list)  # any of
    isco: list[str] = Field(default_factory=list)  # code prefixes, any of
    skills_all: list[str] = Field(default_factory=list)
    skills_any: list[str] = Field(default_factory=list)
    min_years: float | None = None
    max_years: float | None = None
    seniority_min: int | None = None
    seniority_max: int | None = None
    countries: list[str] = Field(default_factory=list)  # ISO codes or region ids, any of
    country_scope: Literal["any", "current", "experience"] = "any"
    languages: list[LanguageReq] = Field(default_factory=list)  # all of
    education_min: int | None = None
    industries: list[str] = Field(default_factory=list)  # any of
    employer_groups: list[str] = Field(default_factory=list)  # any of
    tags: list[str] = Field(default_factory=list)  # all of
    pool_id: str | None = None
    active_within_years: int | None = None

    def is_empty(self) -> bool:
        return self == Filters()


class SearchQuery(BaseModel):
    text: str = ""  # keyword / boolean
    semantic: str = ""  # meaning-based ranking (needs the local embedding model)
    filters: Filters = Field(default_factory=Filters)
    sort: Literal["relevance", "recent", "experience"] = "relevance"
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0)


# --- boolean text → FTS5 -----------------------------------------------------------------

_LEX = re.compile(
    r'\s*(?:(?P<field>title|skill|titles|skills)\s*:)?\s*(?:"(?P<phrase>[^"]*)"|(?P<paren>[()])|(?P<word>[^\s()"]+))'
)
_OR = {"or", "|", "أو", "او", "ou"}
_NOT = {"not", "ليس", "بدون", "sauf"}
_AND = {"and", "&&", "و", "et"}
_COLUMNS = {"title": "titles", "titles": "titles", "skill": "skills", "skills": "skills"}


class _Node:
    pass


class _Term(_Node):
    def __init__(self, words: list[str], prefix: bool, column: str | None):
        self.words, self.prefix, self.column = words, prefix, column

    def fts(self) -> str:
        # The index stores every Arabic word with and without its clitic prefixes, so a
        # query word matches either way when it is tried in all of its forms.
        if len(self.words) == 1 and not self.prefix:
            forms = [self.words[0], *_strip_clitic(self.words[0])]
            expr = " OR ".join(f'"{f}"' for f in dict.fromkeys(forms))
            expr = f"({expr})" if len(forms) > 1 else expr
        else:
            expr = '"' + " ".join(self.words).replace('"', "") + '"' + ("*" if self.prefix else "")
        return f"{self.column} : {expr}" if self.column else expr

    def words_for_display(self) -> list[str]:
        return [" ".join(self.words)]


class _Op(_Node):
    def __init__(self, op: str, items: list[_Node]):
        self.op, self.items = op, items

    def fts(self) -> str:
        inner = f" {self.op} ".join(i.fts() for i in self.items)
        return f"({inner})" if len(self.items) > 1 else inner

    def words_for_display(self) -> list[str]:
        items = self.items[:1] if self.op == "NOT" else self.items
        return [w for i in items for w in i.words_for_display()]


def _lex(text: str) -> list[tuple[str, str, str | None]]:
    out: list[tuple[str, str, str | None]] = []
    pos = 0
    while pos < len(text):
        m = _LEX.match(text, pos)
        if not m or m.end() == pos:
            break
        pos = m.end()
        column = _COLUMNS.get((m.group("field") or "").lower())
        if m.group("phrase") is not None:
            out.append(("term", m.group("phrase"), column))
        elif m.group("paren"):
            out.append(("paren", m.group("paren"), None))
        elif m.group("word"):
            w = m.group("word")
            low = w.lower()
            if low in _OR:
                out.append(("or", w, None))
            elif low in _NOT:
                out.append(("not", w, None))
            elif low in _AND:
                continue
            elif w.startswith("-") and len(w) > 1:
                out.append(("not", "-", None))
                out.append(("term", w[1:], column))
            else:
                out.append(("term", w, column))
    return out


class _Parser:
    def __init__(self, toks: list[tuple[str, str, str | None]]):
        self.toks, self.i = toks, 0

    def peek(self) -> tuple[str, str, str | None] | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def parse_or(self) -> _Node | None:
        items = [x for x in [self.parse_and()] if x]
        while (t := self.peek()) and t[0] == "or":
            self.i += 1
            if (x := self.parse_and()) is not None:
                items.append(x)
        if not items:
            return None
        return items[0] if len(items) == 1 else _Op("OR", items)

    def parse_and(self) -> _Node | None:
        positives: list[_Node] = []
        negatives: list[_Node] = []
        while (t := self.peek()) and t[0] not in ("or",) and t != ("paren", ")", None):
            negate = False
            if t[0] == "not":
                negate = True
                self.i += 1
                if not self.peek():
                    break
            node = self.parse_atom()
            if node is None:
                continue
            (negatives if negate else positives).append(node)
        if not positives:
            return None  # FTS5 cannot evaluate a pure NOT; negatives alone are dropped
        node: _Node = positives[0] if len(positives) == 1 else _Op("AND", positives)
        for n in negatives:
            node = _Op("NOT", [node, n])
        return node

    def parse_atom(self) -> _Node | None:
        t = self.peek()
        if t is None:
            return None
        self.i += 1
        if t == ("paren", "(", None):
            inner = self.parse_or()
            if (c := self.peek()) and c == ("paren", ")", None):
                self.i += 1
            return inner
        if t[0] == "term":
            raw = t[1]
            prefix = raw.endswith("*")
            words = tokens(raw.rstrip("*"))
            if not words:
                return None
            return _Term(words, prefix and len(words) == 1, t[2])
        return None


class ParsedText(BaseModel):
    fts: str | None  # FTS5 MATCH expression for the positive part, None when there is none
    exclude: str | None = None  # a query made only of exclusions ("-intern"): MATCH to drop
    terms: list[str]  # positive terms, for highlighting


def parse_boolean(text: str) -> ParsedText:
    text = text.strip()
    if not text:
        return ParsedText(fts=None, terms=[])
    lexed = _lex(text)
    tree = _Parser(lexed).parse_or()
    if tree is None:
        negated = [
            _Term(words, False, col)
            for (kind, raw, col), prev in zip(lexed, [None, *lexed], strict=False)
            if kind == "term" and prev and prev[0] == "not" and (words := tokens(raw))
        ]
        if negated:
            return ParsedText(fts=None, exclude=_Op("OR", negated).fts(), terms=[])
        return ParsedText(fts=None, terms=[])
    terms = tree.words_for_display() if isinstance(tree, (_Op, _Term)) else []
    return ParsedText(fts=tree.fts(), terms=terms)
