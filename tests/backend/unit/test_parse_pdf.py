import io

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.ingestion.blocks import BlockKind, ParseError
from app.ingestion.chunker import Chunker, ChunkingConfig
from app.ingestion.parsers.pdf import PdfParser
from tests.backend.files import pdf_bytes


def parse(tmp_path, data, **options):
    path = tmp_path / "file.pdf"
    path.write_bytes(data)
    return PdfParser(**options).parse(path)


def canvas_pdf(draw, pages=1, **options):
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=A4, **options)
    for number in range(1, pages + 1):
        draw(canvas, number)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def test_page_numbers_and_repeated_header_footer(tmp_path):
    def draw(canvas, number):
        canvas.drawString(72, 800, "ACME Confidential Manual")
        canvas.drawString(72, 500, f"Unique body sentence for sheet number {number} of the manual.")
        canvas.drawString(280, 30, f"Page {number}")

    result = parse(tmp_path, canvas_pdf(draw, 5))
    assert result.page_count == 5
    assert [b.page for b in result.blocks] == [1, 2, 3, 4, 5]
    text = " ".join(b.text for b in result.blocks)
    assert "ACME" not in text
    assert "Page 3" not in text
    assert "sheet number 3" in text


def test_repeated_body_text_is_kept(tmp_path):
    def draw(canvas, number):
        canvas.drawString(72, 450, "The same warning appears on every page body.")
        canvas.drawString(72, 430, f"Entry {number} differs from the others here.")

    result = parse(tmp_path, canvas_pdf(draw, 4))
    assert sum("same warning" in b.text for b in result.blocks) == 4


def test_table_becomes_table_block_and_leaves_running_text(tmp_path):
    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    table = Table([["Role", "Limit"], ["Manager", "5,000"], ["Director", "50,000"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, "black")]))
    SimpleDocTemplate(buffer).build(
        [
            Paragraph("Limits before the table are explained here.", styles["Normal"]),
            Spacer(1, 12),
            table,
            Spacer(1, 12),
            Paragraph("Text after the table.", styles["Normal"]),
        ]
    )
    blocks = parse(tmp_path, buffer.getvalue()).blocks
    assert [b.kind for b in blocks] == [BlockKind.PARAGRAPH, BlockKind.TABLE, BlockKind.PARAGRAPH]
    assert blocks[1].text == "Role | Limit\nManager | 5,000\nDirector | 50,000"
    assert "50,000" not in blocks[0].text + blocks[2].text


def test_headings_build_section_path_and_hyphens_are_repaired(tmp_path):
    def draw(canvas, number):
        canvas.setFont("Helvetica-Bold", 18)
        canvas.drawString(72, 700, f"{number} Payments part {'one' if number == 1 else 'two'}")
        canvas.setFont("Helvetica-Bold", 13)
        canvas.drawString(72, 660, f"{number}.1 Approval process")
        canvas.setFont("Helvetica", 10)
        for index, line in enumerate(
            [
                "Every supplier payment requires two author-",
                "isations before the money is released to",
                "the supplier.",
            ]
        ):
            canvas.drawString(72, 630 - index * 13, line)
        canvas.drawString(72, 560, "A second paragraph follows after a gap in the page.")
        canvas.drawString(72, 520, "5 days later the invoice is archived by the team.")

    blocks = parse(tmp_path, canvas_pdf(draw, 2)).blocks
    body = [b for b in blocks if b.kind is not BlockKind.HEADING]
    assert (
        body[0].text
        == "Every supplier payment requires two authorisations before the money is released to the supplier."
    )
    assert body[0].section_path == "1 Payments part one > 1.1 Approval process"
    assert body[-1].section_path == "2 Payments part two > 2.1 Approval process"
    assert body[2].text.startswith("5 days later"), "a sentence starting with a number is not a heading"


def test_two_columns_are_read_column_by_column(tmp_path):
    left = ["Alpha", "column", "text", "keeps", "going", "in", "the", "left", "half", "of", "page"]
    right = ["Omega", "column", "words", "stay", "in", "the", "right", "half", "of", "this", "page"]

    def draw(canvas, _):
        canvas.setFont("Helvetica", 10)
        for row in range(12):
            canvas.drawString(60, 700 - row * 13, " ".join(left[:9]) + f" L{row}")
            canvas.drawString(320, 700 - row * 13, " ".join(right[:9]) + f" R{row}")

    text = " ".join(b.text for b in parse(tmp_path, canvas_pdf(draw)).blocks)
    assert text.index("L11") < text.index("R0")


def test_encrypted_corrupt_scanned_and_oversized(tmp_path):
    from reportlab.lib.pdfencrypt import StandardEncryption

    encrypted = canvas_pdf(lambda c, n: c.drawString(72, 500, "secret"), encrypt=StandardEncryption("pw"))
    with pytest.raises(ParseError) as error:
        parse(tmp_path, encrypted)
    assert error.value.code == "PDF_ENCRYPTED"

    with pytest.raises(ParseError) as error:
        parse(tmp_path, b"%PDF-1.4 nonsense")
    assert error.value.code == "CORRUPT_FILE"

    with pytest.raises(ParseError) as error:
        parse(tmp_path, scanned_pdf("irrelevant"))
    assert error.value.code == "NO_EXTRACTABLE_TEXT"
    assert "OCR" in error.value.message

    with pytest.raises(ParseError) as error:
        parse(tmp_path, pdf_bytes("a" * 40, "b" * 40, "c" * 40), max_pages=2)
    assert error.value.code == "FILE_TOO_LARGE"


