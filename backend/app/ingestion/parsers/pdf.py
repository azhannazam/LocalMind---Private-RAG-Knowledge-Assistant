"""PDF text, tables and headings with `pdfplumber`; optional OCR for scanned pages."""

import re
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Any

import pdfplumber

from app.ingestion.blocks import (
    Block,
    BlockKind,
    ParseError,
    ParseResult,
    SectionTracker,
    clean,
    render_table,
)

HEADING_RATIO = 1.15
REPEAT_SHARE = 0.6
MARGIN_SHARE = 0.15  # only lines in the top / bottom 15 % can be running headers or footers
MIN_PAGE_CHARS = 20

_NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+\S")
_TOC_LEADER = re.compile(r"(\.\s?){4,}\s*\d+\s*$")
_CID = re.compile(r"\(cid:\d+\)")  # how pdfminer writes a glyph without a Unicode mapping
_SEPARATOR = re.compile(r"(\t|\s[|·•–—-]\s)")
_PAGE_WORD = re.compile(
    r"\b(page|p\.|pg\.?|seite|página|pagina|halaman)\s*(\d{1,4})(?:\s*(?:of|/|von|de|dari)\s*\d{1,4})?(?!\w)",
    re.IGNORECASE,
)
_PAGE_OF = re.compile(r"^(\d{1,4})\s*(?:of|/|von|de|dari)\s*(\d{1,4})$", re.IGNORECASE)
_LONE_NUMBER = re.compile(r"^[-–(]?\s*(\d{1,4}|[ivxl]{1,7})\s*[-–)]?$", re.IGNORECASE)
_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50}
_BULLET = re.compile(r"^([•‣◦▪●·*–-]|\(?[a-z0-9]{1,2}[.)])\s+\S", re.IGNORECASE)


@dataclass(slots=True)
class Line:
    text: str
    page: int
    top: float
    bottom: float
    size: float
    bold: bool
    zone: str  # "top", "bottom" or "" : where running headers and footers live
    gap: float = 0.0  # white space above, within the same column
    spaced: str = ""  # the text with a tab wherever the layout leaves a wide space


@dataclass(slots=True)
class Table:
    rows: list[list[str]]
    page: int
    top: float
    left: float = 0.0
    right: float = 0.0
    ends_low: bool = False  # reaches the lower part of the page, so it may continue on the next one
    starts_high: bool = False
    bold_header: bool = False


@dataclass(slots=True)
class PageContent:
    number: int
    items: list[Line | Table] = field(default_factory=list)
    body_size: float = 0.0
    empty: bool = False
    unreadable: bool = False  # only pictures, or glyphs that map to no characters


class PdfParser:
    def __init__(self, *, ocr_enabled: bool = False, max_pages: int = 1000) -> None:
        self.ocr_enabled = ocr_enabled
        self.max_pages = max_pages

    def parse(self, path: Path) -> ParseResult:
        try:
            with pdfplumber.open(path) as pdf:
                page_count = len(pdf.pages)
                if page_count > self.max_pages:
                    raise ParseError("FILE_TOO_LARGE", f"The PDF has more than {self.max_pages} pages.")
                pages, scanned = [], []
                for number, page in enumerate(pdf.pages, start=1):
                    content = _read_page(page, number)
                    pages.append(content)
                    if content.unreadable:
                        scanned.append(number)
                    page.close()
        except ParseError:
            raise
        except Exception as exc:
            if "password" in repr(exc).lower() or "password" in repr(exc.__context__).lower():
                raise ParseError("PDF_ENCRYPTED", "The PDF is password-protected.") from exc
            raise ParseError("CORRUPT_FILE", "The PDF is damaged and cannot be read.") from exc

        ocr_text = self._ocr(path, scanned) if scanned else {}
        empty = sum(1 for page in pages if page.empty and not ocr_text.get(page.number))
        if page_count == 0 or empty > 0.8 * page_count:
            raise ParseError("NO_EXTRACTABLE_TEXT", self._no_text_message(bool(scanned)))

        _drop_running_lines(pages)
        _repeat_headers_of_continued_tables(pages)
        warnings = []
        if missing := [n for n in scanned if not ocr_text.get(n)]:
            warnings.append(f"{len(missing)} scanned page(s) without a text layer were skipped.")
        blocks = _Assembler(pages, ocr_text).run()
        return ParseResult(blocks, page_count=page_count, used_ocr=bool(ocr_text), warnings=warnings)

    def _no_text_message(self, scanned: bool) -> str:
        if not scanned:
            return "No text was found in this PDF."
        if self.ocr_enabled and shutil.which("tesseract") is None:
            return "This PDF contains scanned images only. Install Tesseract to enable text recognition."
        if self.ocr_enabled:
            return "This PDF contains scanned images and no text could be recognised."
        return "This PDF contains scanned images only. Enable OCR or upload a version with selectable text."

    def _ocr(self, path: Path, pages: list[int]) -> dict[int, str]:
        if not self.ocr_enabled or shutil.which("tesseract") is None:
            return {}
        import pypdfium2
        import pytesseract

        texts: dict[int, str] = {}
        document = pypdfium2.PdfDocument(path)
        try:
            for number in pages:
                image = document[number - 1].render(scale=300 / 72).to_pil()
                text = pytesseract.image_to_string(image, timeout=120).strip()
                if len(text) >= MIN_PAGE_CHARS:
                    texts[number] = text
        finally:
            document.close()
        return texts


