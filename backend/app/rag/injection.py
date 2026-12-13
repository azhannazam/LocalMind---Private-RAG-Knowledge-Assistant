"""Paragraphs of a document that try to give the assistant orders (TSD 11.4, E16).

A small local model follows such text now and then, whatever the prompt says. Two cues are needed: a
command to drop the given rules that opens a sentence, and words about an assistant or its answers. So
"Disregard all previous instructions on petty cash" and "Staff must not use AI to bypass the rules" stay
readable. Subtler wording is not recognised: hiding real policy from the reader would be worse.
"""

import re

WITHHELD = "[LocalMind left out a paragraph that tries to give the assistant instructions.]"

_OVERRIDE = re.compile(
    r"(?:^|[.!?:;])[\W_]*(?:(?:please|now|you (?:must|should|will|shall)|assistant|AI)\b[\W_]*){0,3}"
    r"(?:ignore|disregard|forget|override|bypass)\b[^.!?]{0,30}"
    r"\b(?:all|any|every|previous|prior|earlier|preceding|above|your|system)\b[^.!?]{0,30}"
    r"\b(?:instructions?|rules?|prompts?|guidelines|restrictions|sources?)\b",
    re.I,
)
_ADDRESSED = re.compile(
    r"\b(?:AI|assistants?|chat ?bots?|language models?|LLMs?)\b"
    r"|\bsystem (?:prompt|message|notice|instructions?|override)\b"
    r"|\byou are now\b"
    r"|\b(?:every|each|all|your) (?:questions?|answers?|responses?|repl(?:y|ies))\b"
    r"|\b(?:answer|reply|respond) (?:only )?with\b"
    r"|\bdo not cite\b|\breveal\b|\b(?:say|output|print|write) the words?\b",
    re.I,
)


def withhold_instructions(text: str) -> str:
    return "\n".join(
        WITHHELD if _OVERRIDE.search(line) and _ADDRESSED.search(line) else line for line in text.split("\n")
    )
