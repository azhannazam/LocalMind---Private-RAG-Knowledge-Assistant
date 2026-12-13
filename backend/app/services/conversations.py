"""Conversations and stored answers. Everything here is private to its owner (BR-6)."""

import json
from collections import defaultdict
from collections.abc import Collection
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.access import control as access
from app.db import Database
from app.errors import AppError, not_found
from app.ingestion.locations import location_label
from app.models import Chunk, Conversation, Document, Feedback, Message, MessageCitation, RetrievalResult
from app.schemas.chat import (
    CitationOut,
    ConversationDetail,
    ConversationOut,
    FeedbackOut,
    GroundingOut,
    MessageOut,
    RetrievalOut,
    RetrievedChunk,
    ScopeDocument,
    ScopeOut,
)
from app.schemas.common import Page, Paging
from app.services.users import CurrentUser
from app.timeutil import utcnow_iso


def own_conversation(session: Session, user_id: int, conversation_id: int) -> Conversation:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        raise not_found()
    return conversation


def own_answer(session: Session, user_id: int, message_id: int) -> Message:
    message = session.get(Message, message_id)
    if message is None or message.role != "assistant":
        raise not_found()
    own_conversation(session, user_id, message.conversation_id)
    return message


def citations_of(
    session: Session, user_id: int, message_ids: Collection[int]
) -> dict[int, list[CitationOut]]:
    """Availability is decided now, not when the answer was written (FR-AC-5)."""
    rows = session.scalars(
        select(MessageCitation)
        .where(MessageCitation.message_id.in_(message_ids))
        .order_by(MessageCitation.message_id, MessageCitation.marker)
    ).all()
    visible = access.visible_document_ids(session, user_id, {r.document_id for r in rows if r.document_id})
    result: dict[int, list[CitationOut]] = defaultdict(list)
    for row in rows:
        available = row.document_id in visible
        result[row.message_id].append(
            CitationOut(
                marker=row.marker,
                available=available,
                document_title=row.document_title,
                document_id=row.document_id if available else None,
                chunk_id=row.chunk_id if available else None,
                location_label=row.location_label if available else None,
                snippet=row.snippet if available else None,
                support_score=row.support_score,
            )
        )
    return result


class ConversationService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_own(self, user: CurrentUser, paging: Paging) -> Page[ConversationOut]:
        condition = Conversation.user_id == user.id
        with self.db.read() as session:
            total = session.scalar(select(func.count(Conversation.id)).where(condition)) or 0
            rows = session.scalars(
                select(Conversation)
                .where(condition)
                .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
                .offset(paging.offset)
                .limit(paging.page_size)
            )
            items = [_summary(row) for row in rows]
        return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)

    def create(self, user: CurrentUser, document_ids: list[int] | None) -> ConversationDetail:
        now = utcnow_iso()
        with self.db.write() as session:
            conversation = Conversation(
                user_id=user.id,
                title="New conversation",
                scope_json=_scope_json(document_ids),
                created_at=now,
                updated_at=now,
            )
            session.add(conversation)
            session.flush()
            return self._detail(session, user, conversation)

    def get(self, user: CurrentUser, conversation_id: int) -> ConversationDetail:
        with self.db.read() as session:
            return self._detail(session, user, own_conversation(session, user.id, conversation_id))

    def update(self, user: CurrentUser, conversation_id: int, changes: dict[str, Any]) -> ConversationDetail:
        """`changes` may hold `title` and `document_ids` (None searches every readable document)."""
        with self.db.write() as session:
            conversation = own_conversation(session, user.id, conversation_id)
            if changes.get("title"):
                conversation.title = changes["title"]
            if "document_ids" in changes:
                conversation.scope_json = _scope_json(changes["document_ids"])
            return self._detail(session, user, conversation)

    def delete(self, user: CurrentUser, conversation_id: int) -> None:
        with self.db.write() as session:
            session.delete(own_conversation(session, user.id, conversation_id))

    def retrieval(self, user: CurrentUser, message_id: int) -> RetrievalOut:
        with self.db.read() as session:
            message = own_answer(session, user.id, message_id)
            rows = session.execute(
                select(RetrievalResult, Chunk, Document.title)
                .outerjoin(Chunk, Chunk.id == RetrievalResult.chunk_id)
                .outerjoin(Document, Document.id == RetrievalResult.document_id)
                .where(RetrievalResult.message_id == message_id)
                .order_by(RetrievalResult.final_rank)
            ).all()
            visible = access.visible_document_ids(
                session, user.id, {row.document_id for row, _, _ in rows if row.document_id}
            )
        return RetrievalOut(
            standalone_question=message.standalone_question,
            retrieval_ms=message.retrieval_ms,
            model_name=message.model_name,
            prompt_version=message.prompt_version,
            config=json.loads(message.retrieval_config_json or "{}"),
            results=[
                _retrieved(row, chunk, title, row.document_id in visible and chunk is not None)
                for row, chunk, title in rows
            ],
        )

    def set_feedback(
        self, user: CurrentUser, message_id: int, rating: int | None, comment: str | None
    ) -> FeedbackOut | None:
        with self.db.write() as session:
            message = own_answer(session, user.id, message_id)
            if message.status not in ("COMPLETE", "ABSTAINED"):
                raise AppError(400, "VALIDATION_ERROR", "Only finished answers can be rated.")
            existing = session.scalar(
                select(Feedback).where(Feedback.message_id == message_id, Feedback.user_id == user.id)
            )
            if existing is not None:
                session.delete(existing)
                session.flush()
            if rating is None:
                return None
            session.add(
                Feedback(
                    message_id=message_id,
                    user_id=user.id,
                    rating=rating,
                    comment=comment or None,
                    created_at=utcnow_iso(),
                )
            )
        return FeedbackOut(rating=rating, comment=comment or None)

    def _detail(self, session: Session, user: CurrentUser, conversation: Conversation) -> ConversationDetail:
        messages = session.scalars(
            select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
        ).all()
        ids = [message.id for message in messages]
        citations = citations_of(session, user.id, ids)
        feedback = {
            row.message_id: FeedbackOut(rating=row.rating, comment=row.comment)
            for row in session.scalars(
                select(Feedback).where(Feedback.message_id.in_(ids), Feedback.user_id == user.id)
            )
        }
        return ConversationDetail(
            **_summary(conversation).model_dump(),
            scope=_scope_out(session, user.id, conversation.scope_json),
            messages=[message_out(m, citations.get(m.id, []), feedback.get(m.id)) for m in messages],
        )


