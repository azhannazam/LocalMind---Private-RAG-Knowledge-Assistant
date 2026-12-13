"""Runs one answer: stores the messages, drives the pipeline and streams its events (TSD 9.6, 10.3).

The generation is its own task. The HTTP stream only reads its queue, so a slow or vanished client
cannot leave an answer half-stored: the task always ends in exactly one final state.
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass, field
from functools import partial
from itertools import pairwise
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, aliased

from app.access import control as access
from app.clients.ollama import ModelNotFound, OllamaUnavailable, embedder_error, llm_error
from app.db import Database
from app.errors import AppError, error_body
from app.jobs.activity import ChatActivity
from app.models import Chunk, Conversation, Message, MessageCitation, RetrievalResult
from app.rag.citations import remove_invalid_markers
from app.rag.pipeline import Finished, RagPipeline, Retrieved, Token, Verifying
from app.rag.types import Retrieval, Turn, shorten
from app.services import audit
from app.services.conversations import citations_of, message_out, own_answer, own_conversation, scope_ids
from app.services.settings import RuntimeConfig, SettingsService
from app.services.users import CurrentUser
from app.sse import PING, sse
from app.timeutil import utcnow_iso

log = logging.getLogger(__name__)

PING_SECONDS = 10
SESSION_CHECK_SECONDS = 2
STORE_ATTEMPTS = 3  # each waits for the database lock first
RETRY_SECONDS = 5
LOGGED_SETTINGS = {
    "retrieval_vector_k", "retrieval_keyword_k", "rrf_k", "rerank_enabled", "context_top_k",
    "context_token_budget", "min_vector_similarity", "history_turns", "support_threshold",
}  # fmt: skip


@dataclass(slots=True)
class _Generation:
    user: CurrentUser
    conversation_id: int
    message_id: int
    question_id: int
    question: str
    config: RuntimeConfig
    scope: list[int] | None
    is_signed_in: Callable[[], bool] | None = None
    replaces: int | None = None  # the answer that stays until this one is complete
    inherited: set[int] = field(default_factory=set)  # documents behind the history in the prompt
    outcome: dict[str, Any] | None = None  # how it ended, when that was not a finished answer
    queue: "asyncio.Queue[str | None]" = field(default_factory=asyncio.Queue)
    task: "asyncio.Task[None] | None" = None
    text: str = ""
    retrieved: bool = False
    stored: bool = False

    def send(self, event: str, data: dict[str, Any]) -> None:
        self.queue.put_nowait(sse(event, data))


class ChatService:
    def __init__(
        self,
        db: Database,
        runtime: SettingsService,
        pipeline: RagPipeline,
        slots: asyncio.Semaphore,
        activity: ChatActivity,
    ) -> None:
        self.db = db
        self.runtime = runtime
        self.pipeline = pipeline
        self.slots = slots
        self.activity = activity
        self._active: dict[int, _Generation] = {}  # by user: one answer at a time each
        self._retries: set[asyncio.Task[None]] = set()

    # --- requests -------------------------------------------------------------------------

    def ask(
        self,
        user: CurrentUser,
        conversation_id: int,
        question: str,
        is_signed_in: Callable[[], bool] | None = None,
    ) -> AsyncIterator[str]:
        if not question:
            raise AppError(400, "EMPTY_QUESTION", "Enter a question.")
        self._require_free(user)
        config = self.runtime.get()
        now = utcnow_iso()
        with self.db.write() as session:
            conversation = own_conversation(session, user.id, conversation_id)
            first = session.scalar(
                select(Message.id).where(Message.conversation_id == conversation_id).limit(1)
            )
            if first is None and conversation.title == "New conversation":
                conversation.title = shorten(question, 60)
            asked = Message(
                conversation_id=conversation_id,
                role="user",
                content=question,
                status="COMPLETE",
                created_at=now,
            )
            session.add(asked)
            session.flush()
            generation = self._prepare(session, user, conversation, asked, config, is_signed_in)
            created = {"user_message_id": asked.id, "assistant_message_id": generation.message_id}
        return self._start(generation, created)

    def regenerate(
        self, user: CurrentUser, message_id: int, is_signed_in: Callable[[], bool] | None = None
    ) -> AsyncIterator[str]:
        """Replace the latest answer by a new one. The old one is removed only when that succeeded."""
        self._require_free(user)
        config = self.runtime.get()
        with self.db.write() as session:
            old = own_answer(session, user.id, message_id)
            conversation = own_conversation(session, user.id, old.conversation_id)
            messages = session.scalars(
                select(Message).where(Message.conversation_id == conversation.id).order_by(Message.id)
            ).all()
            if messages[-1].id != old.id or len(messages) < 2 or messages[-2].role != "user":
                raise AppError(400, "VALIDATION_ERROR", "Only the latest answer can be regenerated.")
            asked = messages[-2]
            generation = self._prepare(session, user, conversation, asked, config, is_signed_in)
            generation.replaces = old.id
            created = {"user_message_id": asked.id, "assistant_message_id": generation.message_id}
        return self._start(generation, created)

    def cancel(self, user: CurrentUser, message_id: int) -> str:
        """Stop a running answer. Harmless when it has already finished."""
        generation = self._active.get(user.id)
        if generation and generation.message_id == message_id and generation.task:
            generation.task.cancel()
            return "CANCELLED"
        with self.db.read() as session:
            return own_answer(session, user.id, message_id).status

    def cancel_conversation(self, user: CurrentUser, conversation_id: int) -> None:
        generation = self._active.get(user.id)
        if generation and generation.conversation_id == conversation_id and generation.task:
            generation.task.cancel()

    # --- lifecycle ------------------------------------------------------------------------

    def recover(self) -> None:
        """Answers still STREAMING belong to a process that died."""
        earlier = aliased(Message)
        previous_role = (
            select(earlier.role)
            .where(earlier.conversation_id == Message.conversation_id, earlier.id < Message.id)
            .order_by(earlier.id.desc())
            .limit(1)
            .correlate(Message)
            .scalar_subquery()
        )
        with self.db.write() as session:
            # A second answer to one question was going to replace the first, which is still there.
            unfinished = select(Message.id).where(Message.status == "STREAMING", previous_role == "assistant")
            ids = session.scalars(unfinished).all()
            session.execute(delete(Message).where(Message.id.in_(ids)))
            session.execute(
                update(Message)
                .where(Message.status == "STREAMING")
                .values(status="FAILED", error_code="INTERRUPTED")
            )

    async def stop(self) -> None:
        tasks = [*(g.task for g in self._active.values() if g.task), *self._retries]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # --- preparation ----------------------------------------------------------------------

    def _require_free(self, user: CurrentUser) -> None:
        if user.id in self._active:
            raise AppError(
                409, "GENERATION_IN_PROGRESS", "Wait for the current answer to finish, or stop it first."
            )

    def _prepare(
        self,
        session: Session,
        user: CurrentUser,
        conversation: Conversation,
        asked: Message,
        config: RuntimeConfig,
        is_signed_in: Callable[[], bool] | None,
    ) -> _Generation:
        conversation.updated_at = utcnow_iso()
        message = Message(
            conversation_id=conversation.id,
            role="assistant",
            status="STREAMING",
            model_name=config.llm_model,
            prompt_version=config.answer_prompt,
            retrieval_config_json=config.model_dump_json(include=LOGGED_SETTINGS),
            created_at=utcnow_iso(),
        )
        session.add(message)
        session.flush()
        audit.record(session, "QUERY_ASKED", "conversation", conversation.id, actor_id=user.id)
        return _Generation(
            user,
            conversation.id,
            message.id,
            asked.id,
            asked.content,
            config,
            scope_ids(conversation),
            is_signed_in,
        )

    def _history(self, generation: _Generation) -> list[Turn]:
        """The last turns before this question, read when the answer starts, not when it was requested.

        An answer is left out when the user can no longer read every document behind it, including
        those that reached it through earlier answers. So revoked content cannot return to the model
        through the conversation."""
        with self.db.read() as session:
            latest = session.scalars(
                select(Message)
                .where(
                    Message.conversation_id == generation.conversation_id, Message.id < generation.question_id
                )
                .order_by(Message.id.desc())
                .limit(generation.config.history_turns * 2)
            ).all()
            messages = list(reversed(latest))
            behind = _documents_behind(session, messages)
            wanted = {i for ids in behind.values() for i in ids if i is not None}
            visible = access.visible_document_ids(session, generation.user.id, wanted)
            generation.inherited = set()
            turns = []
            for asked, answer in pairwise(messages):
                if asked.role != "user" or answer.role != "assistant":
                    continue
                documents = behind.get(answer.id)
                if documents is not None and documents <= visible:
                    generation.inherited |= visible & documents
                    turns.append(Turn(asked.content, answer.content))
                else:
                    turns.append(Turn(asked.content, "(no answer available)"))
        return turns

    # --- generation -----------------------------------------------------------------------

    def _start(self, generation: _Generation, created: dict[str, Any]) -> AsyncIterator[str]:
        self._active[generation.user.id] = generation
        generation.send("message.created", created)
        generation.task = asyncio.create_task(self._run(generation))
        generation.task.add_done_callback(lambda _: self._close(generation))
        return self._stream(generation)

    async def _stream(self, generation: _Generation) -> AsyncIterator[str]:
        checked = time.monotonic()
        try:
            while True:
                if generation.is_signed_in and time.monotonic() - checked > SESSION_CHECK_SECONDS:
                    checked = time.monotonic()
                    if not await asyncio.to_thread(generation.is_signed_in):
                        return  # signed out or deactivated meanwhile: the answer ends with the session
                try:
                    event = await asyncio.wait_for(generation.queue.get(), PING_SECONDS)
                except TimeoutError:
                    yield PING  # keeps proxies from closing a connection that waits for a slow CPU
                    continue
                if event is None:
                    return
                yield event
        finally:
            if generation.task:
                generation.task.cancel()  # the client left; no effect when already finished

    def _close(self, generation: _Generation) -> None:
        """Runs after every outcome, including cancellation before the task's first step."""
        try:
            if not generation.stored and generation.outcome is None:
                self._finish_cancelled(generation)
            if not generation.stored:
                retry = asyncio.get_running_loop().create_task(self._store_later(generation))
                self._retries.add(retry)
                retry.add_done_callback(self._retries.discard)
        finally:
            self._active.pop(generation.user.id, None)
            generation.queue.put_nowait(None)

    async def _store_later(self, generation: _Generation) -> None:
        """The database was locked for long. No answer may stay STREAMING (TSD 10.3)."""
        while not generation.stored:
            await asyncio.sleep(RETRY_SECONDS)
            self._store_outcome(generation)

    async def _run(self, generation: _Generation) -> None:
        try:
            if self.slots.locked():
                generation.send("queued", {"assistant_message_id": generation.message_id})
            async with self.slots:
                with self.activity.answering():
                    await self._consume(generation)
        except asyncio.CancelledError:
            self._finish_cancelled(generation)
        except (OllamaUnavailable, ModelNotFound) as exc:
            # Before the sources are known, the only model that can fail is the embedding model.
            self._finish_failed(generation, llm_error(exc) if generation.retrieved else embedder_error(exc))
        except AppError as exc:
            self._finish_failed(generation, exc)
        except Exception:
            log.exception("answer failed", extra={"message_id": generation.message_id})
            self._finish_failed(
                generation, AppError(500, "INTERNAL_ERROR", "Something went wrong while answering.")
            )

    async def _consume(self, generation: _Generation) -> None:
        events = self.pipeline.run(
            generation.user.id,
            generation.question,
            generation.config,
            history=self._history(generation),
            scope=generation.scope,
            reread=partial(self._history, generation),
        )
        async with aclosing(events) as stream:
            async for event in stream:
                match event:
                    case Retrieved():
                        generation.retrieved = True
                        self._store_retrieval(generation, event)
                        generation.send("retrieval.completed", _sources_event(event))
                    case Token():
                        generation.text += event.text
                        generation.send("token", {"text": event.text})
                    case Verifying():
                        generation.send("verifying", {})
                    case Finished():
                        await self._store(partial(self._finish, generation, event))

    # --- storage (short synchronous writes, so a cancellation cannot interrupt them) -----------

    async def _store(self, write: Callable[[], None]) -> None:
        """Another writer may hold the lock for longer than SQLite waits; a finished answer is worth more."""
        for attempt in range(1, STORE_ATTEMPTS + 1):
            try:
                return write()
            except OperationalError:
                if attempt == STORE_ATTEMPTS:
                    raise
                await asyncio.sleep(1)

    def _store_retrieval(self, generation: _Generation, event: Retrieved) -> None:
        with self.db.write() as session:
            message = session.get(Message, generation.message_id)
            if message is None:  # the conversation was deleted meanwhile
                return
            message.standalone_question = event.question
            message.retrieval_ms = event.retrieval_ms
            used = {source.document_id for source in event.retrieval.sources}
            message.context_document_ids = json.dumps(sorted(used | generation.inherited))
            self._log_candidates(session, generation.message_id, event.retrieval)

    def _log_candidates(self, session: Session, message_id: int, retrieval: Retrieval) -> None:
        ids = {c.chunk_id for c in retrieval.candidates}
        existing = set(session.scalars(select(Chunk.id).where(Chunk.id.in_(ids))))
        for rank, c in enumerate(retrieval.candidates, start=1):
            if c.chunk_id not in existing:
                continue
            session.add(
                RetrievalResult(
                    message_id=message_id,
                    chunk_id=c.chunk_id,
                    document_id=c.document_id,
                    vector_rank=c.vector_rank,
                    vector_distance=c.vector_distance,
                    keyword_rank=c.keyword_rank,
                    bm25_score=c.bm25_score,
                    rrf_score=c.rrf_score,
                    rerank_score=c.rerank_score,
                    final_rank=rank,
                    used_in_context=c.source_number is not None,
                    source_number=c.source_number,
                )
            )

    def _finish(self, generation: _Generation, event: Finished) -> None:
        answer, grounding = event.answer, event.answer.grounding
        values: dict[str, Any] = {
            "status": event.status,
            "content": answer.content,
            "abstain_reason": event.abstain_reason,
            "first_token_ms": event.timings.get("first_token_ms"),
            "total_ms": event.timings["total_ms"],
        }
        if grounding:
            values |= {
                "grounding_score": grounding.score,
                "sentence_count": grounding.sentences,
                "uncited_sentence_count": grounding.uncited,
                "weak_support_count": grounding.weak,
            }
        with self.db.write() as session:
            wanted = {c.source.document_id for c in answer.citations}
            # A document may have been deleted or unshared while the answer was written (E19).
            visible = access.visible_document_ids(session, generation.user.id, wanted)
            chunks = {c.chunk_id for c in answer.citations}
            existing = set(session.scalars(select(Chunk.id).where(Chunk.id.in_(chunks))))
            stored = self._update(session, generation, values)
            for c in answer.citations if stored else ():
                source, available = c.source, c.source.document_id in visible
                session.add(
                    MessageCitation(
                        message_id=generation.message_id,
                        marker=c.marker,
                        chunk_id=c.chunk_id if available and c.chunk_id in existing else None,
                        document_id=source.document_id if available else None,
                        document_title=source.document_title,
                        location_label=source.location_label if available else "",
                        snippet=c.snippet if available else "",
                        support_score=c.support_score,
                    )
                )
            if stored and generation.replaces:
                session.execute(delete(Message).where(Message.id == generation.replaces))
        generation.stored = True
        self._announce(generation, generation.message_id)

    def _finish_cancelled(self, generation: _Generation) -> None:
        if generation.stored:
            return
        # Partial text is kept; markers in it were never checked, so they are dropped (BR-3).
        text = remove_invalid_markers(generation.text, set()).strip()
        generation.outcome = {"status": "CANCELLED", "content": text}
        if self._store_outcome(generation):
            self._announce(generation, generation.replaces or generation.message_id)
        else:
            busy = AppError(503, "DATABASE_BUSY", "The database is busy. Reload the page in a moment.")
            self._send_error(generation, busy)

    def _finish_failed(self, generation: _Generation, error: AppError) -> None:
        generation.outcome = {"status": "FAILED", "error_code": error.code}
        self._store_outcome(generation)
        self._send_error(generation, error)

    def _send_error(self, generation: _Generation, error: AppError) -> None:
        body = error_body(error.code, error.message)
        message_id = generation.replaces or generation.message_id
        generation.send("error", {"assistant_message_id": message_id, **body})

    def _store_outcome(self, generation: _Generation) -> bool:
        try:
            with self.db.write() as session:
                if generation.replaces:  # the previous answer is better than none
                    session.execute(delete(Message).where(Message.id == generation.message_id))
                else:
                    self._update(session, generation, generation.outcome or {})
        except OperationalError:
            log.warning("answer state not stored yet", extra={"message_id": generation.message_id})
            return False
        generation.stored = True
        return True

    def _update(self, session: Session, generation: _Generation, values: dict[str, Any]) -> bool:
        session.execute(delete(MessageCitation).where(MessageCitation.message_id == generation.message_id))
        result = session.execute(update(Message).where(Message.id == generation.message_id).values(**values))
        return bool(result.rowcount)  # type: ignore[attr-defined]

    def _announce(self, generation: _Generation, message_id: int) -> None:
        """Send the stored state, read back through the same access checks as any later request."""
        with self.db.read() as session:
            message = session.get(Message, message_id)
            if message is None:
                return
            citations = citations_of(session, generation.user.id, [message.id]).get(message.id, [])
            data = message_out(message, citations).model_dump(exclude={"id", "role", "feedback"})
        generation.send("message.completed", {"assistant_message_id": message_id, **data})


