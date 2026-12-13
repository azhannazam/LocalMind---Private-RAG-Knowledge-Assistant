"""Composition root: builds every service once and hands them to whoever needs them."""

import asyncio
import logging
from collections.abc import Callable

from sqlalchemy import func, select

from app.clients.ollama import ModelNotFound, OllamaClient, OllamaUnavailable
from app.config import Settings
from app.db import Database
from app.embedding.active import ActiveEmbedder
from app.embedding.base import Embedder
from app.embedding.ollama import OllamaEmbedder
from app.index.chroma_store import VectorStore
from app.index.writer import IndexWriter
from app.ingestion.chunker import CHUNKING_VERSION
from app.ingestion.pipeline import IngestHandler
from app.jobs.activity import ChatActivity
from app.jobs.evaluation import EvaluationHandler
from app.jobs.handlers import DeleteHandler
from app.jobs.reindex import ReindexAllHandler, ReindexDocumentHandler
from app.jobs.worker import Worker
from app.models import Document
from app.rag.llm import LanguageModel
from app.rag.pipeline import RagPipeline
from app.rag.rerank import CrossEncoderReranker, Reranker
from app.rag.retriever import Retriever
from app.security import SessionSigner
from app.services.chat import ChatService
from app.services.chunks import ChunkService
from app.services.conversations import ConversationService
from app.services.documents import DocumentService
from app.services.evaluation import EvaluationService
from app.services.health import HealthService
from app.services.index import IndexService
from app.services.settings import SettingsService
from app.services.users import UserService

log = logging.getLogger(__name__)


class Container:
    """Pass `embedder`, `llm` or `reranker` to replace local inference with test doubles."""

    def __init__(
        self,
        settings: Settings,
        *,
        embedder: Embedder | None = None,
        llm: LanguageModel | None = None,
        reranker: Reranker | None = None,
        embedder_factory: Callable[[str], Embedder] | None = None,
    ) -> None:
        settings.prepare()
        self.settings = settings
        self.db = Database(settings.db_path)
        self.db.migrate()
        self.runtime = SettingsService(self.db, settings)
        config = self.runtime.get()

        self.ollama = OllamaClient(settings.ollama_base_url, settings.llm_timeout_seconds)
        build_embedder = embedder_factory or self._build_embedder
        self.embedder = ActiveEmbedder(
            embedder or build_embedder(self._indexed_with() or config.embedding_model)
        )
        self.store = VectorStore(settings.chroma_path, self.embedder.model_name, CHUNKING_VERSION)
        self.writer = IndexWriter(self.db, self.store)

        self.signer = SessionSigner(settings.load_session_secret(), settings.session_idle_hours * 3600)
        self.users = UserService(self.db, self.signer)
        self.documents = DocumentService(self.db, settings, self.runtime)
        self.chunks = ChunkService(self.db)
        self.conversations = ConversationService(self.db)

        # One generation at a time by default: a second one would halve the speed of both.
        self.generation_slots = asyncio.Semaphore(settings.llm_max_concurrency)
        self.activity = ChatActivity()
        self.retriever = Retriever(
            self.db, self.store, self.embedder, reranker or CrossEncoderReranker(settings.rerank_model)
        )
        self.pipeline = RagPipeline(self.retriever, llm or self.ollama, self.embedder)
        self.chat = ChatService(self.db, self.runtime, self.pipeline, self.generation_slots, self.activity)
        self.health = HealthService(
            self.db,
            self.store,
            self.runtime,
            self.embedder,
            None if embedder else self.ollama,
            settings.embedding_provider,
        )
        self.worker = Worker(
            self.db,
            {
                "INGEST_DOCUMENT": IngestHandler(
                    self.db, settings, self.runtime, self.embedder, self.writer, self.activity
                ),
                "DELETE_DOCUMENT": DeleteHandler(self.db, settings, self.runtime, self.store),
                "REINDEX_DOCUMENT": ReindexDocumentHandler(self.db, self.store, self.embedder, self.activity),
                "REINDEX_ALL": ReindexAllHandler(
                    self.db, self.store, self.embedder, self.activity, self.runtime, build_embedder
                ),
                "RUN_EVALUATION": EvaluationHandler(
                    self.db, settings, self.pipeline.llm, self.generation_slots
                ),
            },
        )
        self.index = IndexService(self.db, self.store, self.embedder, self.runtime, self.documents)
        self.evaluation = EvaluationService(self.db, self.runtime)

    def _indexed_with(self) -> str | None:
        """The model behind the existing vectors. After the setting was changed, search stays on this
        one until the index has been rebuilt."""
        with self.db.read() as session:
            return session.scalar(
                select(Document.embedding_model)
                .where(Document.status == "READY", Document.embedding_model.is_not(None))
                .group_by(Document.embedding_model)
                .order_by(func.count().desc())
                .limit(1)
            )

    def _build_embedder(self, model: str) -> Embedder:
        if self.settings.embedding_provider == "sentence_transformers":
            from app.embedding.sentence_transformers import SentenceTransformerEmbedder

            return SentenceTransformerEmbedder(model)
        return OllamaEmbedder(self.ollama, model)

    async def start(self) -> None:
        for leftover in self.settings.tmp_dir.glob("*.upload"):
            leftover.unlink(missing_ok=True)
        self.chat.recover()
        await asyncio.to_thread(self.index.repair)
        self.worker.start()
        self.documents.resume_unfinished()
        try:
            await self.embedder.probe()
        except (OllamaUnavailable, ModelNotFound):
            log.warning("embedding model not available yet")

    async def stop(self) -> None:
        await self.chat.stop()
        await self.worker.stop()
        await self.ollama.close()
        self.close()

    def close(self) -> None:
        """Closes the files. Enough for a container that was never started."""
        self.store.close()
        self.db.dispose()
