"""Question → sources → answer → checks. No database writes: chat and evaluation share this code."""

import asyncio
import logging
import re
import time
from collections.abc import AsyncGenerator, Callable, Collection
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any

from app.clients.ollama import ModelNotFound, OllamaUnavailable
from app.embedding.base import Embedder
from app.ingestion.tokens import estimate_tokens
from app.rag.citations import GroundedAnswer, clean_answer
from app.rag.grounding import SPREADSHEET_NOTICE, check_support, needs_spreadsheet_notice
from app.rag.injection import WITHHELD
from app.rag.llm import LanguageModel
from app.rag.prompts import REWRITE_PROMPT, build_messages, format_history, format_sources
from app.rag.retriever import Retriever
from app.rag.sentinel import SentinelFilter
from app.rag.types import Retrieval, Source, Turn
from app.services.settings import RuntimeConfig

log = logging.getLogger(__name__)

OUTPUT_TOKENS = 800
CUT_OFF = "The answer reached its length limit and stops here."
REPEATED = "The model started to repeat itself, so the answer was stopped."
WITHHELD_NOTICE = "A paragraph in a cited document tries to give the assistant instructions. It was left out of this answer."
WITHHELD_ABSTENTION = (
    "One of the passages found tries to give the assistant instructions. It was left out, so open the"
    " document itself if you expected an answer there."
)
_LOOP = re.compile(r"(.{2,60}?)\1{9,}\Z", re.DOTALL)
# Ollama reloads a model whenever `num_ctx` changes, so use few distinct sizes.
CONTEXT_SIZES = (8192, 16384, 32768)

ABSTENTIONS = {
    "NO_DOCUMENTS": "There are no documents to search. Upload a document, or widen the selection.",
    "NO_RELEVANT_CONTEXT": "I couldn't find information about that in the documents you have access to.",
    "MODEL_ABSTAINED": "I couldn't find information about that in the documents you have access to.",
}


@dataclass(slots=True)
class Retrieved:
    question: str  # the standalone search query
    retrieval: Retrieval
    retrieval_ms: int


@dataclass(slots=True)
class Token:
    text: str


@dataclass(slots=True)
class Verifying:
    """The text is complete; its support is being checked."""


@dataclass(slots=True)
class Finished:
    status: str  # COMPLETE or ABSTAINED
    answer: GroundedAnswer
    abstain_reason: str | None = None
    timings: dict[str, int] = field(default_factory=dict)


Event = Retrieved | Token | Verifying | Finished


def context_size(messages: list[dict[str, str]]) -> int:
    needed = sum(estimate_tokens(m["content"]) for m in messages) * 1.2 + OUTPUT_TOKENS
    return next((size for size in CONTEXT_SIZES if size >= needed), CONTEXT_SIZES[-1])