def _documents_behind(session: Session, messages: list[Message]) -> dict[int, set[int | None]]:
    """For each finished answer, the documents it was built from; None stands for a deleted or
    unknown one: before migration 0004, what an answer took from earlier answers was not recorded."""
    behind: dict[int, set[int | None]] = {
        m.id: set(json.loads(m.context_document_ids or "[]"))
        for m in messages
        if m.role == "assistant" and m.status == "COMPLETE"
    }
    rows = session.execute(
        select(RetrievalResult.message_id, RetrievalResult.document_id).where(
            RetrievalResult.message_id.in_(behind), RetrievalResult.used_in_context.is_(True)
        )
    )
    for row in rows:
        behind[row.message_id].add(row.document_id)
    for m in messages:
        if m.id in behind and m.context_document_ids is None and _follows_an_answer(session, m):
            behind[m.id].add(None)
    return behind


def _follows_an_answer(session: Session, message: Message) -> bool:
    earlier = select(Message.id).where(
        Message.conversation_id == message.conversation_id,
        Message.role == "assistant",
        Message.id < message.id,
    )
    return session.scalar(earlier.limit(1)) is not None


def _sources_event(event: Retrieved) -> dict[str, Any]:
    return {
        "standalone_question": event.question,
        "sources": [
            {
                "n": source.number,
                "chunk_id": source.chunk_id,
                "document_id": source.document_id,
                "document_title": source.document_title,
                "location_label": source.location_label,
                "snippet": source.snippet,
            }
            for source in event.retrieval.sources
        ],
        "retrieval_ms": event.retrieval_ms,
    }
