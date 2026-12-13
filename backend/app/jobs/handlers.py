"""Document deletion (TSD 9.9). Ingestion lives in `ingestion/pipeline.py`."""

import asyncio
import shutil
from typing import Any

from sqlalchemy import update

from app.config import Settings
from app.db import Database
from app.index.chroma_store import VectorStore
from app.jobs.worker import RetryableJobError
from app.models import Document, MessageCitation
from app.services.settings import SettingsService


class DeleteHandler:
    """Vectors, then the file, then the rows: a crash at any point leaves a job that can be repeated."""

    def __init__(
        self, db: Database, settings: Settings, runtime: SettingsService, store: VectorStore
    ) -> None:
        self.db = db
        self.settings = settings
        self.runtime = runtime
        self.store = store

    async def run(self, job_id: int, payload: dict[str, Any]) -> None:
        document_id = int(payload["document_id"])
        await asyncio.to_thread(self.store.delete_document, document_id)
        try:
            shutil.rmtree(self.settings.files_dir / str(document_id))
        except FileNotFoundError:
            pass
        except OSError as exc:  # Windows refuses while someone is still downloading the file
            raise RetryableJobError("FILE_IN_USE", "The file is still in use.") from exc
        # Quotes of the document in earlier answers are content too: they go with it.
        quoted: dict[str, Any] = {"snippet": "", "location_label": ""}
        if self.runtime.get().scrub_titles_on_delete:
            quoted["document_title"] = "Deleted document"
        with self.db.write() as session:
            session.execute(
                update(MessageCitation).where(MessageCitation.document_id == document_id).values(**quoted)
            )
            document = session.get(Document, document_id)
            if document is not None:
                session.delete(document)

    def on_retry(self, payload: dict[str, Any], code: str, message: str) -> None:
        """Nothing to show: the document is already hidden."""

    def on_failed(self, payload: dict[str, Any], code: str, message: str) -> None:
        """The document stays DELETING and hidden; startup re-queues the deletion."""
