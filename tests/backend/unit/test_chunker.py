import re
from itertools import pairwise

import pytest

from app.ingestion.blocks import Block, BlockKind
from app.ingestion.chunker import Chunker, ChunkingConfig
from app.ingestion.locations import location_label
from app.ingestion.tokens import estimate_tokens, tokenizer_counter
from app.textutil import split_sentences

CONFIG = ChunkingConfig()


def words(count, tag="w"):
    return " ".join(f"{tag}{i}" for i in range(count))


def paragraph(text, section="1 A", page=1, kind=BlockKind.PARAGRAPH):
    return Block(kind, text, page=page, section_path=section)


def sentences(n, tag="item", start=0):
    return " ".join(f"Sentence about {tag} {i} explains one rule in detail." for i in range(start, start + n))


def body(chunk):
    return chunk.text.split("\n", 1)[1]


def test_limits_overlap_prefix_and_pages():
    blocks = [paragraph(sentences(12, start=i * 12), page=i + 1) for i in range(6)]
    chunks = Chunker(CONFIG).chunk(blocks, "Manual")
    assert len(chunks) >= 2
    for chunk in chunks:
        assert chunk.token_count == estimate_tokens(chunk.text) <= CONFIG.max_tokens
        assert chunk.text.startswith("Manual > 1 A\n")
    assert chunks[0].page_start == 1
    assert chunks[-1].page_end == 6
    for before, after in pairwise(chunks):
        first = split_sentences(body(after))[0]
        assert first in body(before), "adjacent chunks share their boundary sentence(s)"
    joined = " ".join(body(c) for c in chunks)
    assert all(f"item {i} " in joined for i in range(72)), "no text may be lost"


def test_never_crosses_sections():
    blocks = [
        paragraph("Alpha text.", "1 A"),
        paragraph("Beta text.", "2 B"),
        paragraph("Gamma.", "2 B > 2.1 C"),
    ]
    chunks = Chunker(CONFIG).chunk(blocks, "T")
    assert [(c.section_path, body(c)) for c in chunks] == [
        ("1 A", "Alpha text."),
        ("2 B", "Beta text."),
        ("2 B > 2.1 C", "Gamma."),
    ]


def test_tiny_tail_is_merged_into_previous_chunk():
    chunks = Chunker(CONFIG).chunk([paragraph(sentences(28)), paragraph("Short closing remark.")], "T")
    assert len(chunks) == 1
    assert chunks[0].text.endswith("Short closing remark.")
    assert chunks[0].token_count <= CONFIG.max_tokens