# --- page reading ---------------------------------------------------------------


def _covered_by_image(page: Any) -> bool:
    area = float(page.width) * float(page.height)
    return any((i["x1"] - i["x0"]) * (i["bottom"] - i["top"]) > 0.5 * area for i in page.images)


def _read_page(page: Any, number: int) -> PageContent:
    content = PageContent(number)
    words = page.extract_words(extra_attrs=["size", "fontname"], x_tolerance=2, y_tolerance=3)
    raw = sum(len(word["text"]) for word in words)
    for word in words:
        word["text"] = _readable(word["text"])
    words = [word for word in words if word["text"]]
    readable = sum(len(word["text"]) for word in words)
    if not words or (readable < MIN_PAGE_CHARS and (raw >= 2 * MIN_PAGE_CHARS or _covered_by_image(page))):
        content.empty = True
        content.unreadable = raw > 0 or _covered_by_image(page)
        return content

    tables, boxes = [], []
    for found in page.find_tables():
        rows = [[clean(_CID.sub("", cell or "")) for cell in row] for row in found.extract()]
        rows = [row for row in rows if any(row)]
        if len(rows) >= 2 and max(len(row) for row in rows) >= 2:
            boxes.append(found.bbox)
            x0, top, x1, bottom = found.bbox
            first_row = [word for word in words if _inside(word, found.rows[0].bbox)]
            height = float(page.height)
            tables.append(
                Table(
                    rows,
                    number,
                    top,
                    x0,
                    x1,
                    ends_low=bottom > 0.6 * height,
                    starts_high=top < 0.35 * height,
                    bold_header=bool(first_row) and _all_bold(first_row),
                )
            )
    words = [word for word in words if not any(_inside(word, box) for box in boxes)]

    rows_of_words = _cluster_rows(words)
    gutter = _find_gutter(rows_of_words, float(page.width))
    height = float(page.height)
    content.items = _in_reading_order(rows_of_words, tables, gutter, number, height)
    sizes = [line.size for line in content.items if isinstance(line, Line) for _ in line.text]
    content.body_size = median(sizes) if sizes else 0.0
    return content


def _readable(text: str) -> str:
    """A lone unmapped glyph at the start of a line is nearly always a bullet; others carry nothing."""
    return "•" if _CID.fullmatch(text) else _CID.sub("", text)


def _inside(word: dict[str, Any], box: tuple[float, float, float, float]) -> bool:
    x, y = (word["x0"] + word["x1"]) / 2, (word["top"] + word["bottom"]) / 2
    return bool(box[0] <= x <= box[2] and box[1] <= y <= box[3])


Words = list[dict[str, Any]]


def _cluster_rows(words: Words) -> list[Words]:
    rows: list[Words] = []
    for word in sorted(words, key=lambda w: (w["bottom"], w["x0"])):
        if rows and abs(rows[-1][0]["bottom"] - word["bottom"]) <= 3:
            rows[-1].append(word)
        else:
            rows.append([word])
    for row in rows:
        row.sort(key=lambda w: w["x0"])
    return rows


