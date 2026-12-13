import datetime as dt

import docx
import pytest
from openpyxl import Workbook

from app.ingestion.blocks import BlockKind, ParseError
from app.ingestion.chunker import Chunker, ChunkingConfig
from app.ingestion.parsers.docx import DocxParser
from app.ingestion.parsers.tabular import CsvParser, XlsxParser, format_value
from app.ingestion.parsers.text import TextParser


def save(tmp_path, document, name):
    path = tmp_path / name
    document.save(path)
    return path


# --- Word ---


def test_docx_structure(tmp_path):
    d = docx.Document()
    d.add_heading("3 Payments", 1)
    d.add_paragraph("Intro text.")
    d.add_heading("3.2 Approval process", 2)
    d.add_paragraph("Two approvals are required.")
    d.add_paragraph("first step", style="List Bullet")
    table = d.add_table(rows=2, cols=2)
    for cell, text in zip(
        [c for r in table.rows for c in r.cells], ["Role", "Limit", "Manager", "5000"], strict=True
    ):
        cell.text = text
    d.add_heading("4 Other", 1)
    d.add_paragraph("Last.")
    d.sections[0].header.paragraphs[0].text = "HEADER TEXT"
    blocks = DocxParser().parse(save(tmp_path, d, "a.docx")).blocks
    assert [b.kind for b in blocks] == [
        BlockKind.HEADING, BlockKind.PARAGRAPH, BlockKind.HEADING, BlockKind.PARAGRAPH,
        BlockKind.LIST, BlockKind.TABLE, BlockKind.HEADING, BlockKind.PARAGRAPH,
    ]  # fmt: skip
    assert blocks[3].section_path == "3 Payments > 3.2 Approval process"
    assert blocks[5].text == "Role | Limit\nManager | 5000"
    assert blocks[7].section_path == "4 Other"
    assert not any("HEADER TEXT" in b.text for b in blocks)


def test_docx_without_headings_has_paragraph_numbers(tmp_path):
    d = docx.Document()
    for text in ("one", "", "two"):
        d.add_paragraph(text)
    blocks = DocxParser().parse(save(tmp_path, d, "a.docx")).blocks
    assert [(b.row_number, b.section_path) for b in blocks] == [(1, None), (2, None)]


def test_docx_tracked_changes_and_merged_cells(tmp_path):
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    d = docx.Document()
    p = d.add_paragraph("Limit is ")
    ns = nsdecls("w")
    p._p.append(parse_xml(f'<w:del {ns} w:id="1" w:author="a"><w:r><w:delText>OLD</w:delText></w:r></w:del>'))
    p._p.append(parse_xml(f'<w:ins {ns} w:id="2" w:author="a"><w:r><w:t>NEW</w:t></w:r></w:ins>'))
    table = d.add_table(rows=2, cols=3)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "wide"
    table.cell(0, 2).text = "x"
    table.cell(1, 0).text = "a"
    blocks = DocxParser().parse(save(tmp_path, d, "a.docx")).blocks
    assert blocks[0].text == "Limit is NEW"
    assert blocks[1].text.split("\n")[0] == "wide | x"


def test_corrupt_docx(tmp_path):
    path = tmp_path / "a.docx"
    path.write_bytes(b"PK\x03\x04 not a zip")
    with pytest.raises(ParseError) as error:
        DocxParser().parse(path)
    assert error.value.code == "CORRUPT_FILE"


# --- Excel ---


