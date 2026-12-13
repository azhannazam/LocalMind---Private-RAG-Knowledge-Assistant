"""Compares SQLite (source of truth) with ChromaDB and repairs differences (TSD 9.9, E20)."""

import logging
from dataclasses import dataclass, field

from sqlalchemy import select

from app.db import Database
from app.index.chroma_store import VectorStore
from app.jobs.queue import active_document_ids, enqueue
from app.models import Chunk, Document
from app.timeutil import utcnow_iso

log = logging.getLogger(__name__)


@dataclass(slots=True)
class Comparison:
    chunks: int = 0
    vectors: int = 0
    orphans: dict[str, int] = field(default_factory=dict)  # vector ID → chunk ID that no longer exists
    missing: dict[int, int] = field(default_factory=dict)  # document ID → passages without a vector
    checked_at: str = ""

    @property
    def consistent(self) -> bool:
        return not self.orphans and not self.missing


class Reconciler:
    def __init__(self, db: Database, store: VectorStore) -> None:
        self.db = db
        self.store = store

    def compare(self, model: str) -> Comparison:
        """`model` is the active one: a passage embedded with another model counts as missing (BR-5).

        ChromaDB is read first. A document indexed in between then looks as if vectors were missing,
        which costs a needless re-embedding; the other order would take its new vectors for orphans."""
        stored = self.store.all_ids()
        with self.db.read() as session:
            rows = session.execute(
                select(
                    Chunk.vector_id, Chunk.id, Chunk.document_id, Chunk.embedding_model, Document.status
                ).join(Document, Document.id == Chunk.document_id)
            ).all()
        result = Comparison(chunks=len(rows), vectors=len(stored), checked_at=utcnow_iso())
        known = set()
        for vector_id, chunk_id, document_id, embedded_with, status in rows:
            if stored.get(vector_id) == chunk_id:
                known.add(vector_id)
            if status == "READY" and (stored.get(vector_id) != chunk_id or embedded_with != model):
                result.missing[document_id] = result.missing.get(document_id, 0) + 1
        result.orphans = {key: chunk_id for key, chunk_id in stored.items() if key not in known}
        return result

    def repair(self, model: str) -> Comparison:
        """Returns what was found. Missing vectors are added by the worker from the stored text."""
        found = self.compare(model)
        if found.orphans:
            self.store.delete_stale(found.orphans)
        if found.missing:
            with self.db.write() as session:
                waiting = active_document_ids(session)
                for document_id in sorted(found.missing.keys() - waiting):
                    enqueue(session, "REINDEX_DOCUMENT", {"document_id": document_id})
        if not found.consistent:
            log.warning(
                "index repaired", extra={"orphans": len(found.orphans), "documents": len(found.missing)}
            )
        return found
