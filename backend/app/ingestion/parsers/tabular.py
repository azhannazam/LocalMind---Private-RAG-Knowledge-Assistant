"""Excel workbooks and CSV files: header detection and one block per data row."""

import csv
import datetime as dt
import io
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from itertools import chain
from pathlib import Path
from typing import Any

import openpyxl
from lxml import etree
from openpyxl.utils import get_column_letter, range_boundaries

from app.ingestion.blocks import Block, BlockKind, ParseError, ParseResult, clean
from app.ingestion.parsers.text import decode

Row = tuple[int, list[Any]]
_NUMERIC = re.compile(r"^[\s$€£]*[-+]?\d[\d,.\s]*%?$")
_HEADER_SCAN = 10
csv.field_size_limit(50 * 1024 * 1024)  # the upload limit already bounds a field


@dataclass
class _SheetFacts:
    merged: list[tuple[int, int, int, int]] = field(
        default_factory=list
    )  # min_col, min_row, max_col, max_row
    uncalculated: int = 0
    groups: dict[int, dict[int, Any]] = field(default_factory=dict)  # row → column → merged value


class XlsxParser:
    def __init__(self, *, max_cells: int = 200_000) -> None:
        self.max_cells = max_cells

    def parse(self, path: Path) -> ParseResult:
        try:
            workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except Exception as exc:
            raise ParseError("CORRUPT_FILE", "The workbook is damaged and cannot be read.") from exc
        blocks: list[Block] = []
        warnings: list[str] = []
        budget = _Budget(self.max_cells)
        sheets = uncalculated = 0
        try:
            for sheet in workbook.worksheets:
                if sheet.sheet_state != "visible" or budget.exhausted:
                    continue
                facts = _sheet_facts(sheet)
                uncalculated += facts.uncalculated
                sheet.reset_dimensions()  # some writers store a wrong used range
                rows = _fill_merged(enumerate(sheet.iter_rows(values_only=True), start=1), facts)
                sheet_blocks = sheet_to_blocks(budget.limit(rows), sheet.title, facts.groups)
                if sheet_blocks:
                    sheets += 1
                    blocks.extend(sheet_blocks)
        except ParseError:
            raise
        except Exception as exc:
            raise ParseError("CORRUPT_FILE", "The workbook is damaged and cannot be read.") from exc
        finally:
            workbook.close()
        if budget.exhausted:
            warnings.append(f"Only the first {self.max_cells:,} cells were indexed; the rest was skipped.")
        if uncalculated:
            warnings.append(
                f"{uncalculated} formula cell(s) have no saved result and were skipped. "
                "Open and save the workbook in Excel, then replace the file."
            )
        return ParseResult(blocks, sheet_count=sheets, warnings=warnings)


class CsvParser:
    def __init__(self, *, max_cells: int = 200_000) -> None:
        self.max_cells = max_cells

    def parse(self, path: Path) -> ParseResult:
        text = decode(path.read_bytes())
        try:
            dialect: Any = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        dialect.doublequote = True  # the sniffer turns it off when its sample has no doubled quote
        budget = _Budget(self.max_cells)
        try:
            rows = ((n, list(row)) for n, row in enumerate(csv.reader(io.StringIO(text), dialect), start=1))
            blocks = sheet_to_blocks(budget.limit(rows), None)
        except csv.Error as exc:
            raise ParseError("CORRUPT_FILE", "The CSV file cannot be read.") from exc
        warnings = (
            [f"Only the first {self.max_cells:,} cells were indexed; the rest was skipped."]
            if budget.exhausted
            else []
        )
        return ParseResult(blocks, warnings=warnings)


class _Budget:
    """Stops reading once the configured number of non-empty cells has been used."""

    def __init__(self, cells: int) -> None:
        self.left = cells
        self.exhausted = False

    def limit(self, rows: Iterable[Row]) -> Iterator[Row]:
        for number, values in rows:
            used = sum(1 for value in values if not _blank(value))
            if used > self.left:
                self.exhausted = True
                return
            self.left -= used
            yield number, values


