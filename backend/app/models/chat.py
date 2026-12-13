from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str]
    scope_json: Mapped[str | None]
    created_at: Mapped[str]
    updated_at: Mapped[str]


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str]
    content: Mapped[str] = mapped_column(default="")
    status: Mapped[str]
    standalone_question: Mapped[str | None]
    abstain_reason: Mapped[str | None]
    model_name: Mapped[str | None]
    prompt_version: Mapped[str | None]
    retrieval_config_json: Mapped[str | None]
    context_document_ids: Mapped[str | None]  # JSON list: documents behind the answer and its history
    grounding_score: Mapped[float | None]
    sentence_count: Mapped[int | None]
    uncited_sentence_count: Mapped[int | None]
    weak_support_count: Mapped[int | None]
    retrieval_ms: Mapped[int | None]
    first_token_ms: Mapped[int | None]
    total_ms: Mapped[int | None]
    error_code: Mapped[str | None]
    created_at: Mapped[str]


class MessageCitation(Base):
    __tablename__ = "message_citations"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"))
    marker: Mapped[int]
    chunk_id: Mapped[int | None] = mapped_column(ForeignKey("chunks.id", ondelete="SET NULL"))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    document_title: Mapped[str]
    location_label: Mapped[str]
    snippet: Mapped[str]
    support_score: Mapped[float | None]


class RetrievalResult(Base):
    __tablename__ = "retrieval_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"))
    chunk_id: Mapped[int | None] = mapped_column(ForeignKey("chunks.id", ondelete="SET NULL"))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    vector_rank: Mapped[int | None]
    vector_distance: Mapped[float | None]
    keyword_rank: Mapped[int | None]
    bm25_score: Mapped[float | None]
    rrf_score: Mapped[float | None]
    rerank_score: Mapped[float | None]
    final_rank: Mapped[int | None]
    used_in_context: Mapped[bool] = mapped_column(default=False)
    source_number: Mapped[int | None]


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    rating: Mapped[int]
    comment: Mapped[str | None]
    created_at: Mapped[str]
