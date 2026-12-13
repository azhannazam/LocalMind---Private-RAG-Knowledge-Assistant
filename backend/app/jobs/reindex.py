"""Embeds stored passages again, for one document or for the whole index (TSD 9.9)."""

import asyncio
from collections.abc import Callable
from typing import Any

from sqlalchemy import select, update

from app.clients.ollama import ModelNotFound, OllamaUnavailable, embedder_error
from app.db import Database
from app.embedding.active import ActiveEmbedder
from app.embedding.base import Embedder
from app.index.chroma_store import VectorStore
from app.ingestion.chunker import CHUNKING_VERSION
from app.jobs.activity import ChatActivity
from app.jobs.worker import RetryableJobError
from app.models import Chunk, Document, Job
from app.services.settings import SettingsService

EMBED_BATCH = 32


class _Reembedder:
    def __init__(self, db: Database, store: VectorStore, embedder: Embedder, activity: ChatActivity) -> None:
        self.db = db
        self.store = store
        self.embedder = embedder
        self.activity = activity

    async def embed(self, document_id: int, embedder: Embedder, store: VectorStore) -> None:
        """Replaces the document's vectors in `store`, reading the text from SQLite."""
        with self.db.read() as session:
            found = session.execute(
                select(Chunk.vector_id, Chunk.id, Chunk.content_type, Chunk.text)
                .where(Chunk.document_id == document_id)
                .order_by(Chunk.chunk_index)
            ).all()
        vectors: list[list[float]] = []
        for start in range(0, len(found), EMBED_BATCH):
            await self.activity.wait_until_idle()
            batch = [row.text for row in found[start : start + EMBED_BATCH]]
            try:
                vectors += await embedder.embed_documents(batch)
            except (OllamaUnavailable, ModelNotFound) as exc:
                error = embedder_error(exc)
                raise RetryableJobError(error.code, error.message) from exc
        rows = [(row.vector_id, row.id, row.content_type) for row in found]
        await asyncio.to_thread(store.delete_document, document_id)
        await asyncio.to_thread(store.upsert, document_id, rows, vectors)

    def ready_ids(self) -> list[int]:
        with self.db.read() as session:
            return list(session.scalars(select(Document.id).where(Document.status == "READY")))

    def mark(self, document_ids: list[int], model: str) -> None:
        """Records which model the vectors come from (BR-5)."""
        with self.db.write() as session:
            for document_id in document_ids:
                chunks = update(Chunk).where(Chunk.document_id == document_id)
                session.execute(chunks.values(embedding_model=model))
                document = update(Document).where(Document.id == document_id, Document.status == "READY")
                session.execute(document.values(embedding_model=model))

    def on_retry(self, payload: dict[str, Any], code: str, message: str) -> None:
        """Shown by the index status."""

    def on_failed(self, payload: dict[str, Any], code: str, message: str) -> None:
        """Shown by the index status. The index that was in use before still is."""


class ReindexDocumentHandler(_Reembedder):
    """Repairs a document whose vectors are missing."""

    async def run(self, job_id: int, payload: dict[str, Any]) -> None:
        document_id = int(payload["document_id"])
        with self.db.read() as session:
            document = session.get(Document, document_id)
        if document is None or document.status != "READY":
            return  # an ingestion or deletion job takes care of it
        await self.embed(document_id, self.embedder, self.store)
        self.mark([document_id], self.embedder.model_name)


class ReindexAllHandler(_Reembedder):
    """Rebuilds the index with the configured model. Search keeps using the old one until the new one
    is complete, so an unreachable model or a crash half-way costs nothing."""

    def __init__(
        self,
        db: Database,
        store: VectorStore,
        embedder: ActiveEmbedder,
        activity: ChatActivity,
        runtime: SettingsService,
        build_embedder: Callable[[str], Embedder],
    ) -> None:
        super().__init__(db, store, embedder, activity)
        self.active = embedder
        self.runtime = runtime
        self.build_embedder = build_embedder

    async def run(self, job_id: int, payload: dict[str, Any]) -> None:
        model = self.runtime.get().embedding_model
        changed = model != self.active.model_name
        embedder = self.build_embedder(model) if changed else self.active.current
        try:
            dimension = await embedder.probe()
        except (OllamaUnavailable, ModelNotFound) as exc:
            error = embedder_error(exc)
            raise RetryableJobError(error.code, error.message) from exc
        target = self.store
        if changed:
            target = await asyncio.to_thread(self.store.beside, model, CHUNKING_VERSION)
        elif self.store.dimension() not in (None, dimension):
            await asyncio.to_thread(self.store.clear)  # unusable already: search is paused (E9)

        document_ids = self.ready_ids()
        for done, document_id in enumerate(document_ids):
            self._progress(job_id, done / len(document_ids))
            await self.embed(document_id, embedder, target)
        self.mark(document_ids, model)  # from here on, a restart opens the new collection
        if changed:
            self.store.switch_to(target)
            self.active.current = embedder
        await asyncio.to_thread(self.store.drop_other_collections)

    def _progress(self, job_id: int, share: float) -> None:
        with self.db.write() as session:
            session.execute(update(Job).where(Job.id == job_id).values(progress=share))