def _sheet_facts(sheet: Any) -> _SheetFacts:
    """Merged ranges and formulas without a cached value, which `read_only` mode does not expose."""
    facts = _SheetFacts()
    archive = sheet.parent._archive
    with archive.open(sheet._worksheet_path) as stream:
        parser = etree.iterparse(stream, events=("end",), resolve_entities=False, no_network=True)
        for _, element in parser:
            tag = etree.QName(element).localname
            if tag == "c":
                children = {etree.QName(child).localname: child for child in element}
                if "f" in children and not (("v" in children and children["v"].text) or "is" in children):
                    facts.uncalculated += 1
                element.clear()
            elif tag == "row":
                element.clear()
            elif tag == "mergeCell":
                bounds = range_boundaries(element.get("ref"))
                facts.merged.append(tuple(int(b or 0) for b in bounds))  # type: ignore[arg-type]
    return facts


def _fill_merged(rows: Iterable[tuple[int, Any]], facts: _SheetFacts) -> Iterator[Row]:
    """Vertically merged cells repeat their top-left value, so every row is complete on its own.

    Horizontal merges are only noted in `facts.groups`: repeating a title across columns would make it
    look like a header.
    """
    vertical = [m for m in facts.merged if m[3] > m[1]]
    horizontal = {(m[1], m[0]): m[2] for m in facts.merged if m[2] > m[0]}
    current: dict[tuple[int, int, int, int], Any] = {}
    for number, row in rows:
        values = list(row)
        for (first_row, column), last_column in horizontal.items():
            if first_row == number and column <= len(values) and not _blank(values[column - 1]):
                group = facts.groups.setdefault(number, {})
                group.update(dict.fromkeys(range(column, last_column + 1), values[column - 1]))
        for area in vertical:
            column, first, _, last = area
            if first <= number <= last and column <= len(values):
                if number == first:
                    current[area] = values[column - 1]
                elif _blank(values[column - 1]):
                    values[column - 1] = current.get(area)
        yield number, values


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat(" ", "minutes")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dt.time):
        return value.isoformat("minutes")
    if isinstance(value, float):
        return f"{value:.0f}" if value.is_integer() and abs(value) < 1e21 else f"{value:.15g}"
    return clean(str(value))


