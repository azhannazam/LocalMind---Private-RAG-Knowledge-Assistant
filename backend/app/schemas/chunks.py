from pydantic import BaseModel

from app.ingestion.locations import location_label
from app.models import Chunk


class ChunkOut(BaseModel):
    id: int
    chunk_index: int
    content_type: str
    text: str
    token_count: int
    page_start: int | None
    location_label: str

    @classmethod
    def build(cls, chunk: Chunk) -> "ChunkOut":
        return cls(
            id=chunk.id,
            chunk_index=chunk.chunk_index,
            content_type=chunk.content_type,
            text=chunk.text,
            token_count=chunk.token_count,
            page_start=chunk.page_start,
            location_label=location_label(chunk),
        )


class ChunkContext(BaseModel):
    document_id: int
    document_title: str
    file_type: str
    chunk: ChunkOut
    previous: ChunkOut | None
    next: ChunkOut | None
