from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    chunk_index: Mapped[int]
    content_type: Mapped[str]
    text: Mapped[str]
    token_count: Mapped[int]
    page_start: Mapped[int | None]
    page_end: Mapped[int | None]
    section_path: Mapped[str | None]
    sheet_name: Mapped[str | None]
    row_start: Mapped[int | None]  # sheet rows; paragraph numbers for DOCX, TXT and MD
    row_end: Mapped[int | None]
    vector_id: Mapped[str]
    embedding_model: Mapped[str]
    created_at: Mapped[str]
