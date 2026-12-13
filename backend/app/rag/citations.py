"""Citations: parse markers, remove invalid ones, snapshot the cited sources (TSD 9.7.2)."""

import re
from dataclasses import dataclass, field

from app.rag.sentinel import SENTINEL, starts_with_sentinel
from app.rag.types import Source
from app.textutil import split_sentences

_MARKER = re.compile(r"\[(\d{1,3})\]")
_WORD = r"(?:(?:sources?|docs?|documents?)\s*)?"
_MARKER_LIST = re.compile(
    rf"[\[【]\s*{_WORD}(\d{{1,3}}(?:\s*(?:,\s*and\b|,|;|\band\b|&|-|–)\s*{_WORD}\d{{1,3}})*)"
    r"(?:\s*,?\s*(?:pp?\.|pages?|§)[^\[\]【】]{0,30}|†[^\[\]【】]{0,60})?\s*[\]】]",
    re.I,
)
_BULLET = re.compile(r"^\s*(?:[-*•+]|\d{1,2}[.)])\s+")
_DOCUMENTS = r"(?:sources?|documents?|context|passages?|excerpts?|texts?)"
# Only statements about the documents themselves. "Contractors are not covered" is a fact.
_REFUSAL = re.compile(
    rf"\b(?:the|these|those|provided|given|available|numbered|any of the) {_DOCUMENTS}\b[^.]{{0,40}}"
    r"\b(?:do(?:es)? not|don't|doesn't|did not) (?:\w+ )?"
    r"(?:contain|mention|provide|specify|include|state|say|describe|give|cover|explain|address|answer|have(?! to\b))\b"
    r"|\b(?:no|not any) (?:(?:specific|further|relevant|direct) )?(?:information|mention|details?)"
    r" (?:\w+ )?(?:about|on|of|regarding|in|for|available|provided|given)\b"
    r"(?![^.]*\b(?:may|must|shall|should)(?: \w+)? be\b)"  # "No details of the card may be sent" is a rule
    r"|\b(?:is|are|was|were) not (?:\w+ )?(?:specified|mentioned|stated)\b(?! on (?!any\b))"
    r"|\bnot (?:\w+ )?(?:provided|described|included|given|covered|available|found)"
    rf" (?:in|by) (?:\w+ ){{0,3}}{_DOCUMENTS}\b"
    rf"|\bnone of (?:the |these )?(?:\w+ )?{_DOCUMENTS}\b"
    r"|\b(?:I|we) (?:\w+ )?(?:cannot|can't|could not|couldn't|am unable to|are unable to)"
    r" (?:find|answer|determine)\b"
    rf"|\bcannot be (?:found|determined|answered) (?:in|from|with|using|based on) (?:\w+ ){{0,3}}{_DOCUMENTS}\b",
    re.I,
)
_NOT_THERE = re.compile(r"\W*not in (?:the |these )?(?:provided |given )?(?:documents?|sources?)\W*", re.I)


@dataclass(slots=True)
class Statement:
    """A factual sentence of the answer and the sources it cites."""

    text: str
    cited: set[int]
    verdict: str = "UNCITED"  # UNCITED, WEAK or SUPPORTED
    support: float | None = None


@dataclass(slots=True)
class Citation:
    marker: int
    source: Source
    snippet: str
    chunk_id: int  # the chunk of the source that holds the snippet
    support_score: float | None = None


@dataclass(slots=True)
class Grounding:
    score: float
    sentences: int
    uncited: int
    weak: int


@dataclass(slots=True)
class GroundedAnswer:
    content: str
    abstained: bool = False
    citations: list[Citation] = field(default_factory=list)
    grounding: Grounding | None = None
    statements: list[Statement] = field(default_factory=list)


# --- markers ---------------------------------------------------------------------------


def _expand(match: re.Match[str]) -> str:
    numbers: list[int] = []
    listed = re.sub(r"(?i)sources?|documents?|docs?", "", match.group(1)).strip()
    for part in re.split(r"\s*(?:,\s*and|,|;|and|&)\s*", listed):
        ends = [int(n) for n in re.split(r"\s*[-–]\s*", part)]
        numbers += range(ends[0], ends[-1] + 1) if 0 <= ends[-1] - ends[0] <= 20 else ends
    return "".join(f"[{n}]" for n in dict.fromkeys(numbers))


def normalise_markers(text: str) -> str:
    """`[1, 3]`, `[1-3]` and `[Source 2]` become `[1][3]`, `[1][2][3]` and `[2]`."""
    return _MARKER_LIST.sub(_expand, text)


def markers_in(text: str) -> set[int]:
    return {int(n) for n in _MARKER.findall(text)}


def remove_invalid_markers(text: str, valid: set[int]) -> str:
    """A marker that names no source in the prompt is removed before the answer is stored (BR-3)."""
    return re.sub(r" ?\[(\d{1,3})\]", lambda m: m.group() if int(m.group(1)) in valid else "", text)


def without_markers(text: str) -> str:
    return _MARKER.sub("", text).strip()


# --- sentences -------------------------------------------------------------------------


def is_non_factual(sentence: str) -> bool:
    plain = _MARKER.sub("", sentence).strip(" *_#>`-•")
    return (
        len(re.findall(r"[^\W\d_]{2,}", plain)) < 2
        or plain.endswith(("?", ":"))
        or sentence.lstrip().startswith("#")
        or (bool(_REFUSAL.search(plain)) and not markers_in(sentence))
    )


def statements_in(answer: str) -> list[Statement]:
    """Factual sentences; a list item without a marker inherits those of the line introducing it."""
    # "… approvals. [1] Next" → "… approvals [1]. Next", so the marker stays with its sentence.
    text = re.sub(r"([.!?])[ ]*((?:\[\d{1,3}\][ ]*)+)", lambda m: f" {m[2].strip()}{m[1]} ", answer)
    statements: list[Statement] = []
    parent: set[int] = set()
    for line in text.splitlines():
        if not line.strip():
            continue
        bullet = _BULLET.match(line)
        content = line[bullet.end() :] if bullet else line
        if not bullet:
            parent = markers_in(content) if content.rstrip(" *_").endswith(":") else set()
        for sentence in split_sentences(content):
            if not is_non_factual(sentence):
                cited = markers_in(sentence) or (parent if bullet else set())
                statements.append(Statement(sentence, set(cited)))
    return statements


def is_refusal(answer: str) -> bool:
    """The model said in its own words that the sources do not answer the question."""
    return bool(_REFUSAL.search(answer)) and not markers_in(answer) and not statements_in(answer)


def clean_answer(raw: str, sources: list[Source]) -> GroundedAnswer:
    """Everything that needs no model: abstention, invalid markers, citation list."""
    if starts_with_sentinel(raw) or not raw.strip() or _NOT_THERE.fullmatch(raw):
        return GroundedAnswer("", abstained=True)
    text = normalise_markers(raw.replace(SENTINEL, "")).strip()
    by_number = {source.number: source for source in sources}
    text = remove_invalid_markers(text, set(by_number))
    if is_refusal(text) or (SENTINEL in raw and not markers_in(text)):
        return GroundedAnswer("", abstained=True)
    citations = [
        Citation(n, by_number[n], by_number[n].snippet, by_number[n].chunk_id)
        for n in sorted(markers_in(text))
    ]
    statements = statements_in(text)
    if not statements and citations:  # "7 days [1]" is short, but still has to be checked
        statements = [Statement(text, markers_in(text))]
    return GroundedAnswer(text, citations=citations, statements=statements)
