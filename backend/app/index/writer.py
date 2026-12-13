"""Keeps SQLite (source of truth) and ChromaDB in step (TSD 9.9)."""

import asyncio
from collections.abc import Sequence

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.db import Database
from app.index.chroma_store import VectorStore
from app.ingestion.chunker import ChunkDraft
from app.models import Chunk
from app.timeutil import utcnow_iso


class IndexWriter:
    def __init__(self, db: Database, store: VectorStore) -> None:
        self.db = db
        self.store = store

    def write_chunks(
        self, session: Session, document_id: int, chunks: Sequence[ChunkDraft], model: str, version: str
    ) -> None:
        """Replace the document's rows. The FTS5 index follows through triggers."""
        now = utcnow_iso()
        session.execute(delete(Chunk).where(Chunk.document_id == document_id))
        session.execute(
            insert(Chunk),
            [
                {
                    "document_id": document_id,
                    "chunk_index": index,
                    "content_type": draft.content_type,
                    "text": draft.text,
                    "token_count": draft.token_count,
                    "page_start": draft.page_start,
                    "page_end": draft.page_end,
                    "section_path": draft.section_path,
                    "sheet_name": draft.sheet_name,
                    "row_start": draft.row_start,
                    "row_end": draft.row_end,
                    "vector_id": f"doc{document_id}-c{index:04d}-{version}",
                    "embedding_model": model,
                    "created_at": now,
                }
                for index, draft in enumerate(chunks)
            ],
        )

    async def write_vectors(self, document_id: int, vectors: list[list[float]]) -> None:
        """Runs after the SQLite commit. Vectors are in `chunk_index` order."""
        with self.db.read() as session:
            found = session.execute(
                select(Chunk.vector_id, Chunk.id, Chunk.content_type)
                .where(Chunk.document_id == document_id)
                .order_by(Chunk.chunk_index)
            )
            rows = [(row.vector_id, row.id, row.content_type) for row in found]
        for attempt in (1, 2):
            try:
                await asyncio.to_thread(self._swap, document_id, rows, vectors)
                return
            except Exception:
                if attempt == 2:
                    raise
                await asyncio.sleep(1)

    def _swap(self, document_id: int, rows: list[tuple[str, int, str]], vectors: list[list[float]]) -> None:
        self.store.delete_document(document_id)
        self.store.upsert(document_id, rows, vectors)
