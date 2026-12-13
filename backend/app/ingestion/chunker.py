"""Structure-aware chunking, version v1 (TSD 9.3)."""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import groupby

from app.ingestion.blocks import Block, BlockKind
from app.ingestion.tokens import TokenCounter, estimate_tokens
from app.textutil import split_sentences

CHUNKING_VERSION = "v1"
MIN_TAIL_TOKENS = 80
_TEXT_KINDS = (BlockKind.PARAGRAPH, BlockKind.LIST)


@dataclass(frozen=True)
class ChunkingConfig:
    target_tokens: int = 400
    max_tokens: int = 512
    overlap_tokens: int = 60
    sheet_rows: int = 20


@dataclass(slots=True)
class ChunkDraft:
    content_type: str
    text: str
    token_count: int
    page_start: int | None = None
    page_end: int | None = None
    section_path: str | None = None
    sheet_name: str | None = None
    row_start: int | None = None
    row_end: int | None = None


@dataclass(frozen=True, slots=True)
class _Unit:
    """The smallest piece the chunker moves around: a paragraph, or a sentence of a long one."""

    text: str
    page: int | None
    row: int | None
    glue: str  # what separates it from the previous unit


class Chunker:
    def __init__(self, config: ChunkingConfig, count: TokenCounter = estimate_tokens) -> None:
        self.config = config
        self.count = count

    def chunk(self, blocks: list[Block], title: str) -> list[ChunkDraft]:
        chunks: list[ChunkDraft] = []
        for (group, _, _), members in groupby(_prepare_headings(blocks, title), key=_group_key):
            items = list(members)
            if group == "sheet":
                chunks.extend(self._sheet(items, title))
            elif group == "table":
                for table in items:
                    chunks.extend(self._table(table, title))
            elif group == "text":
                chunks.extend(self._text(items, title))
        return chunks

    # --- text -----------------------------------------------------------------------

    def _text(self, blocks: list[Block], title: str) -> list[ChunkDraft]:
        section = blocks[0].section_path
        prefix = self._prefix(title, section)
        room = self.config.max_tokens - self.count(prefix) - 1
        target = min(self.config.target_tokens, room)
        units = [unit for block in blocks for unit in self._units(block, target)]

        bodies: list[list[_Unit]] = []
        buffer: list[_Unit] = []
        fresh = 0  # units in the buffer that are not overlap
        for unit in units:
            if fresh and self.count(_join([*buffer, unit])) > target:
                bodies.append(buffer)
                buffer = self._overlap(buffer, unit, target)
                fresh = 0
            buffer = [*buffer, unit]
            fresh += 1
        if buffer:
            new_units = buffer[len(buffer) - fresh :]
            short = self.count(_join(new_units)) < MIN_TAIL_TOKENS
            if bodies and short and self.count(_join([*bodies[-1], *new_units])) <= room:
                bodies[-1] = [*bodies[-1], *new_units]
            else:
                bodies.append(buffer)
        return [self._draft("TEXT", prefix, body, section) for body in bodies]

    def _draft(self, content_type: str, prefix: str, body: list[_Unit], section: str | None) -> ChunkDraft:
        text = f"{prefix}\n{_join(body)}"
        pages = [u.page for u in body if u.page is not None]
        rows = [u.row for u in body if u.row is not None]
        return ChunkDraft(
            content_type,
            text,
            self.count(text),
            page_start=min(pages, default=None),
            page_end=max(pages, default=None),
            section_path=section,
            row_start=min(rows, default=None),
            row_end=max(rows, default=None),
        )

    def _prefix(self, title: str, section: str | None) -> str:
        """Context line; a very long path keeps its most specific part."""
        prefix = f"{title} > {section}" if section else title
        limit = self.config.max_tokens // 4
        while self.count(prefix) > limit:
            prefix = "… " + prefix[max(1, len(prefix) // 4) :].lstrip("… ")
        return prefix

    def _units(self, block: Block, target: int) -> list[_Unit]:
        if self.count(block.text) <= target:
            return [_Unit(block.text, block.page, block.row_number, "\n")]
        pieces: list[str] = []
        for sentence in split_sentences(block.text):
            pieces.extend(self._hard_split(sentence, target))
        return [
            _Unit(piece, block.page, block.row_number, " " if i else "\n") for i, piece in enumerate(pieces)
        ]

    def _hard_split(self, text: str, limit: int) -> list[str]:
        """Cut an over-long sentence between words, and an over-long word anywhere."""
        if self.count(text) <= limit:
            return [text]
        pieces, current = [], ""
        for word in re.findall(r"\S+\s*", text):
            while self.count(word) > limit:
                cut = max(1, len(word) * limit // (self.count(word) + 1))
                if current:
                    pieces.append(current.rstrip())
                    current = ""
                pieces.append(word[:cut])
                word = word[cut:]
            if current and self.count(current + word) > limit:
                pieces.append(current.rstrip())
                current = ""
            current += word
        if current.strip():
            pieces.append(current.rstrip())
        return pieces

    def _overlap(self, buffer: list[_Unit], following: _Unit, target: int) -> list[_Unit]:
        """The end of the previous chunk, at most `overlap_tokens`, starting at a sentence if possible."""
        limit = min(self.config.overlap_tokens, target - self.count(following.text) - 1)
        if limit <= 0:
            return []
        sentences = [
            replace(unit, text=sentence, glue=unit.glue if i == 0 else " ")
            for unit in buffer
            for i, sentence in enumerate(split_sentences(unit.text))
        ]
        tail: list[_Unit] = []
        for unit in reversed(sentences):
            if self.count(_join([unit, *tail])) > limit:
                break
            tail.insert(0, unit)
        if not tail and sentences:
            words = sentences[-1].text.split(" ")
            while len(words) > 1 and self.count(" ".join(words)) > limit:
                words = words[1:]
            if self.count(" ".join(words)) <= limit:
                tail = [replace(sentences[-1], text=" ".join(words))]
        return tail

    # --- tables and sheets --------------------------------------------------------------

    def _table(self, block: Block, title: str) -> list[ChunkDraft]:
        prefix = self._prefix(title, block.section_path)
        header, *rows = block.text.split("\n")
        lead = f"{prefix}\n{header}"
        if not rows or self.count(header) > self.config.max_tokens // 4:
            # Not column names but content (a text box, a form): keep all of it, repeat none of it.
            lead, rows = prefix, [header, *rows]
        bodies = self._pack_rows(rows, lead, limit=None) or [[""]]
        chunks = []
        for body in bodies:
            text = "\n".join([lead, *body]).rstrip()
            chunks.append(
                ChunkDraft(
                    "TABLE",
                    text,
                    self.count(text),
                    page_start=block.page,
                    page_end=block.page,
                    section_path=block.section_path,
                    row_start=block.row_number,
                    row_end=block.row_number,
                )
            )
        return chunks

    def _pack_rows(self, rows: Iterable[str], lead: str, limit: int | None) -> list[list[str]]:
        """Group rows so that `lead` plus a group stays within the target (one row may reach the cap)."""
        room = self.config.max_tokens - self.count(lead) - 8
        target = min(self.config.target_tokens, room)
        groups: list[list[str]] = []
        current: list[str] = []
        for row in rows:
            for piece in self._hard_split(row, room):
                full = limit is not None and len(current) >= limit
                if current and (full or self.count("\n".join([*current, piece])) > target):
                    groups.append(current)
                    current = []
                current.append(piece)
        if current:
            groups.append(current)
        return groups

    def _sheet(self, blocks: list[Block], title: str) -> list[ChunkDraft]:
        header, rows = blocks[0], blocks[1:]
        name = f' > Sheet "{header.sheet_name}"' if header.sheet_name is not None else ""
        place = self._hard_split(f"{title}{name}", self.config.max_tokens // 4)[0]
        columns = self._hard_split(
            "Columns: " + " | ".join(header.columns or []), self.config.max_tokens // 4
        )[0]
        chunks = [self._sheet_summary(header, rows, place, columns), *self._sheet_notes(header, place)]
        by_text = {row.text: row.row_number for row in rows}
        groups: list[tuple[list[str], int, int]] = []
        # Rows are numbered, so packing by text and mapping back keeps exact row ranges even when split.
        lead = f"{place} (rows 1000000–1000000)\n{columns}"
        number = header.row_number or 1
        for group in self._pack_rows((r.text for r in rows), lead, self.config.sheet_rows):
            first = last = None
            for line in group:
                found = by_text.get(line) or _row_number(line)
                number = found or number
                first = first or number
                last = number
            groups.append((group, first or number, last or number))
        for group, start, end in groups:
            text = "\n".join([f"{place} (rows {start}–{end})", columns, *group])
            chunks.append(
                ChunkDraft(
                    "SHEET_ROWS",
                    text,
                    self.count(text),
                    sheet_name=header.sheet_name,
                    row_start=start,
                    row_end=end,
                )
            )
        return chunks

    def _sheet_summary(self, header: Block, rows: list[Block], place: str, columns: str) -> ChunkDraft:
        lines = [f"{place} (overview)", columns, f"Number of data rows: {header.row_count or 0}"]
        if header.text:
            lines.append(f"Notes above the table: {header.text}")
        for line in [*(row.text for row in rows[:3])]:
            lines.append(line)
        text = self._hard_split_lines(lines)
        return ChunkDraft("SHEET_SUMMARY", text, self.count(text), sheet_name=header.sheet_name)

    def _sheet_notes(self, header: Block, place: str) -> list[ChunkDraft]:
        """Text above the table that is too long for the overview gets chunks of its own."""
        if self.count(header.text) <= self.config.max_tokens // 4:
            return []
        lead = f"{place} (notes above the table)"
        texts = ["\n".join([lead, *body]) for body in self._pack_rows([header.text], lead, None)]
        return [ChunkDraft("SHEET_SUMMARY", t, self.count(t), sheet_name=header.sheet_name) for t in texts]

    def _hard_split_lines(self, lines: list[str]) -> str:
        """Join as many lines as fit under the cap; the last one may be cut."""
        text = lines[0]
        for line in lines[1:]:
            room = self.config.max_tokens - self.count(text) - 2
            if room < 8:
                break
            text = f"{text}\n{self._hard_split(line, room)[0]}"
        return text


def _join(units: list[_Unit]) -> str:
    return "".join((unit.glue if i else "") + unit.text for i, unit in enumerate(units))


def _row_number(line: str) -> int | None:
    match = re.match(r"^Row (\d+):", line)
    return int(match.group(1)) if match else None


def _group_key(block: Block) -> tuple[str, str | None, str | None]:
    if block.kind in (BlockKind.SHEET_HEADER, BlockKind.SHEET_ROW):
        return "sheet", block.sheet_name, None
    if block.kind is BlockKind.TABLE:
        return "table", block.section_path, None
    if block.kind is BlockKind.HEADING:
        return "heading", block.section_path, None
    return "text", block.section_path, None


def _prepare_headings(blocks: list[Block], title: str) -> Iterable[Block]:
    """Headings live on in context lines. Two kinds would be lost there and become paragraphs:
    a heading with nothing below it, and a document title that differs from the library title."""
    for index, block in enumerate(blocks):
        if block.kind is BlockKind.HEADING and block.level == 0:
            if re.sub(r"[\W_]", "", block.text).lower() != re.sub(r"[\W_]", "", title).lower():
                yield replace(block, kind=BlockKind.PARAGRAPH)
            continue
        if block.kind is BlockKind.HEADING:
            following = blocks[index + 1] if index + 1 < len(blocks) else None
            childless = following is None or (
                following.kind is BlockKind.HEADING and (following.level or 0) <= (block.level or 0)
            )
            if childless:
                yield replace(block, kind=BlockKind.PARAGRAPH)
                continue
        yield block
