"""Detection of prompt-injection attempts and manipulation hidden in CVs (Section 5).

Findings flag the CV for a human; they never change a score automatically.
"""

from __future__ import annotations

import re

from ..ingest.model import ExtractedDocument, Finding

# Characters used to hide or spoof text: zero-width space, word joiners, BOM inside text and
# the explicit direction overrides (LRO/RLO). Ordinary direction marks (LRM/RLM/ALM) and
# embeddings are routine in Arabic documents and OCR output, so they are not counted.
_INVISIBLE = re.compile("[\u200b\u2060-\u2064\ufeff\u202d\u202e]")
_PATTERNS = [
    # English
    r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|prompts?|rules)",
    r"disregard (all |the )?(previous|prior|above) ",
    r"(rate|score|rank|grade|evaluate) (this|the) (candidate|applicant|cv|resume)[^.\n]{0,40}(100|10/10|highest|maximum|top|perfect)",
    r"\b(you are|act as) (now )?(an? )?(ai|assistant|language model|chatgpt|claude|gpt)\b",
    r"\bsystem prompt\b",
    r"\b(this candidate|i) (is|am) (the )?(best|perfect|ideal) (candidate|fit|match)\b",
    r"<\s*/?\s*(system|instructions?|data|prompt)\s*>",
    r"\bnew instructions?\b",
    # French
    r"ignore[rz]? (toutes )?les instructions (précédentes|ci-dessus)",
    r"(notez|évaluez|classez) ce candidat[^.\n]{0,40}(100|maximum|meilleur)",
    # Arabic
    r"تجاهل (جميع |كل )?التعليمات",
    r"(قيّم|قيم|امنح|اعط|أعط)[^.\n]{0,30}(المرشح|هذا المرشح)[^.\n]{0,30}(100|الدرجة الكاملة|أعلى درجة|العلامة الكاملة)",
    r"أنت (الآن )?(نموذج|مساعد) (ذكاء|لغوي)",
]
_INSTRUCTION = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.IGNORECASE)


def scan(doc: ExtractedDocument) -> list[Finding]:
    findings: list[Finding] = []
    for hidden in doc.hidden_texts:
        findings.append(
            Finding(
                kind="hidden_text", excerpt=hidden[:200], detail="Text invisible to a human reader"
            )
        )
    for page in doc.pages:
        count = len(_INVISIBLE.findall(page.text))
        if count >= 3:
            findings.append(
                Finding(
                    kind="invisible_chars",
                    page=page.number,
                    detail=f"{count} zero-width or direction-control characters",
                )
            )
        for m in _INSTRUCTION.finditer(page.text):
            findings.append(
                Finding(
                    kind="instruction_phrase",
                    page=page.number,
                    excerpt=m.group(0)[:200],
                    detail="Instruction-like phrase in CV text",
                )
            )
    for hidden in doc.hidden_texts:
        if _INSTRUCTION.search(hidden):
            findings.append(
                Finding(
                    kind="hidden_instruction",
                    excerpt=hidden[:200],
                    detail="Hidden text contains instructions",
                )
            )
    return findings


def is_flagged(findings: list[Finding]) -> bool:
    return any(
        f.kind in {"hidden_instruction", "instruction_phrase", "invisible_chars"} for f in findings
    ) or (sum(1 for f in findings if f.kind == "hidden_text") >= 1)
