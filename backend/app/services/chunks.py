"""Chunk browser and source viewer."""

from sqlalchemy import func, select

from app.access import control as access
from app.db import Database
from app.errors import not_found
from app.models import Chunk
from app.schemas.chunks import ChunkContext, ChunkOut
from app.schemas.common import Page, Paging
from app.services.users import CurrentUser


class ChunkService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_for_document(self, user: CurrentUser, document_id: int, paging: Paging) -> Page[ChunkOut]:
        with self.db.read() as session:
            access.require_readable(session, user.id, document_id)
            condition = Chunk.document_id == document_id
            total = session.scalar(select(func.count(Chunk.id)).where(condition)) or 0
            rows = session.scalars(
                select(Chunk)
                .where(condition)
                .order_by(Chunk.chunk_index)
                .offset(paging.offset)
                .limit(paging.page_size)
            )
            items = [ChunkOut.build(row) for row in rows]
        return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)

    def with_neighbours(self, user: CurrentUser, chunk_id: int) -> ChunkContext:
        with self.db.read() as session:
            chunk = session.get(Chunk, chunk_id)
            if chunk is None:
                raise not_found()
            document = access.require_readable(session, user.id, chunk.document_id)
            around = {
                row.chunk_index: ChunkOut.build(row)
                for row in session.scalars(
                    select(Chunk).where(
                        Chunk.document_id == chunk.document_id,
                        Chunk.chunk_index.between(chunk.chunk_index - 1, chunk.chunk_index + 1),
                    )
                )
            }
            return ChunkContext(
                document_id=document.id,
                document_title=document.title,
                file_type=document.file_type,
                chunk=around[chunk.chunk_index],
                previous=around.get(chunk.chunk_index - 1),
                next=around.get(chunk.chunk_index + 1),
            )
