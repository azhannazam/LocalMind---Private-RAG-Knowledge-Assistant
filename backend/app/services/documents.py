"""Document library: upload, listing, metadata and file access."""

import logging
import shutil
import time
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.access import control as access
from app.config import Settings
from app.db import Database
from app.errors import AppError, not_found
from app.jobs.queue import active_document_ids, enqueue
from app.models import Chunk, Document, DocumentPermission, User
from app.schemas.common import Page, Paging
from app.schemas.documents import DocumentOut, PersonOut, SharingOut
from app.services import audit
from app.services.settings import SettingsService
from app.services.uploads import MIME_TYPES, StagedFile, stage_upload
from app.services.users import CurrentUser
from app.textutil import fold, strip_invisible
from app.timeutil import utcnow_iso

VIEW_SECONDS = 600.0

log = logging.getLogger(__name__)


def _enqueue_ingestion(session: Session, document: Document) -> None:
    """The hash ties the job to this file: a job for a file replaced since has nothing to do."""
    enqueue(session, "INGEST_DOCUMENT", {"document_id": document.id, "sha256": document.sha256})


class DocumentService:
    def __init__(self, db: Database, settings: Settings, runtime: SettingsService) -> None:
        self.db = db
        self.settings = settings
        self.runtime = runtime
        self._viewed: dict[tuple[int, int, str], float] = {}

    # --- upload ---

    def upload(self, user: CurrentUser, source: BinaryIO, filename: str | None, visibility: str) -> Document:
        staged = stage_upload(source, filename, self.settings.tmp_dir, self._max_upload_bytes())
        target: Path | None = None
        try:
            with self.db.write() as session:
                self._reject_duplicate(session, user.id, staged.sha256)
                now = utcnow_iso()
                document = Document(
                    owner_id=user.id,
                    title=staged.title,
                    original_filename=staged.filename,
                    stored_path="",
                    file_type=staged.file_type,
                    mime_type=MIME_TYPES[staged.file_type],
                    file_size_bytes=staged.size,
                    sha256=staged.sha256,
                    visibility=visibility,
                    status="QUEUED",
                    created_at=now,
                    updated_at=now,
                )
                session.add(document)
                session.flush()
                target = self._store(document, staged)
                _enqueue_ingestion(session, document)
                audit.record(
                    session,
                    "DOCUMENT_UPLOADED",
                    "document",
                    document.id,
                    actor_id=user.id,
                    detail={"file_type": staged.file_type, "size": staged.size, "visibility": visibility},
                )
            return document
        except BaseException:
            if target is not None:
                shutil.rmtree(target.parent, ignore_errors=True)
            raise
        finally:
            staged.path.unlink(missing_ok=True)

    def _max_upload_bytes(self) -> int:
        return self.runtime.get().max_upload_mb * 1024 * 1024

    @staticmethod
    def _reject_duplicate(session: Session, owner_id: int, sha256: str) -> None:
        existing = session.scalar(
            select(Document).where(Document.owner_id == owner_id, Document.sha256 == sha256)
        )
        if existing is None:
            return
        if existing.status == "DELETING":
            raise AppError(
                409, "DUPLICATE_UPLOAD", "This file is still being deleted. Try again in a moment."
            )
        raise AppError(
            409, "DUPLICATE_UPLOAD", "You have already uploaded this file.", [{"document_id": existing.id}]
        )

    def _store(self, document: Document, staged: StagedFile) -> Path:
        relative = Path("files") / str(document.id) / f"{staged.sha256}.{staged.file_type.lower()}"
        target = self.settings.data_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(staged.path, target)
        document.stored_path = relative.as_posix()
        return target

    # --- reading ---

    def list_readable(
        self,
        user: CurrentUser,
        paging: Paging,
        *,
        q: str | None = None,
        file_type: str | None = None,
        status: str | None = None,
        owner: str | None = None,
        sort: str = "-created_at",
    ) -> Page[DocumentOut]:
        conditions = [access.readable_clause(user.id)]
        if q and (wanted := fold(strip_invisible(q))):
            conditions.append(func.fold(Document.title).contains(wanted, autoescape=True))
        if file_type:
            conditions.append(Document.file_type == file_type)
        if status:
            conditions.append(Document.status == status)
        if owner == "me":
            conditions.append(Document.owner_id == user.id)
        elif owner == "others":
            conditions.append(Document.owner_id != user.id)
        column = {
            "title": func.lower(Document.title),
            "created_at": Document.created_at,
            "file_size_bytes": Document.file_size_bytes,
        }[sort.lstrip("-")]
        order = column.desc() if sort.startswith("-") else column.asc()
        with self.db.read() as session:
            total = session.scalar(select(func.count(Document.id)).where(*conditions)) or 0
            rows = session.scalars(
                select(Document)
                .where(*conditions)
                .order_by(order, Document.id.desc())
                .offset(paging.offset)
                .limit(paging.page_size)
            )
            items = [DocumentOut.build(row, user.id) for row in rows]
        return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)

    def get(self, user: CurrentUser, document_id: int) -> DocumentOut:
        with self.db.read() as session:
            document = access.require_readable(session, user.id, document_id)
            return self._detail(session, document, user.id)

    @staticmethod
    def _detail(session: Session, document: Document, viewer_id: int) -> DocumentOut:
        if document.owner_id != viewer_id:
            return DocumentOut.build(document, viewer_id)
        return DocumentOut.build(document, viewer_id, DocumentService._shared_with(session, document))

    @staticmethod
    def _shared_with(session: Session, document: Document) -> list[PersonOut]:
        people = session.execute(
            select(User.id, User.display_name)
            .join(DocumentPermission, DocumentPermission.user_id == User.id)
            .where(DocumentPermission.document_id == document.id)
            .order_by(func.lower(User.display_name))
        )
        return [PersonOut(id=row.id, display_name=row.display_name) for row in people]

    def open_file(self, user: CurrentUser, document_id: int, *, partial: bool) -> tuple[Document, Path]:
        """Every download is audited. A PDF viewer sends many range requests per view; those count once
        per user, document and ten minutes, whatever bytes they ask for."""
        with self.db.read() as session:
            document = access.require_readable(session, user.id, document_id)
        path = self.settings.data_dir / document.stored_path
        if not path.is_file():
            raise not_found()
        key, now = (user.id, document.id, document.sha256), time.monotonic()
        if not partial or now - self._viewed.get(key, -VIEW_SECONDS) >= VIEW_SECONDS:
            self._viewed = {k: t for k, t in self._viewed.items() if now - t < VIEW_SECONDS} | {key: now}
            with self.db.write() as session:
                audit.record(session, "DOCUMENT_DOWNLOADED", "document", document.id, actor_id=user.id)
        return document, path

    # --- changes ---

    def rename(self, user: CurrentUser, document_id: int, title: str) -> DocumentOut:
        with self.db.write() as session:
            document = access.require_owner(session, user.id, document_id)
            document.title = title
            document.updated_at = utcnow_iso()
            audit.record(session, "DOCUMENT_RENAMED", "document", document.id, actor_id=user.id)
            return self._detail(session, document, user.id)

    def share(self, user: CurrentUser, document_id: int, visibility: str, user_ids: list[int]) -> SharingOut:
        """Takes effect with the next request of every user (TSD 10.4). Named people are kept only for
        SHARED, so no forgotten grant can come back to life later."""
        wanted = set(user_ids)
        with self.db.write() as session:
            document = access.require_owner(session, user.id, document_id)
            active = set(
                session.scalars(select(User.id).where(User.id.in_(wanted), User.is_active.is_(True)))
            )
            if user.id in wanted or active != wanted:
                raise AppError(
                    400,
                    "VALIDATION_ERROR",
                    "Someone you selected can no longer be given access. Check the list and save again.",
                )
            if visibility != "SHARED":
                wanted = set()
            grants = select(DocumentPermission.user_id).where(DocumentPermission.document_id == document.id)
            current = set(session.scalars(grants))
            if visibility != document.visibility or wanted != current:
                session.execute(
                    delete(DocumentPermission).where(
                        DocumentPermission.document_id == document.id,
                        DocumentPermission.user_id.not_in(wanted),
                    )
                )
                now = utcnow_iso()
                for person in sorted(wanted - current):
                    session.add(
                        DocumentPermission(
                            document_id=document.id, user_id=person, granted_by=user.id, granted_at=now
                        )
                    )
                detail = {"from": document.visibility, "to": visibility, "user_ids": sorted(wanted)}
                if visibility != document.visibility:
                    # Only then: other readers must not notice that someone was added or removed.
                    document.visibility = visibility
                    document.updated_at = now
                audit.record(
                    session,
                    "DOCUMENT_SHARING_CHANGED",
                    "document",
                    document.id,
                    actor_id=user.id,
                    detail=detail,
                )
            return SharingOut(
                document_id=document.id,
                visibility=document.visibility,
                shared_with=self._shared_with(session, document),
            )

    def delete(self, user: CurrentUser, document_id: int) -> None:
        """Hidden from every query at once; the worker then removes vectors, file and rows."""
        with self.db.write() as session:
            document = access.require_manageable(session, user.id, user.role, document_id)
            document.status = "DELETING"
            document.updated_at = utcnow_iso()
            enqueue(session, "DELETE_DOCUMENT", {"document_id": document.id})
            audit.record(
                session,
                "DOCUMENT_DELETED",
                "document",
                document.id,
                actor_id=user.id,
                detail={"by_owner": document.owner_id == user.id},
            )

    def replace(
        self, user: CurrentUser, document_id: int, source: BinaryIO, filename: str | None
    ) -> DocumentOut:
        with self.db.read() as session:
            access.require_owner(session, user.id, document_id)
        staged = stage_upload(source, filename, self.settings.tmp_dir, self._max_upload_bytes())
        target: Path | None = None
        try:
            with self.db.write() as session:
                document = access.require_owner(session, user.id, document_id)
                self._reject_duplicate(session, user.id, staged.sha256)
                previous = self.settings.data_dir / document.stored_path
                document.original_filename = staged.filename
                document.file_type = staged.file_type
                document.mime_type = MIME_TYPES[staged.file_type]
                document.file_size_bytes = staged.size
                document.sha256 = staged.sha256
                target = self._store(document, staged)
                self._forget_content(session, document)
                self._requeue(session, document)
                audit.record(session, "DOCUMENT_REPLACED", "document", document.id, actor_id=user.id)
                result = self._detail(session, document, user.id)
        except BaseException:
            if target is not None:
                target.unlink(missing_ok=True)
            raise
        finally:
            staged.path.unlink(missing_ok=True)
        try:
            previous.unlink(missing_ok=True)
        except OSError:  # still open in a download on Windows; removed with the document
            log.warning("replaced file is still in use", extra={"document_id": document_id})
        return result

    def reingest(self, user: CurrentUser, document_id: int) -> None:
        with self.db.write() as session:
            document = access.require_manageable(session, user.id, user.role, document_id)
            if document.status not in ("READY", "FAILED"):
                raise AppError(409, "DOCUMENT_NOT_READY", "This document is already being processed.")
            self._requeue(session, document)
            audit.record(session, "DOCUMENT_REINGESTED", "document", document.id, actor_id=user.id)

    @staticmethod
    def _forget_content(session: Session, document: Document) -> None:
        """Passages and statistics of the old file must not be shown as those of the new one."""
        session.execute(delete(Chunk).where(Chunk.document_id == document.id))
        document.chunk_count = document.token_count = 0
        document.page_count = document.sheet_count = None
        document.used_ocr = False
        document.embedding_model = document.chunking_version = None
        document.timings_json = document.ready_at = None

    @staticmethod
    def _requeue(session: Session, document: Document) -> None:
        document.status = "QUEUED"
        document.progress = 0.0
        document.error_code = document.error_message = None
        document.updated_at = utcnow_iso()
        _enqueue_ingestion(session, document)

    def requeue_all(self, session: Session) -> None:
        """Read every file again, for example after the chunk settings changed."""
        active = active_document_ids(session)
        for document in session.scalars(
            select(Document).where(Document.status.in_(("READY", "FAILED")))
        ).all():
            if document.id not in active:
                self._requeue(session, document)

    def resume_unfinished(self) -> None:
        """On startup, give every document stuck in a transitional state a job again."""
        with self.db.write() as session:
            active = active_document_ids(session)
            stuck = select(Document).where(Document.status.not_in(("READY", "FAILED")))
            for document in session.scalars(stuck).all():
                if document.id in active:
                    continue
                if document.status == "DELETING":
                    enqueue(session, "DELETE_DOCUMENT", {"document_id": document.id})
                else:
                    self._requeue(session, document)
