"""The runtime hallucination guard: is each cited sentence supported? (TSD 9.7.3, 9.7.4)."""

import re
from decimal import Decimal

from app.embedding.base import Embedder
from app.rag.citations import GroundedAnswer, Grounding, without_markers
from app.rag.injection import WITHHELD
from app.rag.types import Member, Source, shorten
from app.textutil import split_sentences

MAX_WINDOWS = 60
SPREADSHEET_NOTICE = (
    "This answer quotes spreadsheet rows. LocalMind does not calculate totals; "
    "verify figures in the original file."
)

_AGGREGATION = re.compile(
    r"\b(?:totals?|sum|summed|average|avg|mean|median|how many|count|combined|altogether|overall|in all|add up|add together|add the \w+s)\b",
    re.I,
)


# --- numbers ---------------------------------------------------------------------------

# Thousands may be grouped by a comma, a dot, an apostrophe or a space: 5,000 5.000 5'000 5 000.
_GROUPED = r"[1-9]\d{0,2}(?P<mark>[,.'\u2019 \u00a0\u202f])\d{3}(?:(?P=mark)\d{3})*"
_NUMBER = re.compile(
    rf"(?P<time>\d{{1,2}}:\d{{2}})|(?P<whole>{_GROUPED})(?P<part>[.,]\d{{1,2}})?(?!\d)"
    r"|(?P<plain>\d+(?:\.\d+|,\d{1,2}(?!\d))?)"
)
_NUMBER_WORDS = {
    word: str(value)
    for value, word in enumerate(
        [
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
        start=2,
    )
} | {"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "ninety": "90", "hundred": "100"}


def numbers_in(text: str) -> set[str]:
    """Numbers, dates and amounts in one notation: `5,000.00` and `5000`, `five` and `5`."""
    found = set()
    for match in _NUMBER.finditer(text):
        if match["time"]:
            hours, minutes = match["time"].split(":")
            found.add(f"{int(hours)}:{minutes}")
            continue
        if match["whole"]:
            raw = re.sub(r"\D", "", match["whole"]) + (match["part"] or "").replace(",", ".")
        else:
            raw = match["plain"].replace(",", ".")
        found.add(format(Decimal(raw).normalize(), "f"))
    words = re.findall(r"[a-z]+", text.lower())
    return found | {_NUMBER_WORDS[word] for word in words if word in _NUMBER_WORDS}


# "on page 20", "§ 3.2": where something stands, not what it says.
_PLACE = re.compile(
    r"(?:\b(?:pages?|sections?|sheets?|rows?|paragraphs?|chapters?|pp?\.)|§)\s*"
    r"\d+(?:\.\d+)*(?:\s*(?:-|–|to|and)\s*\d+(?:\.\d+)*)?",
    re.I,
)


def source_numbers(source: Source) -> set[str]:
    """Numbers the document states. Its title, page and section numbers are not statements: "page 1"
    must not confirm "within 1 day" (TSD 9.7.3)."""
    # Row numbers and the row count are written by the parser, not by the author.
    body = re.sub(r"^(?:Row \d+:|Number of data rows: \d+)", "", source.body, flags=re.M)
    context = re.sub(r"\(rows? \d+(?:–\d+)?\)", "", source.text.split("\n", 1)[0])
    headings = context.split(" > ")[1:]
    plain = [re.sub(r"^\W*\d{1,3}(?:\.\d+)*\.?\s+", "", heading) for heading in headings]
    return numbers_in("\n".join([*plain, body]))


def claimed_numbers(sentence: str, sources: list[Source]) -> set[str]:
    """Numbers the sentence states, without those that only name one of its sources."""
    for source in sources:
        title = source.document_title
        words = "|".join(set(re.findall(r"[a-z]{4,}", title.lower())))
        if words:
            sentence = re.sub(rf"(?<!\w){re.escape(title)}(?!\w)", " ", sentence, flags=re.I)
            # "the 2026 handbook" or "handbook 2026" for "Employee Handbook 2026"
            for year in re.findall(r"\b(?:19|20)\d\d\b", title):
                named = rf"\b({words})\s+{year}\b|\b{year}\s+({words})\b"
                sentence = re.sub(named, " ", sentence, flags=re.I)
        for count in re.findall(r"^Number of data rows: (\d+)", source.body, flags=re.M):
            sentence = re.sub(rf"\b{count}\s+(?=(?:data )?(?:rows|entries|records)\b)", " ", sentence)
        rows = " ".join(re.findall(r"^Row (\d+):", source.body, flags=re.M))
        places = numbers_in(f"{source.location_label}\n{source.text.split(chr(10), 1)[0]}")
        places |= set(rows.split())
        for place in {m[0] for m in _PLACE.finditer(sentence)}:
            if numbers_in(place) <= places:
                sentence = sentence.replace(place, " ")
    return numbers_in(sentence)


def windows_of(source: Source) -> list[tuple[int, str]]:
    """Chunk IDs with pieces small enough to compare with one sentence: table lines, or pairs of sentences.

    A piece never spans two chunks, so the best one tells which chunk a citation has to open."""
    members = source.members or (Member(source.chunk_id, source.body),)
    limit = max(1, MAX_WINDOWS // len(members))
    return [(member.chunk_id, piece) for member in members for piece in _pieces(source, member, limit)]


def _pieces(source: Source, member: Member, limit: int) -> list[str]:
    if source.content_type != "TEXT":
        pieces = [line for line in member.body.split("\n") if line.strip() and line != WITHHELD]
    else:
        sentences = [s for s in split_sentences(member.body) if s != WITHHELD]
        pieces = [" ".join(sentences[i : i + 2]) for i in range(max(1, len(sentences) - 1))]
    step = max(1, -(-len(pieces) // limit))
    if step > 1:
        pieces = ["\n".join(pieces[i : i + step]) for i in range(0, len(pieces), step)]
    return [piece for piece in pieces if piece]


async def check_support(answer: GroundedAnswer, embedder: Embedder, threshold: float) -> None:
    """Score each cited sentence against its sources and summarise (TSD 9.7.3)."""
    cited = {c.marker: c for c in answer.citations}
    windows = {marker: windows_of(c.source) for marker, c in cited.items()}
    checked = [s for s in answer.statements if s.cited]
    plain = [without_markers(s.text) for s in checked]
    texts = [*plain, *(text for marker in cited for _, text in windows[marker])]
    vectors = await embedder.embed_documents(texts) if checked else []
    window_vectors: dict[int, list[list[float]]] = {}
    position = len(plain)
    for marker in cited:
        window_vectors[marker] = vectors[position : position + len(windows[marker])]
        position += len(windows[marker])

    best_for: dict[int, tuple[float, int, str]] = {}
    for statement, sentence, vector in zip(checked, plain, vectors, strict=False):
        wanted = claimed_numbers(sentence, [cited[marker].source for marker in statement.cited])
        known: set[str] = set()
        for marker in statement.cited:
            source = cited[marker].source
            own = source_numbers(source)
            known |= own
            similarity, chunk_id, window = max(
                (
                    (_dot(vector, other), chunk, text)
                    for other, (chunk, text) in zip(window_vectors[marker], windows[marker], strict=True)
                ),
                default=(0.0, source.chunk_id, source.snippet),
            )
            similarity = min(1.0, max(0.0, similarity))
            score = 0.7 * similarity + 0.3 * (1.0 if wanted <= own else 0.0)
            statement.support = max(statement.support or 0.0, score)
            if score > best_for.get(marker, (-1.0, 0, ""))[0]:
                best_for[marker] = (score, chunk_id, window)
        supported = statement.support is not None and statement.support >= threshold and wanted <= known
        statement.verdict = "SUPPORTED" if supported else "WEAK"
    for marker, (score, chunk_id, window) in best_for.items():
        cited[marker].support_score = round(score, 4)
        cited[marker].snippet = shorten(window, 400)
        cited[marker].chunk_id = chunk_id

    verdicts = [s.verdict for s in answer.statements]
    answer.grounding = Grounding(
        score=round(verdicts.count("SUPPORTED") / max(1, len(verdicts)), 4),
        sentences=len(verdicts),
        uncited=verdicts.count("UNCITED"),
        weak=verdicts.count("WEAK"),
    )


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def needs_spreadsheet_notice(question: str, sources: list[Source]) -> bool:
    """A question about totals answered from spreadsheet rows (TSD 9.7.4)."""
    return bool(_AGGREGATION.search(question)) and any(s.content_type == "SHEET_ROWS" for s in sources[:2])