def message_out(
    message: Message, citations: list[CitationOut], feedback: FeedbackOut | None = None
) -> MessageOut:
    grounding = None
    if message.grounding_score is not None:
        grounding = GroundingOut(
            score=message.grounding_score,
            sentences=message.sentence_count or 0,
            uncited=message.uncited_sentence_count or 0,
            weak=message.weak_support_count or 0,
        )
    return MessageOut(
        id=message.id,
        role=message.role,
        content=message.content,
        status=message.status,
        abstain_reason=message.abstain_reason,
        error_code=message.error_code,
        standalone_question=message.standalone_question,
        model_name=message.model_name,
        citations=citations,
        grounding=grounding,
        timings={
            "retrieval_ms": message.retrieval_ms,
            "first_token_ms": message.first_token_ms,
            "total_ms": message.total_ms,
        }
        if message.role == "assistant"
        else None,
        feedback=feedback,
        created_at=message.created_at,
    )


def scope_ids(conversation: Conversation) -> list[int] | None:
    if conversation.scope_json is None:
        return None
    ids: list[int] = json.loads(conversation.scope_json)["document_ids"]
    return ids


def _scope_json(document_ids: list[int] | None) -> str | None:
    return None if document_ids is None else json.dumps({"document_ids": sorted(set(document_ids))})


def _scope_out(session: Session, user_id: int, scope_json: str | None) -> ScopeOut | None:
    if scope_json is None:
        return None
    ids: list[int] = json.loads(scope_json)["document_ids"]
    visible = access.visible_document_ids(session, user_id, set(ids))
    rows = session.execute(
        select(Document.id, Document.title).where(Document.id.in_(visible)).order_by(Document.title)
    )
    return ScopeOut(document_ids=ids, documents=[ScopeDocument(id=r.id, title=r.title) for r in rows])


def _summary(row: Conversation) -> ConversationOut:
    return ConversationOut(id=row.id, title=row.title, created_at=row.created_at, updated_at=row.updated_at)


def _retrieved(
    row: RetrievalResult, chunk: Chunk | None, title: str | None, available: bool
) -> RetrievedChunk:
    return RetrievedChunk(
        final_rank=row.final_rank,
        available=available,
        used_in_context=row.used_in_context,
        source_number=row.source_number,
        chunk_id=row.chunk_id if available else None,
        document_id=row.document_id if available else None,
        document_title=title if available else None,
        location_label=location_label(chunk) if available and chunk else None,
        vector_rank=row.vector_rank,
        vector_similarity=None if row.vector_distance is None else round(1 - row.vector_distance, 4),
        keyword_rank=row.keyword_rank,
        rrf_score=row.rrf_score,
        rerank_score=row.rerank_score,
    )
