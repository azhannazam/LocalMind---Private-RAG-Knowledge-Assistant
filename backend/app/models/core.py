"""ORM mappings for the Phase 1 tables. Constraints live in the Alembic migrations."""

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str]
    display_name: Mapped[str]
    password_hash: Mapped[str]
    role: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[str]
    last_login_at: Mapped[str | None]


class RevokedSession(Base):
    __tablename__ = "revoked_sessions"

    session_id: Mapped[str] = mapped_column(primary_key=True)
    expires_at: Mapped[str]


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str]
    original_filename: Mapped[str]
    stored_path: Mapped[str]  # relative to DATA_DIR
    file_type: Mapped[str]
    mime_type: Mapped[str]
    file_size_bytes: Mapped[int]
    sha256: Mapped[str]
    visibility: Mapped[str] = mapped_column(default="PRIVATE")
    status: Mapped[str] = mapped_column(default="UPLOADED")
    progress: Mapped[float] = mapped_column(default=0.0)
    page_count: Mapped[int | None]
    sheet_count: Mapped[int | None]
    chunk_count: Mapped[int] = mapped_column(default=0)
    token_count: Mapped[int] = mapped_column(default=0)
    used_ocr: Mapped[bool] = mapped_column(default=False)
    embedding_model: Mapped[str | None]
    chunking_version: Mapped[str | None]
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]
    timings_json: Mapped[str | None]
    created_at: Mapped[str]
    updated_at: Mapped[str]
    ready_at: Mapped[str | None]

    owner: Mapped[User] = relationship(lazy="joined")


class DocumentPermission(Base):
    __tablename__ = "document_permissions"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    granted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[str]


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[str]
    payload_json: Mapped[str]
    status: Mapped[str] = mapped_column(default="QUEUED")
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    run_after: Mapped[str]
    locked_at: Mapped[str | None]
    progress: Mapped[float] = mapped_column(default=0.0)
    last_error: Mapped[str | None]
    created_at: Mapped[str]
    finished_at: Mapped[str | None]


class AuditEntry(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[str]
    actor_type: Mapped[str]
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str]
    entity_type: Mapped[str]
    entity_id: Mapped[int | None]
    detail_json: Mapped[str | None]
    prev_hash: Mapped[str]
    entry_hash: Mapped[str]


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    value_json: Mapped[str]
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[str]
