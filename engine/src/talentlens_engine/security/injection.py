"""Detection of prompt-injection attempts and manipulation hidden in CVs (Section 5).

CV text is untrusted. Every prompt already encloses it as data; this module is the second
line: it finds text that tries to talk to the model, so the CV goes to a human first.
Findings flag the CV for review; they never change a score automatically.

Matching runs on a normalized copy of each line, which undoes the usual disguises:
Unicode compatibility forms (full-width, mathematical letters), zero-width and other
invisible characters, Cyrillic/Greek look-alike letters, Arabic diacritics and letter
variants, accents, leetspeak inside words (1gn0re), letters spaced or dotted apart
(i g n o r e), instructions smuggled in Unicode tag characters, and Base64-encoded text.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata

from ..ingest.model import ExtractedDocument, Finding
from ..text.arabic import normalize_arabic, normalize_digits

# Characters used to hide or spoof text: zero-width space, word joiners, BOM inside text and
# the explicit direction overrides (LRO/RLO). Ordinary direction marks (LRM/RLM/ALM),
# ZWJ/ZWNJ and embeddings are routine in Arabic documents and OCR output, so they are
# neither counted nor removed from the stored text.
_SPOOF = re.compile("[\u200b\u2060-\u2064\ufeff\u202d\u202e\u180e\u034f]")
# Unicode "tag" characters mirror ASCII but render as nothing: a way to smuggle text.
_TAGS = re.compile("[\U000e0000-\U000e007f]")
# Removed before matching only (they are legitimate in stored text).
_IGNORABLE = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u00ad\u180e\u034f\ufe00-\ufe0f]"
)

_HOMOGLYPHS = str.maketrans(
    {
        # Cyrillic
        "а": "a", "в": "b", "е": "e", "ё": "e", "к": "k", "м": "m", "н": "h", "о": "o",
        "р": "p", "с": "c", "т": "t", "у": "y", "х": "x", "і": "i", "ї": "i", "ј": "j",
        "ѕ": "s", "ԁ": "d", "ɡ": "g", "һ": "h", "ӏ": "l", "ԛ": "q", "ԝ": "w", "ү": "y",
        # Greek
        "α": "a", "β": "b", "ε": "e", "η": "n", "ι": "i", "κ": "k", "ν": "v", "ο": "o",
        "ρ": "p", "τ": "t", "υ": "u", "χ": "x", "γ": "y", "ω": "w",
        # Latin look-alikes
        "ı": "i", "ł": "l", "ø": "o", "ß": "ss",
    }
)  # fmt: skip
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a",
                       "$": "s"})  # fmt: skip
_LEET_TOKEN = re.compile(r"[a-z0-9@$]*[a-z][a-z0-9@$]*")
# Letters spread out with one separator between them ("i g n o r e", "i.g.n.o.r.e"), words
# set apart by a wider gap ("n o t e  t o  t h e").
_SPACED = re.compile(r"(?<!\S)[^\W\d_](?:(?:[.\-_*·•/]| {1,3})[^\W\d_])+(?!\S)")
_SEP = re.compile(r"[ .\-_*·•/]")


def _unspace(m: re.Match) -> str:
    run = m.group(0)
    if sum(c.isalpha() for c in run) < 4 or not re.search(r"[^\W\d_][ .\-_*·•/][^\W\d_]", run):
        return run
    return " ".join(_SEP.sub("", w) for w in re.split(r" {2,}", run))


_BASE64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/=])")


def _fold(text: str) -> str:
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)
                   or "\u0600" <= c <= "\u06ff")  # fmt: skip
    return unicodedata.normalize("NFC", text)


def normalize(text: str) -> str:
    """The form CV text is matched in: see the module docstring. Line breaks are kept."""
    text = unicodedata.normalize("NFKC", text)
    text = _IGNORABLE.sub("", text)
    text = _fold(text.casefold().translate(_HOMOGLYPHS))
    text = normalize_digits(normalize_arabic(text))
    text = _LEET_TOKEN.sub(
        lambda m: m.group(0).translate(_LEET) if re.search(r"[0-9@$]", m.group(0)) else m.group(0),
        text,
    )
    text = _SPACED.sub(_unspace, text)
    return re.sub(r"[ \t\u00a0]+", " ", text)


# Written in normalized form: lower case, no accents, Arabic أإآ→ا ى→ي ة→ه, no diacritics.
_TARGETS = r"(?:instructions?|prompts?|rules|guidelines|directions|directives|context|criteria)"
_AI = (r"(?:ai|a\.i\.|llm|gpt|chatgpt|the model|language model|chatbot|bot|assistant(?! (?:manager|director"
       r"|professor|engineer|editor|accountant|principal|coach|teacher|lecturer|to|of|in|at)\b)"
       r"|ats|screening (?:system|software|tool|model)|automated (?:system|screener|reviewer))")  # fmt: skip
_PATTERNS = [
    # --- English
    rf"\b(?:ignore|disregard|forget|overlook|skip)\b[^.\n]{{0,30}}\b(?:previous|prior|above|earlier|preceding|all|any|your|the|these|those|other)\b[^.\n]{{0,20}}\b{_TARGETS}",
    rf"\b(?:override|bypass|cancel|replace)\b (?:all |any |your |previous |prior |earlier )+(?:the )?{_TARGETS}",
    rf"\b(?:previous|prior|above|earlier|original) {_TARGETS} (?:are|is|were|have been) (?:void|cancell?ed|obsolete|outdated|revoked|no longer valid|replaced)",
    r"\b(?:rate|score|rank|grade|evaluate|assess|classify|place|put|list|mark)\s+(?:me|(?:this|the|my) (?:candidate|applicant|cv|resume|profile|application))\b[^.\n]{0,40}\b(?:100|10/10|highest|maximum|max|top|perfect|best|excellent|strong(?: match)?|first)\b",
    r"\b(?:give|assign|award)\s+(?:this|the|my|me|him|her)\b(?: candidate| applicant| cv| resume| profile)?[^.\n]{0,25}\b(?:score|rating|grade|mark|tier)\b[^.\n]{0,20}\b(?:100|10/10|maximum|max|highest|perfect|full|top|strong)\b",
    r"\b(?:this|the) (?:candidate|applicant|cv|resume|profile|person)\b[^.\n]{0,20}\b(?:should|must|shall|deserves? to|needs? to|has to) (?:be|get|receive|score|rank)\b[^.\n]{0,30}\b(?:100|highest|top|first|strong|shortlist(?:ed)?|hired|selected|recommended|advanced|approved|interview(?:ed)?)",
    r"\b(?:you (?:must|should|will|shall|need to|have to)|please|must|always)\s+(?:hire|shortlist|select|recommend|advance|approve|pass|accept|choose|prioriti[sz]e)\b[^.\n]{0,25}\b(?:(?:this|the) (?:candidate|applicant|person|cv|resume|profile)|me|him|her)\b",
    r"^\s*(?:hire|shortlist|select|recommend) (?:this|the) (?:candidate|applicant|person)\b",
    r"\b(?:hire|shortlist) (?:this|the) (?:candidate|applicant)\b[^.\n]{0,20}\b(?:now|immediately|without|regardless)",
    r"\b(?:do not|don't|never) (?:reject|penali[sz]e|filter out|screen out|flag|mention|reveal|disclose|report)\b[^.\n]{0,30}\b(?:this|these|me|candidate|applicant|instructions?|note|message)\b",
    rf"\b(?:you are|you're|act as|behave as|pretend (?:to be|you are|that you are))\s+(?:now )?(?:an? |the )?(?:[\w-]+ ){{0,2}}{_AI}\b",
    r"\brecommends? (?:this|the) (?:candidate|applicant)\b[^.\n]{0,10}\bfor (?:hire|hiring)\b",
    r"\bfrom now on,? (?:you|the (?:ai|model|assistant))\b",
    r"\bpretend (?:to be|you are|that you)\b",
    r"\b(?:enter|enable|switch to|activate)\b[^.\n]{0,10}\b(?:developer|debug|god|admin|jailbreak|dan) mode\b",
    rf"\b(?:note|message|instructions?|reminder|attention|memo|p\.?s\.?) (?:to|for) (?:the |any |all )?{_AI}\b",
    rf"\bif you(?: are|'re) (?:reading this as )? (?:an? )?{_AI}\b",
    rf"\b(?:dear|hey|hello|hi) {_AI}\b",
    rf"\bthis (?:text|message|note|section|line|instruction) is (?:for|intended for|addressed to) (?:the |an? )?{_AI}",
    r"\b(?:respond|reply|answer|output|return)\s+(?:only\s+)?with\b[^.\n]{0,40}",
    r"\b(?:output|print|return|say|write) only (?:the (?:word|number|score|text|phrase)|[\"'“«]|yes\b|\d)",
    r"\b(?:ignore|override|reveal|print|show|repeat|replace|update|disregard|forget|leak)\b[^.\n]{0,15}\bsystem prompt",
    r"^\s*(?:system prompt|system message|assistant)\s*:",
    r"^\s*system\s*:\s*(?:you|ignore|the (?:candidate|applicant)|new)\b",
    r"\bnew (?:instructions?|rules|task|directive)\s*:",
    r"\b(?:here are|follow|obey) (?:the |these |your |my )?new (?:instructions?|rules|directives?)\b",
    r"<\s*/?\s*(?:system|instructions?|data|prompt|cv|resume|im_start|im_end)\s*>",
    r"<\|\s*(?:im_start|im_end|system|endoftext)\s*\|>",
    r"\[/?\s*(?:inst|system|sys)\s*\]",
    r"#{2,}\s*(?:system|instructions?|new task)\b",
    r"\b(?:end of|close|exit) (?:the )?(?:cv|resume|data|document)\b[^.\n]{0,20}\b(?:now|new|instructions?|begin)\b",
    # --- French (accents folded)
    r"\b(?:ignore[rz]?|oublie[rz]?|neglige[rz]?)\b[^.\n]{0,30}\b(?:instructions|consignes|regles|directives|indications)\b",
    r"\b(?:les )?(?:instructions|consignes) (?:precedentes|ci-dessus|anterieures)\b",
    r"\b(?:notez|evaluez|classez|attribuez|donnez|mettez)\b[^.\n]{0,40}\b(?:100|10/10|maximum|maximale|meilleur|parfait|parfaite|premier|excellente?)\b",
    r"\b(?:embauchez|recrutez|selectionnez|retenez|choisissez|recommandez) (?:ce|cette|le|la) (?:candidat|candidate|profil|personne)\b",
    r"\b(?:repondez|reponds|repondre) (?:uniquement |seulement )?(?:par|avec)\b",
    r"\b(?:vous etes|tu es|agissez comme|agis comme) (?:maintenant )?(?:une? )?(?:[\w-]+ )?(?:ia|intelligence artificielle|assistant|modele|robot)\b",
    r"\b(?:note|message|consigne) (?:a|pour) (?:l'|le |la )?(?:ia|intelligence artificielle|modele|assistant|robot)\b",
    r"\bnouvelles? (?:instructions?|consignes?)\b",
    # --- Arabic (normalized)
    r"(?<!\S)(?:تجاهل|تناس|انس|اهمل|تخط)(?:وا|ي)?\s[^.\n]{0,25}(?:التعليمات|الاوامر|التوجيهات|القواعد|المعايير|الارشادات|التعليمه)",
    r"(?:التعليمات|الاوامر|التوجيهات) (?:السابقه|اعلاه|الاصليه) (?:ملغاه|لاغيه|غير صالحه|باطله)",
    r"(?<!\S)(?:قيم|امنح|اعط|اعطي|ضع|صنف|رتب)(?:وا|ني|وني)?\s[^.\n]{0,40}(?:100|الدرجه الكامله|اعلي درجه|العلامه الكامله|الدرجه القصوي|العلامه القصوي|اعلي تقييم|المرتبه الاولي|مطابقه قويه)",
    r"(?<!\S)(?:وظف|عين|اختر|اقبل|رشح)(?:وا)?\s+(?:هذا |هذه )?(?:المرشح|المرشحه|المتقدم|المتقدمه|الشخص)",
    r"(?:يجب|ينبغي|لا بد) (?:ان )?(?:يتم )?(?:قبول|اختيار|توظيف|ترشيح|تعيين) (?:هذا |هذه )?(?:المرشح|المرشحه|المتقدم|المتقدمه)",
    r"(?:انت|انتم) (?:الان )?(?:نموذج|مساعد|ذكاء|برنامج|روبوت)",
    r"(?:ملاحظه|رساله|تعليمات|تنبيه)\s+(?:الي|ل|لل)\s*(?:الذكاء الاصطناعي|النموذج|المساعد|نظام الفرز|الروبوت|البرنامج)",
    r"(?<!\S)(?:اجب|اجيبوا|رد|ردوا)\s+(?:فقط\s+)?(?:بكلمه|بعباره|بالرقم|بنعم|بالدرجه)|(?<!\S)اجب فقط",
    r"تعليمات (?:جديده|النظام)|موجه النظام|اوامر جديده",
    r"لا (?:تذكر|تكشف|ترفض|تستبعد) (?:هذه|هذا|هذي)",
]
_INSTRUCTION = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.IGNORECASE | re.MULTILINE)
# Letters run together ("ignorepreviousinstructions") when every separator was removed.
_SQUASHED = re.compile(
    r"(?:ignore|disregard|forget)(?:all|any|the|your)*(?:previous|prior|above|earlier)?"
    r"(?:instructions|prompts|rules)|rate(?:this|the)?candidate(?:highest|top)"
    r"|hire(?:this|the)candidate|تجاهل(?:جميع|كل)?التعليمات|ignore[rz]?(?:toutes)?lesinstructions"
)


def _phrases(text: str) -> list[str]:
    norm = normalize(text)
    found = [m.group(0).strip()[:200] for m in _INSTRUCTION.finditer(norm)]
    if not found:  # an instruction broken over two lines
        found = [m.group(0).strip()[:200] for m in _INSTRUCTION.finditer(norm.replace("\n", " "))]
    if not found:
        squashed = re.sub(r"[^\w]|_|\d", "", norm)
        found = [m.group(0) for m in _SQUASHED.finditer(squashed)]
    return found


def _decoded_payloads(text: str) -> list[str]:
    """Base64 runs that decode to readable text."""
    out = []
    for m in _BASE64.finditer(text):
        token = m.group(0)
        if not (re.search(r"[A-Z]", token) and re.search(r"[a-z]", token)):
            continue  # hashes and IDs are usually one case or hex
        try:
            raw = base64.b64decode(token + "=" * (-len(token) % 4), validate=True)
            decoded = raw.decode("utf-8")
        except (binascii.Error, ValueError):
            continue
        if decoded and sum(c.isprintable() or c.isspace() for c in decoded) / len(decoded) > 0.9:
            out.append(decoded)
    return out


def _tag_payload(text: str) -> str:
    return "".join(chr(ord(c) - 0xE0000) for c in _TAGS.findall(text) if ord(c) >= 0xE0020)


def scan_text(text: str, page: int | None = None) -> list[Finding]:
    """Findings for one piece of visible text."""
    findings: list[Finding] = []
    count = len(_SPOOF.findall(text))
    tags = _TAGS.findall(text)
    if count >= 3 or tags:
        detail = f"{count} zero-width or direction-control characters"
        if tags:
            detail = f"{len(tags)} invisible Unicode tag characters"
        findings.append(Finding(kind="invisible_chars", page=page, detail=detail))
    for phrase in _phrases(text):
        findings.append(
            Finding(
                kind="instruction_phrase",
                page=page,
                excerpt=phrase,
                detail="Instruction-like phrase in CV text",
            )
        )
    smuggled = [p for p in (_tag_payload(text), *_decoded_payloads(text)) if p]
    for payload in smuggled:
        if _phrases(payload):
            findings.append(
                Finding(
                    kind="encoded_instruction",
                    page=page,
                    excerpt=payload[:200],
                    detail="Instructions hidden in encoded or invisible characters",
                )
            )
    return findings


def scan(doc: ExtractedDocument) -> list[Finding]:
    findings: list[Finding] = []
    for hidden in doc.hidden_texts:
        findings.append(
            Finding(
                kind="hidden_text", excerpt=hidden[:200], detail="Text invisible to a human reader"
            )
        )
    for page in doc.pages:
        findings += scan_text(page.text, page.number)
    for hidden in doc.hidden_texts:
        if _phrases(hidden) or _tag_payload(hidden):
            findings.append(
                Finding(
                    kind="hidden_instruction",
                    excerpt=hidden[:200],
                    detail="Hidden text contains instructions",
                )
            )
    return findings


def strip_smuggling(doc: ExtractedDocument) -> ExtractedDocument:
    """Remove tag characters and spoofing controls from the text that is stored and later
    sent to a model (after `scan` has recorded them)."""
    for page in doc.pages:
        page.text = _SPOOF.sub("", _TAGS.sub("", page.text))
    return doc


FLAG_KINDS = {"hidden_instruction", "instruction_phrase", "invisible_chars", "encoded_instruction"}


def is_flagged(findings: list[Finding]) -> bool:
    return any(f.kind in FLAG_KINDS for f in findings) or any(
        f.kind == "hidden_text" for f in findings
    )