@pytest.mark.parametrize("text", [words(3000), "x" * 9000, sentences(200)])
def test_over_long_paragraphs_are_split_without_loss(text):
    chunks = Chunker(CONFIG).chunk([paragraph(text)], "T")
    assert all(c.token_count <= CONFIG.max_tokens for c in chunks)
    squashed = re.sub(r"\s", "", "".join(body(c) for c in chunks))
    for probe in (text[:40], text[len(text) // 2 : len(text) // 2 + 40], text[-40:]):
        assert re.sub(r"\s", "", probe) in squashed


def test_large_table_repeats_header():
    rows = "\n".join(f"Role {i} | {i * 100}" for i in range(400))
    table = paragraph(f"Role | Limit\n{rows}", kind=BlockKind.TABLE)
    chunks = Chunker(CONFIG).chunk([table], "T")
    assert len(chunks) > 1
    assert all(c.content_type == "TABLE" and "\nRole | Limit\n" in c.text for c in chunks)
    assert all(c.token_count <= CONFIG.max_tokens for c in chunks)
    assert sum(c.text.count("Role ") for c in chunks) == 400 + len(chunks)


def sheet(rows, columns=("Role", "Limit")):
    header = Block(
        BlockKind.SHEET_HEADER,
        "",
        sheet_name="Limits",
        row_number=1,
        columns=list(columns),
        row_count=len(rows),
    )
    return [header, *[Block(BlockKind.SHEET_ROW, t, sheet_name="Limits", row_number=n) for n, t in rows]]


def test_sheet_rows_grouped_with_exact_ranges_and_summary():
    rows = [(n, f"Row {n}: Role = R{n}; Limit = {n}") for n in [*range(2, 30), *range(40, 52)]]
    summary, *groups = Chunker(CONFIG).chunk(sheet(rows), "limits")
    assert summary.content_type == "SHEET_SUMMARY"
    assert "Number of data rows: 40" in summary.text
    assert "Row 4:" in summary.text
    assert "Row 5:" not in summary.text
    assert [(c.row_start, c.row_end) for c in groups] == [(2, 21), (22, 51)]
    assert groups[0].text.startswith('limits > Sheet "Limits" (rows 2–21)\nColumns: Role | Limit\nRow 2:')
    for chunk in groups:
        numbers = [int(n) for n in re.findall(r"^Row (\d+):", chunk.text, re.MULTILINE)]
        assert (numbers[0], numbers[-1]) == (chunk.row_start, chunk.row_end)


def test_wide_sheet_rows_respect_cap_and_keep_row_number():
    rows = [(2, "Row 2: " + "; ".join(f"Field {i} = value {i}" for i in range(400))), (3, "Row 3: Role = x")]
    chunks = Chunker(CONFIG).chunk(sheet(rows, [f"Field {i}" for i in range(400)]), "wide")
    assert all(c.token_count <= CONFIG.max_tokens for c in chunks)
    assert [c.row_start for c in chunks[1:-1]] == [2] * (len(chunks) - 2)
    assert chunks[-1].row_end == 3
    assert "value 399" in "".join(c.text for c in chunks)


def test_headings_without_content_are_kept():
    blocks = [
        Block(BlockKind.HEADING, "1 A", page=1, section_path="1 A", level=1),
        Block(BlockKind.HEADING, "1.1 Empty", page=1, section_path="1 A > 1.1 Empty", level=2),
        Block(BlockKind.HEADING, "2 B", page=2, section_path="2 B", level=1),
        paragraph("Text.", "2 B", 2),
    ]
    assert [c.section_path for c in Chunker(CONFIG).chunk(blocks, "T")] == ["1 A > 1.1 Empty", "2 B"]


def test_document_title_is_indexed_only_when_it_adds_information():
    title = Block(BlockKind.HEADING, "Travel Policy", page=1, level=0)
    blocks = [title, paragraph("Text.", "1 A")]
    assert len(Chunker(CONFIG).chunk(blocks, "travel_policy")) == 1
    assert "Travel Policy" in Chunker(CONFIG).chunk(blocks, "scan0042")[0].text


def test_very_long_section_path_leaves_room_for_text():
    chunks = Chunker(CONFIG).chunk([paragraph(sentences(60), section="S " * 2000)], "T")
    assert all(c.token_count <= CONFIG.max_tokens for c in chunks)
    assert len(chunks) < 10


@pytest.mark.parametrize(
    "config", [ChunkingConfig(250, 320, 40), ChunkingConfig(600, 768, 90), ChunkingConfig(50, 100, 0)]
)
def test_other_sizes(config):
    chunks = Chunker(config).chunk([paragraph(sentences(80))], "T")
    assert all(c.token_count <= config.max_tokens for c in chunks)


class Loc:
    content_type = "TEXT"
    page_start = page_end = section_path = sheet_name = row_start = row_end = None

    def __init__(self, **values):
        self.__dict__.update(values)


@pytest.mark.parametrize(
    ("chunk", "label"),
    [
        (
            Loc(page_start=14, page_end=14, section_path="3 Pay > 3.2 Approval process"),
            "p. 14 · § 3.2 Approval process",
        ),
        (Loc(page_start=14, page_end=15), "pp. 14–15"),
        (Loc(section_path="A > B", row_start=3, row_end=4), "§ A > B"),
        (Loc(row_start=7, row_end=7), "paragraph 7"),
        (Loc(row_start=7, row_end=9), "paragraphs 7–9"),
        (
            Loc(content_type="SHEET_ROWS", sheet_name="Limits", row_start=2, row_end=21),
            "Sheet 'Limits', rows 2–21",
        ),
        (Loc(content_type="SHEET_SUMMARY", sheet_name="Limits"), "Sheet 'Limits', overview"),
        (Loc(content_type="SHEET_ROWS", row_start=2, row_end=2), "row 2"),
    ],
)
def test_location_labels(chunk, label):
    assert location_label(chunk) == label


def test_split_sentences():
    text = "Use form A, e.g. Annex 1. It costs 5.50 today! See p. 14. Done?\n1. First step. Next"
    assert split_sentences(text) == [
        "Use form A, e.g. Annex 1.", "It costs 5.50 today!", "See p. 14.", "Done?", "1. First step.", "Next",
    ]  # fmt: skip


def test_local_tokenizer_file(tmp_path):
    from tokenizers import Tokenizer
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import Whitespace

    tokenizer = Tokenizer(WordLevel({"a": 0, "b": 1, "?": 2}, unk_token="?"))
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer.save(str(tmp_path / "t.json"))
    assert tokenizer_counter(tmp_path / "t.json")("a b c") == 3


# --- findings of the Phase 2 QA ---


@pytest.mark.parametrize("rows", [1, 2])
def test_long_first_table_row_is_not_cut(rows):
    rules = " ".join(f"Rule {n} says something important." for n in range(60))
    text = "\n".join([rules, "Signature | Date"][:rows])
    chunks = Chunker(CONFIG).chunk([Block(BlockKind.TABLE, text, page=1, section_path="S")], "T")
    joined = " ".join(body(c) for c in chunks)
    assert [joined.count(f"Rule {n} says") for n in range(60)] == [1] * 60
    assert all(c.token_count <= CONFIG.max_tokens for c in chunks)
    assert ("Signature" in joined) == (rows == 2)


def test_long_notes_above_a_sheet_are_kept():
    notes = "; ".join(f"Note {n} explains a detail." for n in range(120))
    header = Block(BlockKind.SHEET_HEADER, notes, sheet_name="S", columns=["A"], row_count=1, row_number=3)
    row = Block(BlockKind.SHEET_ROW, "Row 4: A = 1", sheet_name="S", row_number=4)
    chunks = Chunker(CONFIG).chunk([header, row], "T")
    joined = " ".join(c.text for c in chunks[1:])
    assert all(f"Note {n} explains" in joined for n in range(120))
    assert all(c.token_count <= CONFIG.max_tokens for c in chunks)
