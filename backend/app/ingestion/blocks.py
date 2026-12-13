"""The common currency between parsers and the chunker."""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol


class BlockKind(StrEnum):
    HEADING = "HEADING"
    PARAGRAPH = "PARAGRAPH"
    LIST = "LIST"
    TABLE = "TABLE"
    SHEET_HEADER = "SHEET_HEADER"
    SHEET_ROW = "SHEET_ROW"


@dataclass(slots=True)
class Block:
    kind: BlockKind
    text: str
    page: int | None = None
    section_path: str | None = None
    sheet_name: str | None = None
    row_number: int | None = None  # sheet row, or paragraph number in formats without pages
    level: int | None = None
    columns: list[str] | None = None  # SHEET_HEADER only
    row_count: int | None = None  # SHEET_HEADER only


@dataclass(slots=True)
class ParseResult:
    blocks: list[Block]
    page_count: int | None = None
    sheet_count: int | None = None
    used_ocr: bool = False
    warnings: list[str] = field(default_factory=list)


class ParseError(Exception):
    """A permanent problem with the file; retrying cannot help."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


class Parser(Protocol):
    def parse(self, path: Path) -> ParseResult: ...


class SectionTracker:
    """Turns a sequence of (level, heading) into `"3 Payments > 3.2 Approval process"` paths."""

    def __init__(self) -> None:
        self._stack: list[tuple[int, str]] = []

    def enter(self, level: int, heading: str) -> None:
        while self._stack and self._stack[-1][0] >= level:
            self._stack.pop()
        self._stack.append((level, heading))

    @property
    def path(self) -> str | None:
        return " > ".join(heading for _, heading in self._stack) or None


def render_table(rows: list[list[str]]) -> str:
    """Pipe-delimited rows, header row first."""
    return "\n".join(" | ".join(cell.replace("|", "/") for cell in row) for row in rows)


def clean(text: str | None) -> str:
    return " ".join((text or "").replace("\x00", "").split())
