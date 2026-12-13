"""Data passed between the retrieval, generation and grounding steps."""

from dataclasses import dataclass, field


@dataclass(slots=True)
class Candidate:
    """A retrieved chunk with its scores. Only ever built for documents the user may read."""

    chunk_id: int
    document_id: int
    document_title: str
    file_type: str
    chunk_index: int
    content_type: str
    text: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section_path: str | None
    sheet_name: str | None
    row_start: int | None
    row_end: int | None
    location_label: str
    vector_rank: int | None = None
    vector_distance: float | None = None
    keyword_rank: int | None = None
    bm25_score: float | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    source_number: int | None = None  # set when the chunk is placed in the prompt


@dataclass(frozen=True, slots=True)
class Member:
    """One chunk inside a merged source."""

    chunk_id: int
    body: str


@dataclass(frozen=True, slots=True)
class Source:
    """One numbered entry of the prompt: a chunk, or several consecutive ones merged."""

    number: int
    chunk_id: int  # the best-ranked member
    document_id: int
    document_title: str
    location_label: str
    content_type: str
    text: str
    members: tuple[Member, ...] = ()  # in document order

    @property
    def body(self) -> str:
        """The text without the context line added for embedding."""
        return self.text.split("\n", 1)[-1]

    @property
    def snippet(self) -> str:
        best = next((m.body for m in self.members if m.chunk_id == self.chunk_id), self.body)
        return shorten(best, 300)


@dataclass(slots=True)
class Retrieval:
    candidates: list[Candidate] = field(default_factory=list)  # ranked, best first
    sources: list[Source] = field(default_factory=list)
    reason: str | None = None  # why there is no context: NO_DOCUMENTS or NO_RELEVANT_CONTEXT


@dataclass(frozen=True, slots=True)
class Turn:
    question: str
    answer: str


def shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + " …"
