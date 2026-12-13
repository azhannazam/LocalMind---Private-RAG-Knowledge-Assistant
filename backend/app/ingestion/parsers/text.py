"""Plain text and Markdown."""

import re
from pathlib import Path

from app.ingestion.blocks import Block, BlockKind, ParseResult, SectionTracker, clean

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_LIST_ITEM = re.compile(r"^\s*([-*+•]|\d+[.)])\s+")


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


class TextParser:
    def __init__(self, *, markdown: bool = False) -> None:
        self.markdown = markdown

    def parse(self, path: Path) -> ParseResult:
        blocks: list[Block] = []
        section = SectionTracker()
        buffer: list[str] = []
        number = 0

        def emit(kind: BlockKind, text: str, level: int | None = None) -> None:
            nonlocal number
            number += 1
            blocks.append(Block(kind, text, section_path=section.path, row_number=number, level=level))

        def flush() -> None:
            text = clean(" ".join(buffer))
            if text:
                emit(BlockKind.LIST if _LIST_ITEM.match(buffer[0]) else BlockKind.PARAGRAPH, text)
            buffer.clear()

        in_code = False
        for line in decode(path.read_bytes()).splitlines():
            if self.markdown and line.lstrip().startswith("```"):
                in_code = not in_code
                continue
            heading = _MD_HEADING.match(line) if self.markdown and not in_code else None
            if heading:
                flush()
                level = len(heading.group(1))
                section.enter(level, clean(heading.group(2)))
                emit(BlockKind.HEADING, clean(heading.group(2)), level)
            elif not line.strip():
                flush()
            else:
                if _LIST_ITEM.match(line):
                    flush()
                buffer.append(line)
        flush()
        return ParseResult(blocks)
