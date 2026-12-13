"""State of the search index, repair and rebuild. For administrators: names no document (FR-AU-3)."""

import logging

from sqlalchemy import func, or_, select

from app.db import Database
from app.embedding.active import ActiveEmbedder
from app.errors import AppError
from app.index.chroma_store import VectorStore
from app.index.reconcile import Comparison, Reconciler
from app.ingestion.chunker import CHUNKING_VERSION
from app.jobs.queue import enqueue
from app.models import Document, Job
from app.schemas.admin import AttentionDocument, IndexJob, IndexStatus, RepairOut
from app.services import audit
from app.services.documents import DocumentService
from app.services.settings import SettingsService
from app.services.users import CurrentUser

ATTENTION_LIMIT = 100
ACTIVE = ("QUEUED", "RUNNING")

log = logging.getLogger(__name__)


class IndexService:
    def __init__(
        self,
        db: Database,
        store: VectorStore,
        embedder: ActiveEmbedder,
        runtime: SettingsService,
        documents: DocumentService,
    ) -> None:
        self.db = db
        self.store = store
        self.embedder = embedder
        self.runtime = runtime
        self.documents = documents
        self.reconciler = Reconciler(db, store)
        self.last_repair: Comparison | None = None

    def repair(self) -> None:
        """Runs at startup. The application starts even when the vector store does not answer."""
        try:
            self.last_repair = self.reconciler.repair(self.embedder.model_name)
        except Exception:
            log.exception("index could not be checked")

    def status(self) -> IndexStatus:
        found = self.reconciler.compare(self.embedder.model_name)
        configured = self.runtime.get().embedding_model
        stored, reported = self.store.dimension(), self.embedder.dimension
        with self.db.read() as session:
            rebuilds = select(Job).where(Job.job_type == "REINDEX_ALL").order_by(Job.id.desc())
            job = session.scalar(rebuilds.limit(1))
            repairs = select(func.count(Job.id)).where(
                Job.job_type == "REINDEX_DOCUMENT", Job.status.in_(ACTIVE)
            )
            repairs_waiting = session.scalar(repairs) or 0
            counts = session.execute(select(Document.status, func.count()).group_by(Document.status))
            by_status = {status: count for status, count in counts}
            incomplete = sorted(found.missing)[:ATTENTION_LIMIT]
            attention = session.scalars(
                select(Document)
                .where(or_(Document.status != "READY", Document.id.in_(incomplete)))
                .order_by(Document.id)
                .limit(ATTENTION_LIMIT)
            ).all()
        if job is not None and job.status in ACTIVE:
            state = "REINDEXING"
        elif configured != self.embedder.model_name or (stored and reported and stored != reported):
            state = "REINDEX_REQUIRED"
        else:
            state = "OK" if found.consistent else "INCONSISTENT"
        return IndexStatus(
            state=state,
            embedding_model=self.embedder.model_name,
            configured_embedding_model=configured,
            dimension=stored or reported,
            chunking_version=CHUNKING_VERSION,
            chunks=found.chunks,
            vectors=found.vectors,
            orphan_vectors=len(found.orphans),
            missing_vectors=sum(found.missing.values()),
            consistent=found.consistent,
            checked_at=found.checked_at,
            repairs_waiting=repairs_waiting,
            last_repair=_repair_out(self.last_repair) if self.last_repair else None,
            job=IndexJob(status=job.status, progress=job.progress, error_code=job.last_error)
            if job
            else None,
            documents_by_status=by_status,
            attention=[
                AttentionDocument(
                    id=document.id,
                    owner=document.owner.display_name,
                    file_type=document.file_type,
                    status=document.status,
                    error_code=document.error_code,
                    missing_vectors=found.missing.get(document.id, 0),
                )
                for document in attention
            ],
        )

    def reconcile(self, actor: CurrentUser) -> RepairOut:
        self.last_repair = self.reconciler.repair(self.embedder.model_name)
        result = _repair_out(self.last_repair)
        with self.db.write() as session:
            detail = {"orphan_vectors": result.orphan_vectors, "documents": result.documents}
            audit.record(session, "INDEX_RECONCILED", "index", actor_id=actor.id, detail=detail)
        return result

    def reindex(self, actor: CurrentUser, rechunk: bool) -> None:
        """`rechunk` reads every file again with the current chunk settings; otherwise only the stored
        passages are embedded again."""
        with self.db.write() as session:
            running = select(Job.id).where(Job.job_type == "REINDEX_ALL", Job.status.in_(ACTIVE))
            if session.scalar(running.limit(1)) is not None:
                raise AppError(409, "REINDEX_RUNNING", "The index is already being rebuilt.")
            enqueue(session, "REINDEX_ALL", {})
            detail = {"rechunk": rechunk}
            audit.record(session, "INDEX_REBUILD_STARTED", "index", actor_id=actor.id, detail=detail)
            if rechunk:
                self.documents.requeue_all(session)


def _repair_out(found: Comparison) -> RepairOut:
    return RepairOut(
        orphan_vectors=len(found.orphans),
        missing_vectors=sum(found.missing.values()),
        documents=len(found.missing),
        checked_at=found.checked_at,
    )