def scanned_pdf(text: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.lib.utils import ImageReader

    image = Image.new("RGB", (1654, 2339), "white")
    ImageDraw.Draw(image).text((150, 300), text, fill="black", font=ImageFont.load_default(size=48))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    buffer.seek(0)
    return canvas_pdf(lambda c, n: c.drawImage(ImageReader(buffer), 0, 0, *A4))


def test_ocr_reads_scanned_pages(tmp_path):
    import shutil

    if shutil.which("tesseract") is None:
        pytest.skip("Tesseract is not installed")
    result = parse(tmp_path, scanned_pdf("Invoices are archived for seven years"), ocr_enabled=True)
    assert result.used_ocr
    assert "archived for seven years" in result.blocks[0].text
    assert result.blocks[0].page == 1


def test_hundred_pages_are_covered(tmp_path):
    def draw(canvas, number):
        canvas.drawString(72, 800, "Running header")
        for row in range(25):
            canvas.drawString(
                72, 700 - row * 20, f"Sentence {row} on sheet {number} talks about topic {number * row}."
            )

    result = parse(tmp_path, canvas_pdf(draw, 100))
    chunks = Chunker(ChunkingConfig()).chunk(result.blocks, "Manual")
    covered = {page for c in chunks for page in range(c.page_start, c.page_end + 1)}
    assert covered == set(range(1, 101))
    assert not any("Running header" in c.text for c in chunks)


# --- findings of the Phase 2 QA ---


def test_unmapped_bullet_glyphs_become_bullets(tmp_path):
    def draw(canvas, _):
        canvas.drawString(72, 500, "Before travelling, an employee must")
        for row, text in enumerate(["book the hotel early", "keep every receipt"]):
            canvas.drawString(72, 480 - 14 * row, "•")  # reportlab writes a glyph without a Unicode mapping
            canvas.drawString(90, 480 - 14 * row, text)

    blocks = parse(tmp_path, canvas_pdf(draw)).blocks
    assert "cid" not in str(blocks)
    assert [b.text for b in blocks if b.kind is BlockKind.LIST] == [
        "• book the hotel early",
        "• keep every receipt",
    ]


def test_numbered_titles_in_the_margin_are_content(tmp_path):
    def draw(canvas, number):
        canvas.drawString(72, 800, "ACME rules")
        canvas.drawString(500, 800, str(number))
        canvas.drawString(72, 780, f"Article {number}")
        canvas.drawString(72, 500, f"The text of the article with index {number} is here.")
        canvas.drawString(72, 40, f"Invoice 100{number} total 250 due in {number} days")
        canvas.drawString(72, 25, f"ACME - Page {number} of 5")

    text = "\n".join(b.text for b in parse(tmp_path, canvas_pdf(draw, 5)).blocks)
    for number in range(1, 6):
        assert f"Article {number}" in text
        assert f"Invoice 100{number}" in text
    assert "ACME" not in text


def test_running_lines_of_a_two_page_file(tmp_path):
    def draw(canvas, number):
        canvas.drawString(72, 800, "Quarterly report")
        canvas.drawString(72, 500, f"Body text that belongs to part {number} only.")

    blocks = parse(tmp_path, canvas_pdf(draw, 2)).blocks
    assert not any("Quarterly" in b.text for b in blocks)


def test_short_pages_are_kept(tmp_path):
    def draw(canvas, number):
        canvas.setFont("Helvetica-Bold", 20)
        if number == 1:
            canvas.drawString(72, 500, "1 Finance")
        elif number == 2:
            canvas.setFont("Helvetica", 10)
            for row in range(4):
                canvas.drawString(72, 500 - 13 * row, f"Money rule {row} is explained in this line.")
        else:
            canvas.setFont("Helvetica", 10)
            canvas.drawString(72, 500, "Code: ZX-9911")

    blocks = parse(tmp_path, canvas_pdf(draw, 3)).blocks
    assert blocks[1].section_path == "1 Finance"
    assert blocks[-1].text == "Code: ZX-9911"
    assert blocks[-1].page == 3


def test_continued_table_repeats_the_column_names(tmp_path):
    buffer = io.BytesIO()
    rows = [["Code", "Name", "Limit"], *[[f"C-{n}", f"Item number {n}", str(n * 10)] for n in range(1, 121)]]
    table = Table(rows)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, "black")]))
    SimpleDocTemplate(buffer).build([table])
    result = parse(tmp_path, buffer.getvalue())
    assert len(result.blocks) == result.page_count >= 3
    assert {b.text.split("\n")[0] for b in result.blocks} == {"Code | Name | Limit"}
    assert sum(b.text.count("C-") for b in result.blocks) == 120
    for chunk in Chunker(ChunkingConfig()).chunk(result.blocks, "T"):
        assert chunk.text.split("\n")[1] == "Code | Name | Limit"