def _is_label(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and _NUMERIC.match(value) is None


def _types_differ(upper: list[Any], lower: list[Any]) -> bool:
    """A text above a number or date. Empty cells say nothing."""
    pairs = zip(upper, lower, strict=False)
    return any(_is_label(a) != _is_label(b) for a, b in pairs if not _blank(a) and not _blank(b))


def find_header(rows: list[Row]) -> int | None:
    """Index of the header row among the first rows, or None.

    Candidates are rows with at least 60 % text cells (TSD 9.2). The first one that consists of short,
    distinct labels is the header, unless it turns out to be a note above the real one
    (`_is_better_header`). Comparing types alone would pick a data row above an odd value.
    """
    width = max((len(values) for _, values in rows), default=0)
    if width == 0:
        return None
    best: int | None = None
    for index, (_, values) in enumerate(rows[:_HEADER_SCAN]):
        if index + 1 >= len(rows):
            break
        if best is None and _is_year_header(values, rows[index + 1][1]):
            return index
        labels = [v for v in values if _is_label(v)]
        filled = [v for v in values if not _blank(v)]
        if len(labels) < 0.6 * width or len(labels) < len(filled):
            continue
        if best is None:
            distinct = len({clean(v).lower() for v in labels}) == len(labels)
            if _types_differ(values, rows[index + 1][1]) or (distinct and all(len(v) <= 120 for v in labels)):
                best = index
        elif _is_better_header(rows, best, index):
            return index
    return best


def _is_year_header(values: list[Any], following: list[Any]) -> bool:
    """`Department | 2024 | 2025 | Total`: ascending years between labels are column names."""

    def years(row: list[Any]) -> list[int]:
        return [
            int(v) for v in row if re.fullmatch(r"(?:19|20)\d\d", format_value(v) if v is not None else "")
        ]

    found = years(values)
    return (
        len(found) >= 2
        and found == sorted(set(found))
        and _is_label(values[0])
        and len(found) + sum(map(_is_label, values)) == len(values)  # gaps: merged years above the names
        and not years(following)
    )


def _is_better_header(rows: list[Row], current: int, index: int) -> bool:
    """Is the row at `index` the header, and the one at `current` only a note such as `Prepared by | Ann`?

    Only a row that names more columns can be. With equal widths a first data row such as `Ann | pending`
    looks exactly like a header below a note, and data below a header is far more common."""
    (old_number, old), (number, values) = rows[current], rows[index]
    if sum(1 for v in values if not _blank(v)) <= sum(1 for v in old if not _blank(v)):
        return False
    return _types_differ(values, rows[index + 1][1]) or (index == current + 1 and number > old_number + 1)


def _column_names(header: list[Any], width: int) -> list[str]:
    names: list[str] = []
    for position in range(width):
        raw = header[position] if position < len(header) else None
        name = format_value(raw) if not _blank(raw) else f"Column {get_column_letter(position + 1)}"
        repeats = sum(1 for n in names if n == name or n.startswith(f"{name} ("))
        names.append(f"{name} ({repeats + 1})" if repeats else name)
    return names


def _with_groups(header: Row, offset: int, above: int | None, groups: dict[int, dict[int, Any]]) -> list[Any]:
    """`2025` merged over `Plan | Actual` makes the columns `2025 Plan` and `2025 Actual`."""
    group = groups.get(above or 0, {})
    if above != header[0] - 1 or len(set(map(str, group.values()))) < 2:
        return header[1]
    return [
        f"{format_value(group[column])} {format_value(value)}"
        if column in group and not _blank(value)
        else value
        for column, value in enumerate(header[1], start=offset + 1)
    ]


def sheet_to_blocks(
    rows: Iterator[Row], sheet_name: str | None, groups: dict[int, dict[int, Any]] | None = None
) -> list[Block]:
    non_empty = ((n, v) for n, v in rows if any(not _blank(x) for x in v))
    head: list[Row] = []
    for row in non_empty:
        head.append((row[0], _trim(row[1])))
        if len(head) > _HEADER_SCAN:
            break
    if not head:
        return []
    # Leading empty columns would count against the header's fill rate.
    offset = min(next(i for i, v in enumerate(values) if not _blank(v)) for _, values in head)
    head = [(number, values[offset:]) for number, values in head]
    width = max(len(values) for _, values in head)
    header = find_header(head)
    if header is None:
        names = [f"Column {get_column_letter(offset + i + 1)}" for i in range(width)]
        notes, data = "", head
    else:
        above = head[header - 1][0] if header else None
        names = _column_names(_with_groups(head[header], offset, above, groups or {}), width)
        notes = "; ".join(format_value(v) for _, values in head[:header] for v in values if not _blank(v))
        data = head[header + 1 :]

    blocks: list[Block] = []
    rest = ((number, _trim(values)[offset:]) for number, values in non_empty)
    for number, values in chain(data, rest):
        while len(values) > len(names):
            names.append(f"Column {get_column_letter(offset + len(names) + 1)}")
        cells = [f"{names[i]} = {format_value(v)}" for i, v in enumerate(values) if not _blank(v)]
        if cells:
            text = f"Row {number}: {'; '.join(cells)}"
            blocks.append(Block(BlockKind.SHEET_ROW, text, sheet_name=sheet_name, row_number=number))
    summary = Block(
        BlockKind.SHEET_HEADER,
        notes,
        sheet_name=sheet_name,
        row_number=head[header][0] if header is not None else head[0][0],
        columns=names,
        row_count=len(blocks),
    )
    return [summary, *blocks]


def _trim(values: list[Any]) -> list[Any]:
    end = len(values)
    while end and _blank(values[end - 1]):
        end -= 1
    return list(values[:end])