def test_xlsx_title_block_header_dates_merges_hidden_and_empty_rows(tmp_path):
    w = Workbook()
    s = w.active
    s.title = "Limits"
    s["A1"] = "Approval limits 2026"
    s.merge_cells("A1:D1")
    s.append([])
    s.append(["Role", "Department", "Approval limit", "Valid from"])
    s.append(["Manager", "Operations", 5000, dt.date(2026, 1, 1)])
    s.append(["Director", None, 50000.0, dt.datetime(2026, 2, 1, 8, 30)])
    s.append([])
    s.append(["Lead", "IT", 0.1 + 0.2, None])
    s.merge_cells("B4:B5")
    w.create_sheet("Empty")
    hidden = w.create_sheet("Hidden")
    hidden.append(["secret"])
    hidden.sheet_state = "hidden"
    second = w.create_sheet("Notes")
    second.append([1, 2])
    second.append([3, 4])

    result = XlsxParser().parse(save(tmp_path, w, "a.xlsx"))
    assert result.sheet_count == 2
    header, *rows = [b for b in result.blocks if b.sheet_name == "Limits"]
    assert header.kind is BlockKind.SHEET_HEADER
    assert header.columns == ["Role", "Department", "Approval limit", "Valid from"]
    assert header.row_count == 3
    assert header.text == "Approval limits 2026"
    assert [r.text for r in rows] == [
        "Row 4: Role = Manager; Department = Operations; Approval limit = 5000; Valid from = 2026-01-01",
        "Row 5: Role = Director; Department = Operations; Approval limit = 50000; Valid from = 2026-02-01 08:30",
        "Row 7: Role = Lead; Department = IT; Approval limit = 0.3",
    ]
    assert not any("secret" in b.text for b in result.blocks)
    notes = [b for b in result.blocks if b.sheet_name == "Notes"]
    assert notes[0].columns == ["Column A", "Column B"]
    assert notes[1].text == "Row 1: Column A = 1; Column B = 2"


def test_xlsx_all_text_table_still_finds_header_and_offset(tmp_path):
    w = Workbook()
    s = w.active
    s["B2"], s["C2"] = "Rating", "Meaning"
    s["B3"], s["C3"] = "A", "Preferred"
    s["B4"], s["C4"] = "B", "Approved"
    blocks = XlsxParser().parse(save(tmp_path, w, "a.xlsx")).blocks
    assert blocks[0].columns == ["Rating", "Meaning"]
    assert blocks[1].text == "Row 3: Rating = A; Meaning = Preferred"


def test_xlsx_uncalculated_formulas_and_cell_limit(tmp_path):
    w = Workbook()
    w.active.append(["Item", "Total"])
    for n in range(5):
        w.active.append([f"item {n}", f"=A{n}+1"])
    result = XlsxParser().parse(save(tmp_path, w, "a.xlsx"))
    assert "5 formula cell(s)" in result.warnings[0]
    limited = XlsxParser(max_cells=6).parse(save(tmp_path, w, "a.xlsx"))
    assert "Only the first 6 cells" in limited.warnings[0]
    assert len(limited.blocks) == 5


def test_xlsx_with_50_000_rows(tmp_path):
    w = Workbook(write_only=True)
    sheet = w.create_sheet("Orders")
    sheet.append(["Order", "Supplier", "Amount"])
    for n in range(50_000):
        sheet.append([f"PO-{n:05}", f"Supplier {n % 700}", n])
    result = XlsxParser().parse(save(tmp_path, w, "a.xlsx"))
    chunks = Chunker(ChunkingConfig()).chunk(result.blocks, "Orders")
    assert not result.warnings
    assert chunks[-1].row_end == 50_001
    assert "Order = PO-49999" in chunks[-1].text
    assert max(chunk.token_count for chunk in chunks) <= ChunkingConfig().max_tokens


def test_format_value():
    assert [format_value(v) for v in (True, 3.0, 2.50, 1e-7, dt.time(9, 5), "  a\n b ")] == [
        "TRUE", "3", "2.5", "1e-07", "09:05", "a b",
    ]  # fmt: skip


def test_csv_semicolons_and_encoding(tmp_path):
    path = tmp_path / "a.csv"
    path.write_bytes("Café;Preis\nEins;3,50\nZwei;4,00\n".encode("cp1252"))
    blocks = CsvParser().parse(path).blocks
    assert blocks[0].columns == ["Café", "Preis"]
    assert blocks[1].text == "Row 2: Café = Eins; Preis = 3,50"


def test_markdown_sections_and_code(tmp_path):
    path = tmp_path / "a.md"
    path.write_text("# One\nintro\nmore\n\n## Two\n- a\n- b\n```\n# not a heading\n```\n", encoding="utf-8")
    blocks = TextParser(markdown=True).parse(path).blocks
    assert [(b.kind.value, b.text, b.section_path) for b in blocks] == [
        ("HEADING", "One", "One"),
        ("PARAGRAPH", "intro more", "One"),
        ("HEADING", "Two", "One > Two"),
        ("LIST", "- a", "One > Two"),
        ("LIST", "- b # not a heading", "One > Two"),
    ]


def test_utf16_text(tmp_path):
    path = tmp_path / "a.txt"
    path.write_bytes("Grüße\n\nzwei".encode("utf-16"))
    assert [b.text for b in TextParser().parse(path).blocks] == ["Grüße", "zwei"]