def test_numbered_and_plain_headings_of_one_size_are_siblings(tmp_path):
    def draw(canvas, number):
        canvas.setFont("Helvetica-Bold", 16)
        canvas.drawString(72, 700, ["Introduction", "1 Scope", "2 Payments"][number - 1])
        canvas.setFont("Helvetica", 10)
        for row in range(4):
            canvas.drawString(72, 650 - 13 * row, f"Plain text number {row} under the heading.")

    sections = {b.section_path for b in parse(tmp_path, canvas_pdf(draw, 3)).blocks}
    assert sections == {"Introduction", "1 Scope", "2 Payments"}


ROMAN = ["i", "ii", "iii", "iv", "v", "vi"]


def margin_text(tmp_path, *texts):
    """What remains of one margin line per page; a tab stands for a wide space."""

    def draw(canvas, number):
        left, _, right = texts[number - 1].partition("\t")
        canvas.drawString(72, 30, left)
        canvas.drawRightString(520, 30, right)
        for row in range(4):
            canvas.drawString(72, 600 - 13 * row, f"Body sentence {row} of sheet {number} about payments.")

    blocks = parse(tmp_path, canvas_pdf(draw, len(texts))).blocks
    return [b.text for b in blocks if not b.text.startswith("Body")]


@pytest.mark.parametrize(
    "line",
    [
        "Manual Page {n}", "Manual, page {n} of 6", "Manual | Page {n}", "Page {n} of 6", "{n}/6", "- {n} -",
        "{n}", "Manual\t{n}", "{r}", "Manual\t{r}", "Printed 12.12.2026\tPage {n}", "2026-12-12 14:03",
    ],
)  # fmt: skip
def test_footers_are_removed(tmp_path, line):
    assert margin_text(tmp_path, *(line.format(n=n, r=ROMAN[n - 1]) for n in range(1, 7))) == []


@pytest.mark.parametrize(
    "line",
    [
        "Article {n}", "Invoice number\t{i}", "Room - {i}", "Total due\t{t}", "Invoice {i}", "Items\t{v}",
        "Score\t{v}/10", "Rating - {v}/7", "Period\t0{n}/2026", "0{n}/2026", "Done\t{v} of 12",
        "Answer on page {v}", "{i}",
    ],
)  # fmt: skip
def test_values_in_the_margin_are_kept(tmp_path, line):
    counts = [1, 4, 2, 2, 7, 3]
    lines = [line.format(n=n, i=1000 + n, t=25 * n, v=counts[n - 1]) for n in range(1, 7)]
    assert margin_text(tmp_path, *lines) == [text.replace("\t", " ") for text in lines]


def test_numbering_may_restart_after_the_front_matter(tmp_path):
    assert margin_text(tmp_path, *("Manual\t" + n for n in ["i", "ii", "iii", "1", "2", "3", "4", "5"])) == []


def test_lines_on_too_few_pages_or_out_of_step_are_kept(tmp_path):
    terms = "Payment terms: 30 days net"
    assert margin_text(tmp_path, *([terms, "Plain line"] * 3)).count(terms) == 3
    assert len(margin_text(tmp_path, "Quantity\t1", "Quantity\t2")) == 2
    assert len(margin_text(tmp_path, "Copies\t2", "Copies\t3", "Copies\t1", "Copies\t2")) == 4


def two_tables(tmp_path, upper, lower, *, low=True, bold=False):
    def draw(canvas, number):
        rows = [upper, lower][number - 1]
        style = [("GRID", (0, 0), (-1, -1), 1, "black")]
        if bold and (number == 1 or bold == "both"):
            style.append(("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"))
        table = Table(rows, colWidths=[150] * 2, style=TableStyle(style))
        _, height = table.wrap(0, 0)
        table.drawOn(canvas, 72, 80 if number == 1 and low else 780 - height)

    return [b.text.split("\n")[0] for b in parse(tmp_path, canvas_pdf(draw, 2)).blocks]


def test_continued_tables_are_told_from_new_ones(tmp_path):
    upper = [["Name", "Limit"], ["Ann", "500"]]
    assert two_tables(tmp_path, upper, [["Cid", "700"], ["Dee", "300"]]) == ["Name | Limit"] * 2
    assert two_tables(tmp_path, upper, [["Cid", "none"], ["Dee", "3"]], bold=True) == ["Name | Limit"] * 2
    subtotal = [["Total", "500"], ["Dee", "3"]]
    assert two_tables(tmp_path, upper, subtotal, bold="both") == ["Name | Limit"] * 2
    other = [["Code", "Meaning"], ["Red", "Stop"]]
    words = [["Name", "Role"], ["Ann", "Clerk"]]
    assert two_tables(tmp_path, words, other, bold="both")[1] == "Code | Meaning"
    assert two_tables(tmp_path, words, other, low=False)[1] == "Code | Meaning"
