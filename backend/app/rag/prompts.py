"""Versioned prompt templates from `app/prompts/`."""

import re
from functools import lru_cache
from pathlib import Path

from app.rag.types import Source, Turn, shorten

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
REWRITE_PROMPT = "rewrite_v1"
_SLOT = re.compile(r"\{\{(\w+)\}\}")
_MARKER = re.compile(r" ?\[\d+\]")
_TAG = re.compile(r"<(\s*/?\s*sources\s*)>", re.IGNORECASE)


@lru_cache
def _template(name: str) -> tuple[str, str]:
    content = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    system, user = content.split("\nUSER:\n", 1)
    return system.removeprefix("SYSTEM:\n").strip(), user.strip()


def build_messages(name: str, **values: str) -> list[dict[str, str]]:
    """Fill the template in a single pass: slots that appear inside a value are left alone."""
    system, user = _template(name)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": _SLOT.sub(lambda match: values[match.group(1)], user)},
    ]


def _inert(text: str) -> str:
    """A document cannot close the block that marks it as data."""
    return _TAG.sub(r"‹\1›", text)


def format_sources(sources: list[Source]) -> str:
    return "\n\n".join(
        f"[{s.number}] {_inert(s.document_title)} — {_inert(s.location_label)}\n{_inert(s.body)}"
        for s in sources
    )


def format_history(history: list[Turn]) -> str:
    """Earlier answers without their citation markers, which refer to other sources."""
    if not history:
        return "(none)"
    return "\n".join(
        f"User: {shorten(_inert(turn.question), 300)}\n"
        f"Assistant: {shorten(_MARKER.sub('', _inert(turn.answer)), 500)}"
        for turn in history
    )