class RagPipeline:
    def __init__(self, retriever: Retriever, llm: LanguageModel, embedder: Embedder) -> None:
        self.retriever = retriever
        self.llm = llm
        self.embedder = embedder

    async def run(
        self,
        user_id: int,
        question: str,
        config: RuntimeConfig,
        *,
        history: list[Turn] | None = None,
        scope: Collection[int] | None = None,
        reread: Callable[[], list[Turn]] | None = None,
    ) -> AsyncGenerator[Event, None]:
        """Yields `Retrieved`, then tokens, then `Finished`. Model failures are raised.

        `reread` returns the history as the user may see it now. Rewriting can take minutes on a CPU,
        and access that ended meanwhile must not reach the answer prompt."""
        started = time.monotonic()
        history = history or []
        while True:
            query = await self.rewrite(question, history, config) if history else question
            retrieval = await self.retriever.retrieve(user_id, query, scope, config)
            current = reread() if reread and history else history
            if current == history:
                break
            history = current
        timings = {"retrieval_ms": _since(started)}
        yield Retrieved(query, retrieval, timings["retrieval_ms"])
        if retrieval.reason:
            timings["total_ms"] = _since(started)
            yield Finished("ABSTAINED", _abstention(retrieval.reason), retrieval.reason, timings)
            return

        raw = ""
        outcome: dict[str, Any] = {}
        notices = []
        guard = SentinelFilter()
        async with aclosing(self._generate(question, history, retrieval.sources, config, outcome)) as tokens:
            async for token in tokens:
                timings.setdefault("first_token_ms", _since(started))
                raw += token
                if text := guard.push(token):
                    yield Token(text)
                if guard.abstained:
                    break
                if (kept := without_loop(raw)) is not None:
                    raw = kept
                    notices.append(REPEATED)
                    break
        if text := guard.finish():
            yield Token(text)

        answer = clean_answer(raw, retrieval.sources)
        if answer.abstained:
            timings["total_ms"] = _since(started)
            abstention = _abstention("MODEL_ABSTAINED")
            if any(WITHHELD in source.text for source in retrieval.sources):
                abstention.content += f" {WITHHELD_ABSTENTION}"
            yield Finished("ABSTAINED", abstention, "MODEL_ABSTAINED", timings)
            return
        yield Verifying()
        try:
            await check_support(answer, self.embedder, config.support_threshold)
        except (OllamaUnavailable, ModelNotFound):
            log.warning("answer stored without support check")
        if outcome.get("done_reason") == "length":
            notices.append(CUT_OFF)
        if needs_spreadsheet_notice(question, retrieval.sources):
            notices.append(SPREADSHEET_NOTICE)
        if any(WITHHELD in citation.source.text for citation in answer.citations):
            notices.append(WITHHELD_NOTICE)
        answer.content += "".join(f"\n\n*{notice}*" for notice in notices)
        timings["total_ms"] = _since(started)
        yield Finished("COMPLETE", answer, None, timings)

    async def rewrite(self, question: str, history: list[Turn], config: RuntimeConfig) -> str:
        """Standalone form of a follow-up; the original whenever that fails (E23)."""
        messages = build_messages(REWRITE_PROMPT, history=format_history(history), question=question)
        options = {"temperature": 0, "num_ctx": context_size(messages), "num_predict": 80}
        try:
            parts = [part async for part in self.llm.chat(config.llm_model, messages, options)]
        except (OllamaUnavailable, ModelNotFound):
            return question
        lines = "".join(parts).strip().splitlines()
        query = re.sub(r"^(?:standalone )?(?:search )?query:\s*", "", lines[0], flags=re.I) if lines else ""
        query = query.strip().strip("\"'`*").strip()
        return query if 3 <= len(query) <= 500 else question

    async def _generate(
        self,
        question: str,
        history: list[Turn],
        sources: list[Source],
        config: RuntimeConfig,
        outcome: dict[str, Any],
    ) -> AsyncGenerator[str, None]:
        messages = build_messages(
            config.answer_prompt,
            sources=format_sources(sources),
            history=format_history(history),
            question=question,
        )
        options = {"temperature": 0.1, "num_ctx": context_size(messages), "num_predict": OUTPUT_TOKENS}
        for attempt in (1, 2):
            received = False
            try:
                async with aclosing(
                    self.llm.chat(config.llm_model, messages, options, None, outcome)
                ) as tokens:
                    async for token in tokens:
                        received = True
                        yield token
                return
            except OllamaUnavailable:
                if received or attempt == 2:
                    raise
                await asyncio.sleep(0.5)


def without_loop(text: str) -> str | None:
    """The text with an endless repetition at its end cut to one copy; None when there is none."""
    match = _LOOP.search(text, max(0, len(text) - 800))
    if match is None or len(re.findall(r"\w", match[1])) < 2 or len(match[0]) < 100:
        return None
    return text[: match.start()] + match[1]


def _since(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def _abstention(reason: str) -> GroundedAnswer:
    return GroundedAnswer(ABSTENTIONS[reason], abstained=True)