def _find_gutter(rows: list[Words], width: float) -> tuple[float, float] | None:
    """The empty vertical band between two text columns, if the page has one."""
    words = [word for row in rows for word in row]
    if len(words) < 60:
        return None
    crossings = {
        x: sum(1 for w in words if w["x0"] < x + 10 and w["x1"] > x)
        for x in range(int(width * 0.35), int(width * 0.65), 4)
    }
    fewest = min(crossings.values())
    if fewest > 0.03 * len(words):
        return None
    candidates = [x for x, count in crossings.items() if count == fewest]
    left = float(candidates[len(candidates) // 2])
    right = left + 10
    both = [r for r in rows if any(w["x1"] <= left for w in r) and any(w["x0"] >= right for w in r)]
    # Text columns are densely filled; label/value layouts are not and must keep their row order.
    dense = [
        r
        for r in both
        if _ink(r, 0, left) > 0.55 * left * 0.8 and _ink(r, right, width) > 0.35 * (width - right)
    ]
    return (left, right) if len(dense) >= 6 and len(dense) >= 0.5 * len(rows) else None


def _ink(row: Words, start: float, end: float) -> float:
    return float(sum(w["x1"] - w["x0"] for w in row if w["x0"] >= start - 1 and w["x1"] <= end + 1))


def _in_reading_order(
    rows: list[Words], tables: list[Table], gutter: tuple[float, float] | None, page: int, height: float
) -> list[Line | Table]:
    ordered: list[Line | Table] = []
    left: list[Line] = []
    right: list[Line] = []

    def flush() -> None:
        for column in (left, right):
            ordered.extend(_with_gaps(column))
            column.clear()

    pending = sorted(tables, key=lambda t: t.top)
    full: list[Line] = []
    for row in rows:
        while pending and pending[0].top <= row[0]["top"]:
            flush()
            ordered.extend(_with_gaps(full))
            full = []
            ordered.append(pending.pop(0))
        crosses = gutter is None or any(w["x0"] < gutter[1] and w["x1"] > gutter[0] for w in row)
        if crosses or gutter is None:
            flush()
            full.append(_make_line(row, page, height))
            continue
        ordered.extend(_with_gaps(full))
        full = []
        if left_words := [w for w in row if w["x1"] <= gutter[0]]:
            left.append(_make_line(left_words, page, height))
        if right_words := [w for w in row if w["x0"] >= gutter[1]]:
            right.append(_make_line(right_words, page, height))
    ordered.extend(_with_gaps(full))
    flush()
    ordered.extend(pending)
    return ordered


def _all_bold(words: Words) -> bool:
    return all("bold" in w["fontname"].lower() or "black" in w["fontname"].lower() for w in words)


def _make_line(words: Words, page: int, height: float) -> Line:
    top, bottom = min(w["top"] for w in words), max(w["bottom"] for w in words)
    zone = "top" if bottom < height * MARGIN_SHARE else "bottom" if top > height * (1 - MARGIN_SHARE) else ""
    spaced = words[0]["text"]
    for before, word in pairwise(words):
        spaced += ("\t" if word["x0"] - before["x1"] > 2 * word["size"] else " ") + word["text"]
    return Line(
        spaced=spaced,
        text=clean(" ".join(w["text"] for w in words)),
        page=page,
        top=top,
        bottom=bottom,
        size=round(median(w["size"] for w in words), 1),
        bold=_all_bold(words),
        zone=zone,
    )


def _with_gaps(lines: list[Line]) -> list[Line]:
    for previous, line in pairwise(lines):
        line.gap = max(0.0, line.top - previous.bottom)
    return list(lines)


@dataclass(slots=True)
class _MarginLine:
    line: Line
    page: int
    number: int | None = None  # what looks like the page number
    kind: str = ""  # "word" (Page 3), "of" (3/6), "bare" (3) or "roman" (iii)
    alone: bool = True


def _drop_running_lines(pages: list[PageContent]) -> None:
    """Remove headers and footers: same place and, page numbers aside, same text on > 60 % of pages.

    When in doubt a line stays: a leftover footer is noise, a lost invoice number is a wrong answer."""
    if len(pages) < 2:
        return
    found: dict[tuple[int, str], list[_MarginLine]] = defaultdict(list)
    for page in pages:
        for item in page.items:
            if isinstance(item, Line) and item.zone:
                text, margin_line = _without_page_number(item, page.number, len(pages))
                found[round(item.top / 4), text].append(margin_line)
    running: set[int] = set()
    for lines in found.values():
        if len({line.page for line in lines}) > REPEAT_SHARE * len(pages) and _in_step(lines):
            running.update(id(line.line) for line in lines)
    for page in pages:
        page.items = [item for item in page.items if id(item) not in running]


def _without_page_number(line: Line, page: int, page_count: int) -> tuple[str, _MarginLine]:
    """The text with the number that may be its page number replaced by `#`, and that number."""
    parts = [clean(part) if n % 2 == 0 else "|" for n, part in enumerate(_SEPARATOR.split(line.spaced))]
    found = _MarginLine(line, page, alone=len(parts) == 1)
    for n, part in enumerate(parts):
        if match := _PAGE_WORD.search(part):
            parts[n] = part[: match.start()] + "#" + part[match.end() :]
            found.number, found.kind = int(match[2]), "word"
            break
        if match := _PAGE_OF.match(part):
            value, total = int(match[1]), int(match[2])
            if value <= total <= 2 * page_count + 5:  # not a date such as 01/2026
                parts[n] = f"#/{total}"
                found.number, found.kind = value, "of"
                break
        elif match := _LONE_NUMBER.match(part):
            arabic = match[1].isdigit()
            value = int(match[1]) if arabic else _roman(match[1].lower())
            if value <= page + 2:  # "Invoice number   1001" is content
                parts[n] = "#"
                found.number, found.kind = value, "bare" if arabic else "roman"
                break
    return "".join(parts), found


def _in_step(lines: list[_MarginLine]) -> bool:
    """A number is a page number only if it rises together with the pages."""
    numbered = [line for line in lines if line.number is not None]
    if not numbered:
        return True
    if len(numbered) < (2 if numbered[0].alone or numbered[0].kind == "word" else 3):
        return False
    jumps = 0
    for before, after in pairwise(numbered):
        if (after.number or 0) - after.page == (before.number or 0) - before.page:
            continue
        if before.kind == "roman" and after.kind == "bare":
            continue  # the main part starts after the front matter
        if after.kind != "word":
            return False
        jumps += 1
    return jumps <= len(numbered) // 4


def _roman(text: str) -> int:
    values = [_ROMAN[letter] for letter in text]
    return sum(-v if v < after else v for v, after in zip(values, [*values[1:], 0], strict=True))


def _repeat_headers_of_continued_tables(pages: list[PageContent]) -> None:
    """A table that runs over a page break is found once per page; give each part the column names."""
    for before, page in pairwise(pages):
        if not before.items or not page.items:
            continue
        upper, lower = before.items[-1], page.items[0]
        if not isinstance(upper, Table) or not isinstance(lower, Table):
            continue
        header, first = upper.rows[0], lower.rows[0]
        aligned = abs(upper.left - lower.left) < 5 and abs(upper.right - lower.right) < 5
        if (
            not (aligned and upper.ends_low and lower.starts_high)
            or len(header) != len(first)
            or header == first
        ):
            continue
        # A new table has column names of its own: bold, or without other cues shaped like the header above.
        # A bold first row that has numbers where the header has none is a subtotal, not a header.
        if lower.bold_header and _digit_pattern(first) == _digit_pattern(header):
            continue
        if not upper.bold_header and _digit_pattern(first) == _digit_pattern(header) != _digit_pattern(
            upper.rows[-1]
        ):
            continue
        lower.rows.insert(0, header)
        lower.bold_header = upper.bold_header


def _digit_pattern(row: list[str]) -> list[bool]:
    return [bool(re.search(r"\d", cell)) for cell in row]


# --- headings and paragraphs ------------------------------------------------------


class _Assembler:
    def __init__(self, pages: list[PageContent], ocr_text: dict[int, str]) -> None:
        self.pages = pages
        self.ocr_text = ocr_text
        self.blocks: list[Block] = []
        self.section = SectionTracker()
        self.paragraph: list[Line] = []

    def run(self) -> list[Block]:
        headings = self._find_headings()
        for page in self.pages:
            if text := self.ocr_text.get(page.number):
                for part in re.split(r"\n\s*\n", text):
                    if part.strip():
                        self._emit(BlockKind.PARAGRAPH, clean(part), page.number)
                continue
            index = 0
            while index < len(page.items):
                item = page.items[index]
                if isinstance(item, Table):
                    self._flush()
                    self._emit(BlockKind.TABLE, render_table(item.rows), item.page)
                elif id(item) in headings:
                    self._flush()
                    level, text = headings[id(item)], item.text
                    # A heading wrapped over two lines is one heading.
                    while index + 1 < len(page.items) and self._continues(
                        item, page.items[index + 1], headings
                    ):
                        index += 1
                        follower = page.items[index]
                        assert isinstance(follower, Line)
                        text = f"{text} {follower.text}"
                        item = follower
                    if level > 0:  # 0 is the document title, which is not a section
                        self.section.enter(level, text)
                    self._emit(BlockKind.HEADING, text, page.number, level)
                else:
                    self._add_line(item)
                index += 1
            self._flush()
        return self.blocks

    def _find_headings(self) -> dict[int, int]:
        """Maps `id(line)` to its level; empty when detection is not trustworthy."""
        sizes = [p.body_size for p in self.pages if p.body_size]
        document_body = median(sizes) if sizes else 0.0
        found: list[tuple[Line, int]] = []
        total = 0
        for page in self.pages:
            body = min(page.body_size, document_body) or document_body
            for line in page.items:
                if not isinstance(line, Line):
                    continue
                total += 1
                if (
                    len(line.text) > 120
                    or _TOC_LEADER.search(line.text)
                    or not re.search(r"[A-Za-z]", line.text)
                ):
                    continue
                number = _NUMBERED.match(line.text)
                depth = number.group(1).count(".") + 1 if number else 0
                larger = line.size >= HEADING_RATIO * body
                after_number = line.text[number.end() - 1] if number else ""
                numbered = (
                    number is not None
                    and after_number.isupper()
                    and not line.text.endswith((".", ";", ","))
                    and (line.bold or (depth >= 2 and line.gap > 0.6 * line.size))
                )
                if larger or numbered:
                    found.append((line, depth))
        if not found or len(found) > 0.4 * total:
            return {}
        # The largest heading, used once or twice near the start and not numbered, is the document title.
        largest = max(line.size for line, _ in found)
        titles = [(line, depth) for line, depth in found if line.size == largest]
        title = (
            len(titles) <= 2
            and len(found) > len(titles)
            and all(line.page <= 2 and not depth for line, depth in titles)
        )
        # "Introduction" and "1 Scope" in the same size are siblings.
        ranks = sorted(
            {(-line.size, max(depth, 1)) for line, depth in found if not (title and line.size == largest)}
        )
        levels = {rank: index + 1 for index, rank in enumerate(ranks)}
        return {
            id(line): 0 if title and line.size == largest else levels[(-line.size, max(depth, 1))]
            for line, depth in found
        }

    @staticmethod
    def _continues(current: Line, following: Line | Table, headings: dict[int, int]) -> bool:
        return (
            isinstance(following, Line)
            and headings.get(id(following)) == headings[id(current)]
            and following.size == current.size
            and following.gap < 0.6 * current.size
            and _NUMBERED.match(following.text) is None
        )

    def _add_line(self, line: Line) -> None:
        if self.paragraph:
            previous = self.paragraph[-1]
            new_paragraph = (
                line.gap > 0.6 * line.size
                or _BULLET.match(line.text) is not None
                or abs(line.size - previous.size) > 0.6
                or line.top < previous.top  # next column
            )
            if new_paragraph:
                self._flush()
        self.paragraph.append(line)

    def _flush(self) -> None:
        if not self.paragraph:
            return
        text = self.paragraph[0].text
        for line in self.paragraph[1:]:
            if re.search(r"[A-Za-z]-$", text) and line.text[:1].islower():
                text = text[:-1] + line.text
            else:
                text = f"{text} {line.text}"
        kind = BlockKind.LIST if _BULLET.match(text) else BlockKind.PARAGRAPH
        self._emit(kind, text, self.paragraph[0].page)
        self.paragraph = []

    def _emit(self, kind: BlockKind, text: str, page: int, level: int | None = None) -> None:
        if text.strip():
            self.blocks.append(Block(kind, text, page=page, section_path=self.section.path, level=level))
