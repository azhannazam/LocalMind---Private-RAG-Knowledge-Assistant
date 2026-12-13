"""`INGEST_DOCUMENT`: parse → chunk → embed → index (TSD 9.1)."""

import asyncio
import json
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

from sqlalchemy import true, update

from app.clients.ollama import ModelNotFound, OllamaUnavailable, embedder_error
from app.config import Settings
from app.db import Database
from app.embedding.base import Embedder
from app.index.writer import IndexWriter
from app.ingestion.blocks import ParseError, ParseResult
from app.ingestion.chunker import CHUNKING_VERSION, ChunkDraft, Chunker
from app.ingestion.parsers import build_parsers
from app.jobs.activity import ChatActivity
from app.jobs.worker import RetryableJobError
from app.models import Document
from app.services.settings import SettingsService
from app.timeutil import utcnow_iso

EMBED_BATCH = 32
MIN_TEXT_CHARS = 50


class _Superseded(Exception):
    """The document was deleted or its file replaced while this job was running."""


class IngestHandler:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        runtime: SettingsService,
        embedder: Embedder,
        writer: IndexWriter,
        activity: ChatActivity,
    ) -> None:
        self.db = db
        self.settings = settings
        self.runtime = runtime
        self.embedder = embedder
        self.writer = writer
        self.activity = activity
        self.parsers = build_parsers(settings)

    async def run(self, job_id: int, payload: dict[str, Any]) -> None:
        with self.db.read() as session:
            document = session.get(Document, payload["document_id"])
        if document is None or document.status == "DELETING":
            return
        if payload.get("sha256", document.sha256) != document.sha256:
            return  # the file was replaced since; the newer job takes care of it
        await asyncio.to_thread(self._tidy, document.id)
        try:
            await self._ingest(document)
        except _Superseded:
            return
        except ParseError as exc:
            with suppress(_Superseded):
                self._update(
                    document.id,
                    document.sha256,
                    status="FAILED",
                    error_code=exc.code,
                    error_message=exc.message,
                )
        except (OllamaUnavailable, ModelNotFound) as exc:
            error = embedder_error(exc)
            message = error.message
            if isinstance(exc, OllamaUnavailable):
                message = (
                    "The embedding model is not reachable. Check that Ollama is running, then try again."
                )
            raise RetryableJobError(error.code, message) from exc

    async def _ingest(self, document: Document) -> None:
        timings: dict[str, int] = {}
        clock = time.monotonic()

        def lap(stage: str) -> None:
            nonlocal clock
            now = time.monotonic()
            timings[stage] = int((now - clock) * 1000)
            clock = now

        async def step(**values: Any) -> None:
            await asyncio.to_thread(self._update, document.id, document.sha256, **values)

        await step(status="PARSING", progress=0.0, error_code=None, error_message=None)
        path = self.settings.data_dir / document.stored_path
        parsed = await asyncio.to_thread(self._parse, document, path)
        lap("parse_ms")

        await step(status="CHUNKING", page_count=parsed.page_count, sheet_count=parsed.sheet_count)
        config = self.runtime.get()
        chunks = await asyncio.to_thread(Chunker(config.chunking).chunk, parsed.blocks, document.title)
        if not chunks:
            raise _no_text()
        lap("chunk_ms")

        await step(status="EMBEDDING")
        vectors: list[list[float]] = []
        for start in range(0, len(chunks), EMBED_BATCH):
            await self.activity.wait_until_idle()
            batch = chunks[start : start + EMBED_BATCH]
            vectors += await self.embedder.embed_documents([chunk.text for chunk in batch])
            await step(progress=len(vectors) / len(chunks))
        lap("embed_ms")

        model = self.embedder.model_name
        await asyncio.to_thread(self._write_chunks, document, chunks, model)
        await self.writer.write_vectors(document.id, vectors)
        lap("index_ms")
        timings["total_ms"] = sum(timings.values())

        now = utcnow_iso()
        await step(
            status="READY",
            progress=1.0,
            chunk_count=len(chunks),
            token_count=sum(chunk.token_count for chunk in chunks),
            used_ocr=parsed.used_ocr,
            embedding_model=model,
            chunking_version=CHUNKING_VERSION,
            error_message=" ".join(parsed.warnings) or None,
            timings_json=json.dumps(timings),
            ready_at=now,
        )

    def _tidy(self, document_id: int) -> None:
        """Remove what a replaced file left behind: vectors, and files that were open at the time."""
        with self.db.write() as session:  # the lock keeps a concurrent replace from storing a file now
            document = session.get(Document, document_id)
            if document is None:
                return
            if not document.chunk_count:
                self.writer.store.delete_document(document_id)
            current = self.settings.data_dir / document.stored_path
            for path in current.parent.glob("*"):
                if path != current:
                    with suppress(OSError):
                        path.unlink()

    def _write_chunks(self, document: Document, chunks: list[ChunkDraft], model: str) -> None:
        with self.db.write() as session:
            current = session.get(Document, document.id)
            if current is None or current.status == "DELETING" or current.sha256 != document.sha256:
                raise _Superseded
            self.writer.write_chunks(session, document.id, chunks, model, CHUNKING_VERSION)

    def _parse(self, document: Document, path: Path) -> ParseResult:
        if not path.is_file():
            raise ParseError("CORRUPT_FILE", "The stored file is missing. Upload the document again.")
        parsed = self.parsers[document.file_type].parse(path)
        length = sum(len(block.text) for block in parsed.blocks)
        if length < MIN_TEXT_CHARS:
            raise (
                _no_text()
                if not length
                else ParseError(
                    "NO_EXTRACTABLE_TEXT",
                    f"The document contains too little text: {length} characters, at least {MIN_TEXT_CHARS} are needed.",
                )
            )
        return parsed

    def _update(self, document_id: int, sha256: str, **values: Any) -> None:
        """Applies only while the document still exists with the same file."""
        with self.db.write() as session:
            result = session.execute(
                update(Document)
                .where(Document.id == document_id, Document.sha256 == sha256, Document.status != "DELETING")
                .values(updated_at=utcnow_iso(), **values)
            )
            if not result.rowcount:  # type: ignore[attr-defined]
                raise _Superseded

    def on_retry(self, payload: dict[str, Any], code: str, message: str) -> None:
        self._set_outcome(payload, "QUEUED", code, message)

    def on_failed(self, payload: dict[str, Any], code: str, message: str) -> None:
        self._set_outcome(payload, "FAILED", code, message)

    def _set_outcome(self, payload: dict[str, Any], status: str, code: str, message: str) -> None:
        same_file = Document.sha256 == payload["sha256"] if "sha256" in payload else true()
        with self.db.write() as session:
            session.execute(
                update(Document)
                .where(
                    Document.id == payload["document_id"],
                    same_file,
                    Document.status.not_in(("DELETING", "READY")),
                )
                .values(status=status, error_code=code, error_message=message, updated_at=utcnow_iso())
            )


def _no_text() -> ParseError:
    return ParseError("NO_EXTRACTABLE_TEXT", "The document contains no text that can be searched.")
