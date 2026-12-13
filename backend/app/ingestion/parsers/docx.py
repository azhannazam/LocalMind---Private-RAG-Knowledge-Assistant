"""Word documents with `python-docx`: headings, paragraphs, lists and tables in document order."""

import re
from pathlib import Path
from typing import Any

import docx
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.ingestion.blocks import (
    Block,
    BlockKind,
    ParseError,
    ParseResult,
    SectionTracker,
    clean,
    render_table,
)

_HEADING = re.compile(r"^heading\s*([1-9])$", re.IGNORECASE)
_SKIPPED = {
    qn("w:del"),
    qn("w:moveFrom"),
    "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback",
}


class DocxParser:
    def parse(self, path: Path) -> ParseResult:
        try:
            document = docx.Document(str(path))
            blocks = _read(document)
        except Exception as exc:
            raise ParseError("CORRUPT_FILE", "The Word document is damaged and cannot be read.") from exc
        return ParseResult(blocks)


def _read(document: Any) -> list[Block]:
    blocks: list[Block] = []
    section = SectionTracker()
    number = 0
    for element in _body_elements(document.element.body):
        if element.tag == qn("w:tbl"):
            number += 1
            rows = _table_rows(Table(element, document))
            if rows:
                text = render_table(rows)
                blocks.append(Block(BlockKind.TABLE, text, section_path=section.path, row_number=number))
            continue
        text = clean(_visible_text(element))
        if not text:
            continue
        number += 1
        paragraph = Paragraph(element, document)
        level = _heading_level(paragraph)
        if level is not None:
            if level > 0:  # 0 is the document title, which is not a section
                section.enter(level, text)
            kind = BlockKind.HEADING
        else:
            kind = BlockKind.LIST if _is_list(paragraph) else BlockKind.PARAGRAPH
        blocks.append(Block(kind, text, section_path=section.path, row_number=number, level=level))
    return blocks


def _body_elements(container: Any) -> Any:
    """Paragraphs and tables in order, looking inside content controls (`w:sdt`)."""
    for child in container.iterchildren():
        if child.tag in (qn("w:p"), qn("w:tbl")):
            yield child
        elif child.tag in (qn("w:sdt"), qn("w:sdtContent"), qn("w:ins"), qn("w:customXml")):
            yield from _body_elements(child)


def _visible_text(element: Any) -> str:
    """Text as the reader sees it: tracked insertions are kept, deletions are ignored."""
    parts: list[str] = []
    for child in element.iterchildren():
        if child.tag in _SKIPPED:
            continue
        if child.tag == qn("w:t"):
            parts.append(child.text or "")
        elif child.tag in (qn("w:tab"), qn("w:br"), qn("w:cr")):
            parts.append(" ")
        elif child.tag == qn("w:noBreakHyphen"):
            parts.append("-")
        elif child.tag != qn("w:pPr"):
            parts.append(_visible_text(child))
            if child.tag == qn("w:p"):
                parts.append(" ")
    return "".join(parts)


def _heading_level(paragraph: Paragraph) -> int | None:
    style = paragraph.style
    while style is not None:
        name = style.name or ""
        if name == "Title":
            return 0
        if match := _HEADING.match(name):
            return int(match.group(1))
        style = style.base_style
    return None


def _is_list(paragraph: Paragraph) -> bool:
    style_name = (paragraph.style.name or "") if paragraph.style is not None else ""
    properties = paragraph._p.pPr
    return style_name.startswith("List") or (properties is not None and properties.numPr is not None)


def _table_rows(table: Table) -> list[list[str]]:
    rows = []
    for row in table.rows:
        cells, seen = [], set()
        for cell in row.cells:
            if id(cell._tc) not in seen:  # a horizontally merged cell is reported once per column
                seen.add(id(cell._tc))
                cells.append(clean(_visible_text(cell._tc)))
        if any(cells):
            rows.append(cells)
    return rows
