"""In-process worker draining the SQLite `jobs` table (TSD 9.10)."""

import asyncio
import json
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.db import Database
from app.models import Job
from app.timeutil import utcnow_iso

log = logging.getLogger(__name__)

BACKOFF_SECONDS = (5, 30, 120)
POLL_SECONDS = 0.5
BUSY_WAIT_SECONDS = 2.0


class RetryableJobError(Exception):
    """A temporary condition (Ollama down, file locked): try again later."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


_BUSY = RetryableJobError("DATABASE_BUSY", "The database was busy. Processing will be tried again.")


class JobHandler(Protocol):
    async def run(self, job_id: int, payload: dict[str, Any]) -> None: ...

    def on_retry(self, payload: dict[str, Any], code: str, message: str) -> None: ...

    def on_failed(self, payload: dict[str, Any], code: str, message: str) -> None: ...


# Evaluation runs take hours; a lane of its own keeps uploads moving meanwhile.
LANES: tuple[tuple[str, ...], ...] = (
    ("INGEST_DOCUMENT", "DELETE_DOCUMENT", "REINDEX_DOCUMENT", "REINDEX_ALL"),
    ("RUN_EVALUATION",),
)


class Worker:
    def __init__(self, db: Database, handlers: dict[str, JobHandler]) -> None:
        self.db = db
        self.handlers = handlers
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        self.recover()
        self._tasks = [asyncio.create_task(self._loop(lane)) for lane in LANES]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        self._give_back()

    def _give_back(self) -> None:
        """An ordinary stop is not the fault of the file, so it does not use up one of its attempts."""
        try:
            with self.db.write() as session:
                for job in session.scalars(select(Job).where(Job.status == "RUNNING")):
                    job.status, job.locked_at, job.run_after = "QUEUED", None, utcnow_iso()
                    job.attempts = max(0, job.attempts - 1)
        except OperationalError:
            log.warning("running jobs could not be given back; the next start does it")

    def recover(self) -> None:
        """Jobs still RUNNING belong to a process that died. Attempts are kept, so a file that
        crashes the process cannot do so forever."""
        exhausted: list[tuple[str, dict[str, Any]]] = []
        with self.db.write() as session:
            for job in session.scalars(select(Job).where(Job.status == "RUNNING")):
                if job.attempts >= job.max_attempts:
                    job.status, job.last_error, job.finished_at = "FAILED", "INTERRUPTED", utcnow_iso()
                    exhausted.append((job.job_type, json.loads(job.payload_json)))
                else:
                    job.status, job.locked_at, job.run_after = "QUEUED", None, utcnow_iso()
        for job_type, payload in exhausted:
            self.handlers[job_type].on_failed(
                payload, "INTERRUPTED", "Processing was interrupted repeatedly."
            )

    async def _loop(self, lane: tuple[str, ...]) -> None:
        while True:
            try:
                if not await self.run_next(lane):
                    await asyncio.sleep(POLL_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("job loop error")
                await asyncio.sleep(5)

    async def drain(self) -> None:
        """Run everything that is due now; used by tests and scripts."""
        for lane in LANES:
            while await self.run_next(lane):
                pass

    def _claim(self, lane: tuple[str, ...]) -> Job | None:
        due = select(Job.id).where(
            Job.status == "QUEUED", Job.run_after <= utcnow_iso(), Job.job_type.in_(lane)
        )
        with self.db.read() as session:
            if session.scalar(due.limit(1)) is None:
                return None
        with self.db.write() as session:
            job = session.scalar(select(Job).where(Job.id.in_(due)).order_by(Job.run_after, Job.id).limit(1))
            if job is not None:
                job.status, job.locked_at = "RUNNING", utcnow_iso()
                job.attempts += 1
            return job

    async def run_next(self, lane: tuple[str, ...]) -> bool:
        job = self._claim(lane)
        if job is None:
            return False
        payload = json.loads(job.payload_json)
        handler = self.handlers[job.job_type]
        started = time.monotonic()
        extra = {"job_id": job.id, "job_type": job.job_type, "document_id": payload.get("document_id")}
        try:
            await handler.run(job.id, payload)
        except (RetryableJobError, OperationalError) as exc:
            error = exc if isinstance(exc, RetryableJobError) else _BUSY
            if job.attempts < job.max_attempts:
                delay = BACKOFF_SECONDS[min(job.attempts, len(BACKOFF_SECONDS)) - 1]
                await self._persist(lambda: handler.on_retry(payload, error.code, error.message))
                await self._persist(lambda: self._finish(job.id, "QUEUED", error.code, retry_in=delay))
                log.warning("job will be retried", extra={**extra, "error_code": error.code})
            else:
                await self._persist(lambda: handler.on_failed(payload, error.code, error.message))
                await self._persist(lambda: self._finish(job.id, "FAILED", error.code))
                log.error("job failed", extra={**extra, "error_code": error.code})
        except Exception as exc:
            name = type(exc).__name__
            log.exception("job failed", extra=extra)
            await self._persist(
                lambda: handler.on_failed(payload, "INTERNAL_ERROR", "The document could not be processed.")
            )
            await self._persist(lambda: self._finish(job.id, "FAILED", name))
        else:
            await self._persist(lambda: self._finish(job.id, "SUCCEEDED", None))
            duration = int((time.monotonic() - started) * 1000)
            log.info("job done", extra={**extra, "duration_ms": duration})
        return True

    async def _persist(self, write: Callable[[], None]) -> None:
        """An outcome must be stored, or the document would look busy until the next restart."""
        while True:
            try:
                await asyncio.to_thread(write)
                return
            except OperationalError:
                log.warning("database is busy, waiting to store a job result")
                await asyncio.sleep(BUSY_WAIT_SECONDS)

    def _finish(self, job_id: int, status: str, error: str | None, retry_in: float | None = None) -> None:
        with self.db.write() as session:
            job = session.get_one(Job, job_id)
            job.status, job.last_error, job.locked_at = status, error, None
            if retry_in is None:
                job.finished_at = utcnow_iso()
                job.progress = 1.0 if status == "SUCCEEDED" else job.progress
            else:
                job.run_after = utcnow_iso(retry_in)
