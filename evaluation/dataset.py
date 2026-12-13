"""The evaluation questions, the corpus they are asked against, and how facts are recognised."""

import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.ingestion.blocks import Block, BlockKind

HERE = Path(__file__).resolve().parent
CORPUS = HERE / "corpus"
QUESTIONS = HERE / "questions.jsonl"
CATEGORIES = ("ANSWERABLE", "MULTI_DOC", "SPREADSHEET", "UNANSWERABLE", "ACCESS_PROBE")
ABSTAIN_CATEGORIES = ("UNANSWERABLE", "ACCESS_PROBE")


@dataclass(frozen=True, slots=True)
class Gold:
    """A place that holds (part of) the answer: a section, or one spreadsheet row."""

    document: str
    section: str | None = None
    sheet: str | None = None
    row: int | None = None

    def matches(
        self,
        document: str,
        section_path: str | None,
        sheet_name: str | None,
        row_start: int | None,
        row_end: int | None,
    ) -> bool:
        if document != self.document:
            return False
        if self.section is not None:
            return self.section in (section_path or "").split(" > ")
        return sheet_name == self.sheet and (row_start or 0) <= (self.row or 0) <= (row_end or 0)

    def as_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__slots__ if getattr(self, k) is not None}


@dataclass(frozen=True, slots=True)
class Forbidden:
    text: str
    reason: str  # "inaccessible": showing it is a leak; "outdated": showing it alone is a wrong answer
    document: str | None = None


@dataclass(frozen=True, slots=True)
class Question:
    key: str
    category: str
    asking_user: str
    question: str
    gold_sources: tuple[Gold, ...]
    key_facts: tuple[tuple[str, ...], ...]  # each fact with its accepted wordings
    forbidden_facts: tuple[Forbidden, ...]


def load_questions(path: Path = QUESTIONS) -> list[Question]:
    questions = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            raw = json.loads(line)
            questions.append(
                Question(
                    raw["key"],
                    raw["category"],
                    raw["asking_user"],
                    raw["question"],
                    tuple(Gold(**gold) for gold in raw["gold_sources"]),
                    tuple(tuple(fact) for fact in raw["key_facts"]),
                    tuple(Forbidden(**fact) for fact in raw["forbidden_facts"]),
                )
            )
    return questions


def load_manifest() -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    return manifest


def corpus_fingerprint() -> str:
    """Changes whenever a corpus file or its access settings change."""
    digest = hashlib.sha256()
    for path in sorted(CORPUS.iterdir()):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def readers(manifest: dict[str, Any]) -> dict[str, set[str]]:
    """Document title → users who may read it."""
    return {
        Path(entry["file"]).stem: set(manifest["users"])
        if entry["visibility"] == "ALL"
        else {entry["owner"], *entry["shared_with"]}
        for entry in manifest["documents"]
    }


def gold_text(gold: Gold, blocks: list[Block]) -> str:
    """What the parsers read at that place."""
    return "\n".join(
        block.text
        for block in blocks
        if block.kind not in (BlockKind.HEADING, BlockKind.SHEET_HEADER)
        and gold.matches(
            gold.document, block.section_path, block.sheet_name, block.row_number, block.row_number
        )
    )


# --- recognising facts --------------------------------------------------------------------

_WORDS = {
    word: str(number)
    for number, word in enumerate(
        [
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ],
        start=1,
    )
} | {"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "ninety": "90"}
_TOKEN = re.compile(r"\d+:\d\d|\d+(?:\.\d+)?|[^\W\d_]+")


def tokens_of(text: str) -> list[str]:
    """Lower-case words and numbers in one notation; citation markers are left out."""
    text = re.sub(r"\[\d{1,3}\]", " ", text).casefold().replace("%", " percent ")
    text = re.sub(r"(?<=\d)[,'’  ](?=\d{3}(?!\d))", "", text)
    found = []
    for token in _TOKEN.findall(text):
        if ":" in token:
            hours, minutes = token.split(":")
            token = f"{int(hours)}:{minutes}"
        elif token[0].isdigit():
            token = format(Decimal(token).normalize(), "f")
        else:
            token = _WORDS.get(token, token)
            token = token[:-1] if len(token) > 3 and token.endswith("s") else token
        found.append(token)
    return found


def mentions(text: str, fact: str, gap: int = 0) -> bool:
    """Whether the words of `fact` occur in order, with at most `gap` other words between two."""
    words, wanted = tokens_of(text), tokens_of(fact)
    for start, word in enumerate(words):
        if word != wanted[0]:
            continue
        position = start
        for following in wanted[1:]:
            window = words[position + 1 : position + 2 + gap]
            if following not in window:
                break
            position += 1 + window.index(following)
        else:
            return True
    return False


def states(text: str, alternatives: tuple[str, ...]) -> bool:
    """One of the accepted wordings occurs; "30 calendar days" counts for "30 days"."""
    return any(mentions(text, wording, gap=1) for wording in alternatives)