# --- findings of the Phase 2 QA ---


def sheet(tmp_path, *rows, merge=()):
    w = Workbook()
    for row in rows:
        w.active.append(row)
    for area in merge:
        w.active.merge_cells(area)
    header, *data = XlsxParser().parse(save(tmp_path, w, "a.xlsx")).blocks
    return header, [b.text for b in data]


def test_header_is_the_first_label_row_even_with_gaps_below(tmp_path):
    header, rows = sheet(
        tmp_path, ["Name", "Department", "Email"], ["Ann", "HR", "ann@x.org"], ["Bob", "IT", "bob@x.org"],
        ["Cid", "Ops", None],
    )  # fmt: skip
    assert header.columns == ["Name", "Department", "Email"]
    assert rows[-1] == "Row 4: Name = Cid; Department = Ops"


def test_header_with_text_in_a_date_column(tmp_path):
    header, rows = sheet(
        tmp_path, ["Task", "Due"], ["Audit", "TBD"], ["Report", dt.date(2026, 5, 1)], ["Plan", "open"]
    )
    assert header.columns == ["Task", "Due"]
    assert len(rows) == 3


def test_fuller_header_below_partial_notes(tmp_path):
    header, _ = sheet(
        tmp_path, ["Prepared by", "Ann", None], ["Role", "Department", "Limit"], ["Manager", "Finance", 5000]
    )
    assert header.columns == ["Role", "Department", "Limit"]
    assert header.text == "Prepared by; Ann"


def test_merged_group_headers_name_their_columns(tmp_path):
    header, rows = sheet(
        tmp_path, ["Region", "2025", None, "2026", None], [None, "Plan", "Actual", "Plan", "Actual"],
        ["North", 1, 2, 3, 4], merge=("A1:A2", "B1:C1", "D1:E1"),
    )  # fmt: skip
    assert header.columns == ["Region", "2025 Plan", "2025 Actual", "2026 Plan", "2026 Actual"]
    assert rows == ["Row 3: Region = North; 2025 Plan = 1; 2025 Actual = 2; 2026 Plan = 3; 2026 Actual = 4"]


def test_long_numbers_keep_their_digits():
    assert format_value(12345678901234567.0) == "12345678901234568"  # nearest float, no exponent
    assert format_value(12345678901234567) == "12345678901234567"
    assert format_value(0.1 + 0.2) == "0.3"


def test_csv_doubled_quotes_after_the_sample_and_long_fields(tmp_path):
    path = tmp_path / "a.csv"
    filler = "".join(f'Ann,"word, word {n}"\n' for n in range(700))
    path.write_text(f'Name,Comment\n{filler}Zed,"He said ""no"", then left"\nLong,{"x" * 140_000}\n')
    rows = [b.text for b in CsvParser().parse(path).blocks[1:]]
    assert rows[-2].endswith('Name = Zed; Comment = He said "no", then left')
    assert len(rows[-1]) > 140_000


@pytest.mark.parametrize(
    ("rows", "columns"),
    [
        ([["Name", "Limit"], ["Ann", "—"], ["Bob", 5000], ["Cid", 700]], ["Name", "Limit"]),
        ([["Name", "Limit"], [], ["Ann", "pending"], ["Bob", 5]], ["Name", "Limit"]),
        ([["Name", "Dept"], ["Ann", "HR", "late"], ["Bob", "IT"]], ["Name", "Dept", "Column C"]),
        ([["Prepared by", "Ann"], [], ["Name", "Dept", "Mail"], ["Bob", "IT", "b@x"]], ["Name", "Dept", "Mail"]),
        ([["Dept", "Owner", 2024, 2025, "Total"], ["IT", "Ann", 1, 2, 3]], ["Dept", "Owner", "2024", "2025", "Total"]),
        ([["Topic", "Limit"], ["Cash", "none"], ["Card", 5], ["Wire", 6]], ["Topic", "Limit"]),
        ([["Topic", "Answer"], ["How long", "A week"], ["How many", 5], ["Who", "HR"]], ["Topic", "Answer"]),
        ([["Dept", 2024, 2025], ["IT", 1, 2], ["HR", 4, 5]], ["Dept", "2024", "2025"]),
    ],
)  # fmt: skip
def test_header_row_is_told_from_notes_and_data(tmp_path, rows, columns):
    header, _ = sheet(tmp_path, *rows)
    assert header.columns == columns
