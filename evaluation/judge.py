"""Is a claim supported by a text? Deterministic checks first, then a local model (TSD 13.6)."""

import json
import re
from collections.abc import Sequence
from contextlib import aclosing
from dataclasses import asdict, dataclass
from typing import Any

from app.rag.citations import GroundedAnswer, Statement, markers_in, without_markers
from app.rag.grounding import claimed_numbers, numbers_in, source_numbers
from app.rag.llm import LanguageModel
from app.rag.pipeline import context_size
from app.rag.prompts import build_messages, format_sources
from app.rag.types import Source
from app.textutil import split_sentences

JUDGE_PROMPT = "judge_v2"
_MARKERS = re.compile(r"(?:\s*\[\d{1,3}\])+")
_FORMAT = {
    "type": "object",
    "properties": {
        "claim": {"type": "string"},
        "supported": {"type": "boolean"},
        "evidence": {"type": ["string", "null"]},
    },
    "required": ["claim", "supported", "evidence"],
}


@dataclass(slots=True)
class Judgement:
    supported: bool
    evidence: str | None
    # VERBATIM and NUMBER are decided without a model; MODEL is the judge's word; the other two are
    # judge answers that were discarded and count as unsupported.
    method: str  # VERBATIM, NUMBER, MODEL, EVIDENCE_NOT_FOUND, INVALID_OUTPUT


@dataclass(slots=True)
class PairJudgement:
    marker: int
    judgement: Judgement


@dataclass(slots=True)
class Claim:
    text: str
    cited: list[int]
    supported: bool
    pairs: list[PairJudgement]  # one per cited source: citation precision
    context: Judgement | None  # against all sources, asked only when no cited source supports it
    runtime_verdict: str  # what the user was shown

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _plain(text: str) -> str:
    text = text.translate(str.maketrans("“”„‘’–—", '"""\'\'--'))
    return " ".join(re.sub(r"[*_`]", "", text).casefold().split())


def quoted_in(evidence: str, text: str) -> bool:
    """Verbatim apart from case, spacing, quote style and emphasis. A quote may consist of several
    passages ("0.41 per kilometre. 0.52 per kilometre."); then each of them has to be there."""
    plain = _plain(text)
    parts = [evidence] if _is_in(evidence, plain) else re.split(r"\n|\.\.\.|…", evidence)
    if len(parts) == 1 and not _is_in(evidence, plain):
        parts = split_sentences(evidence)
    return bool(parts) and all(_is_in(part, plain) for part in parts if part.strip())


def _is_in(part: str, plain: str) -> bool:
    """As whole words: neither "35" nor "0.5" is in "350 and 0.52"."""
    wanted = _plain(part).strip(" .\"'")
    if len(wanted) < 3:
        return False
    return re.search(rf"(?<![\w])(?<!\d[.,]){re.escape(wanted)}(?!\w|[.,]\d)", plain) is not None


def is_whole_sentence(claim: str, text: str) -> bool:
    """Only a complete sentence proves itself. Part of one may have lost a "not" or a condition."""
    wanted = _plain(claim).strip(" .\"'")
    sentences = (_plain(s).strip(" .\"'") for line in text.splitlines() for s in split_sentences(line))
    return len(wanted.split()) >= 4 and wanted in sentences


def says_enough(evidence: str, claim: str) -> bool:
    """A quote such as "the" or "Policy" is in every text. A short one has to be a figure of the claim."""
    if len(re.findall(r"\w+", evidence)) >= 3:
        return True
    numbers = set(numbers_in(evidence))
    return bool(numbers) and numbers <= set(numbers_in(claim))


def atomic_claims(statement: Statement) -> list[tuple[str, list[int]]]:
    """The parts of a sentence with the sources they cite: "0.41 in 2024 [1] and 0.52 in 2026 [4]"
    makes two claims, and neither source has to support the other one's half."""
    claims: list[tuple[str, list[int]]] = []
    start = 0
    for group in _MARKERS.finditer(statement.text):
        part = statement.text[start : group.start()].strip(" ,;")
        markers = sorted(markers_in(group.group()))
        if len(re.findall(r"\w+", part)) >= 2 or not claims:
            claims.append((part, markers))
        else:  # "… and [3]": no statement of its own
            text, earlier = claims[-1]
            claims[-1] = (text, sorted({*earlier, *markers}))
        start = group.end()
    rest = statement.text[start:].strip(" ,;")
    if not claims:
        return [(rest, sorted(statement.cited))]
    if re.search(r"\w", rest):  # "The limit [1] is 5,000": the words after the marker belong to it
        text, markers = claims[-1]
        claims[-1] = (f"{text} {rest}", markers)
    return claims


class Judge:
    def __init__(self, llm: LanguageModel, model: str) -> None:
        self.llm = llm
        self.model = model

    async def judge(self, question: str, claim: str, sources: Sequence[Source]) -> Judgement:
        """`sources` are read as one text."""
        listed = list(sources)
        # A number from the question is repeated, not claimed.
        known = set(numbers_in(question)).union(*(source_numbers(source) for source in listed))
        if not claimed_numbers(claim, listed) <= known:
            return Judgement(False, None, "NUMBER")
        if any(is_whole_sentence(claim, source.body) for source in listed):
            return Judgement(True, claim, "VERBATIM")
        text = format_sources(listed)
        messages = build_messages(JUDGE_PROMPT, sources=text, question=question, claim=claim)
        options = {"temperature": 0, "num_ctx": context_size(messages), "num_predict": 300}
        raw = ""
        async with aclosing(self.llm.chat(self.model, messages, options, _FORMAT)) as tokens:
            async for token in tokens:
                raw += token
        return read_verdict(raw, text, claim)

    async def judge_answer(
        self, question: str, answer: GroundedAnswer, sources: Sequence[Source]
    ) -> list[Claim]:
        by_number = {source.number: source for source in sources}
        claims = []
        for statement in answer.statements:
            parts = atomic_claims(statement)
            whole = without_markers(statement.text)
            about = (
                question if len(parts) == 1 else f"{question}\nThe claim is part of this sentence: {whole}"
            )
            for text, cited in parts:
                pairs = [
                    PairJudgement(marker, await self.judge(about, text, [by_number[marker]]))
                    for marker in cited
                ]
                supported = any(pair.judgement.supported for pair in pairs)
                context = None
                if not supported and not (pairs and len(by_number) == 1):
                    context = await self.judge(about, text, sources)
                    supported = context.supported
                claims.append(Claim(text, cited, supported, pairs, context, statement.verdict))
        return claims


def read_verdict(raw: str, text: str, claim: str) -> Judgement:
    """A supported claim needs a quote that really is in the text and says something."""
    try:
        verdict = json.loads(raw)
        supported, evidence = verdict["supported"], verdict["evidence"]
    except (ValueError, KeyError, TypeError):
        return Judgement(False, None, "INVALID_OUTPUT")
    if not isinstance(supported, bool) or not isinstance(evidence, str | None):
        return Judgement(False, None, "INVALID_OUTPUT")
    if not supported:
        return Judgement(False, None, "MODEL")
    if not evidence or not quoted_in(evidence, text) or not says_enough(evidence, claim):
        return Judgement(False, evidence, "EVIDENCE_NOT_FOUND")
    return Judgement(True, evidence, "MODEL")
