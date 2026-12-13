from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field

from app.schemas.common import BodyId, Input, Title

MAX_QUESTION = 2000


def _clean(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    # A lone surrogate is valid JSON but not valid text; nothing can store or embed it.
    return value.replace("\x00", "").encode("utf-8", "ignore").decode().strip()


# Emptiness is checked by the service, which answers with the code EMPTY_QUESTION.
Question = Annotated[str, BeforeValidator(_clean), Field(max_length=MAX_QUESTION)]
DocumentIds = Annotated[list[BodyId], Field(min_length=1, max_length=500)]


class ScopeIn(Input):
    document_ids: DocumentIds


class ConversationCreate(Input):
    scope: ScopeIn | None = None


class ConversationPatch(Input):
    title: Title | None = None
    scope: ScopeIn | None = None


class QuestionIn(Input):
    content: Question


class FeedbackIn(Input):
    rating: Literal[-1, 1] | None
    comment: Annotated[str, BeforeValidator(_clean), Field(max_length=1000)] | None = None


class SearchIn(Input):
    query: Question
    top_k: int = Field(default=10, ge=1, le=50)
    document_ids: DocumentIds | None = None


class ScopeDocument(BaseModel):
    id: int
    title: str


class ScopeOut(BaseModel):
    document_ids: list[int]
    documents: list[ScopeDocument]  # only those the user can still read


class ConversationOut(BaseModel):
    id: int
    title: str
    created_at: str
    updated_at: str


class CitationOut(BaseModel):
    marker: int
    available: bool
    document_title: str
    document_id: int | None
    chunk_id: int | None
    location_label: str | None
    snippet: str | None
    support_score: float | None


class GroundingOut(BaseModel):
    score: float
    sentences: int
    uncited: int
    weak: int


class FeedbackOut(BaseModel):
    rating: int
    comment: str | None


class MessageOut(BaseModel):
    id: int
    role: str
    content: str
    status: str
    abstain_reason: str | None
    error_code: str | None
    standalone_question: str | None
    model_name: str | None
    citations: list[CitationOut]
    grounding: GroundingOut | None
    timings: dict[str, int | None] | None
    feedback: FeedbackOut | None
    created_at: str


class ConversationDetail(ConversationOut):
    scope: ScopeOut | None
    messages: list[MessageOut]


class SearchResult(BaseModel):
    chunk_id: int
    document_id: int
    document_title: str
    location_label: str
    text: str
    vector_rank: int | None
    keyword_rank: int | None
    rrf_score: float
    rerank_score: float | None


class SearchOut(BaseModel):
    results: list[SearchResult]


class RetrievedChunk(BaseModel):
    final_rank: int | None
    available: bool
    used_in_context: bool
    source_number: int | None
    chunk_id: int | None
    document_id: int | None
    document_title: str | None
    location_label: str | None
    vector_rank: int | None
    vector_similarity: float | None
    keyword_rank: int | None
    rrf_score: float | None
    rerank_score: float | None


class RetrievalOut(BaseModel):
    standalone_question: str | None
    retrieval_ms: int | None
    model_name: str | None
    prompt_version: str | None
    config: dict[str, Any]
    results: list[RetrievedChunk]
