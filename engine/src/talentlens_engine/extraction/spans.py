"""Locate model-quoted evidence in the original CV text (Section 1, rule 5).

Offsets are computed by code against the extracted page text; the model only supplies
quotes. Exact match first, then match on a normalized copy (Arabic letter variants,
spacing), then a bounded fuzzy alignment. A quote that cannot be found is reported as
unverified, never silently accepted.
"""

from __future__ import annotations

from rapidfuzz import fuzz

from ..ingest.model import ExtractedDocument
from ..text.arabic import normalize_arabic, normalize_digits, strip_invisible
from .schema import SourceSpan

FUZZY_MIN = 88


def _norm_with_map(text: str) -> tuple[str, list[int]]:
    """Normalized text and, for each normalized char, its index in the original."""
    out: list[str] = []
    index: list[int] = []
    prev_space = False
    for i, ch in enumerate(text):
        c = normalize_digits(normalize_arabic(strip_invisible(ch))).casefold()
        if not c:
            continue
        if c.isspace():
            if prev_space:
                continue
            c = " "
            prev_space = True
        else:
            prev_space = False
        for cc in c:
            out.append(cc)
            index.append(i)
    return "".join(out), index


class SpanLocator:
    def __init__(self, doc: ExtractedDocument):
        self.pages = [(p.number, p.text, *_norm_with_map(p.text)) for p in doc.pages]

    def locate(self, quote: str) -> SourceSpan | None:
        quote = quote.strip()
        if len(quote) < 2:
            return None
        for number, text, _, _ in self.pages:
            pos = text.find(quote)
            if pos >= 0:
                return SourceSpan(page=number, start=pos, end=pos + len(quote), exact=True)
        nq, _ = _norm_with_map(quote)
        nq = nq.strip()
        for number, _text, ntext, index in self.pages:
            pos = ntext.find(nq)
            if pos >= 0:
                return SourceSpan(
                    page=number, start=index[pos], end=index[pos + len(nq) - 1] + 1, exact=False
                )
        if len(nq) < 8:
            return None
        best: tuple[float, int, int, int] | None = None
        for number, _text, ntext, index in self.pages:
            if not ntext:
                continue
            al = fuzz.partial_ratio_alignment(nq, ntext, score_cutoff=FUZZY_MIN)
            if al and (best is None or al.score > best[0]):
                best = (
                    al.score,
                    number,
                    index[al.dest_start],
                    index[max(al.dest_start, al.dest_end - 1)] + 1,
                )
        if best:
            return SourceSpan(page=best[1], start=best[2], end=best[3], exact=False)
        return None
