"""A scripted stand-in for the language model that records every prompt it receives."""

import asyncio
import re
from collections.abc import AsyncGenerator, Callable
from typing import Any

from app.clients.ollama import OllamaUnavailable

Reply = str | Callable[[list[dict[str, str]]], str]


def extractive_reply(messages: list[dict[str, str]]) -> str:
    """Quote the source sentence that shares most words with the question, and cite it."""
    prompt = messages[-1]["content"]
    question = prompt.rsplit("Question:", 1)[-1].split("\n\n")[0]
    wanted = {w for w in re.findall(r"[a-z0-9]+", question.lower()) if len(w) > 3}
    best: tuple[int, str, str] = (0, "", "")
    for block in re.split(r"\n\n(?=\[\d+\] )", prompt.split("<sources>")[-1].split("</sources>")[0].strip()):
        number = re.match(r"\[(\d+)\]", block)
        for sentence in re.split(r"(?<=[.!?])\s+|\n", block.split("\n", 1)[-1]):
            score = len(wanted & set(re.findall(r"[a-z0-9]+", sentence.lower())))
            if number and score > best[0]:
                best = (score, sentence.strip().rstrip("."), number.group(1))
    return f"{best[1]} [{best[2]}]." if best[0] else "NOT_IN_DOCUMENTS"


class FakeLLM:
    def __init__(self, reply: Reply = extractive_reply) -> None:
        self.reply = reply
        self.rewrite: Reply | None = None
        self.available = True
        self.fail_after: int | None = None  # tokens before the connection breaks
        self.delay = 0.0
        self.done_reason = "stop"
        self.calls: list[list[dict[str, str]]] = []
        self.options: list[dict[str, Any]] = []
        self.models: list[str] = []
        self.finished = 0

    @property
    def prompts(self) -> str:
        return "\n".join(m["content"] for call in self.calls for m in call)

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        options: dict[str, Any],
        json_format: Any = None,
        outcome: dict[str, Any] | None = None,
    ) -> AsyncGenerator[str, None]:
        self.calls.append(messages)
        self.options.append(options)
        self.models.append(model)
        if not self.available:
            raise OllamaUnavailable
        is_rewrite = messages[0]["content"].startswith("Rewrite the user's latest message")
        reply = (self.rewrite or "") if is_rewrite else self.reply
        text = reply(messages) if callable(reply) else reply
        for index, token in enumerate(re.findall(r"\s*\S+", text)):
            if self.fail_after is not None and index >= self.fail_after:
                raise OllamaUnavailable
            await asyncio.sleep(self.delay)
            yield token
        self.finished += 1
        if outcome is not None:
            outcome["done_reason"] = self.done_reason
