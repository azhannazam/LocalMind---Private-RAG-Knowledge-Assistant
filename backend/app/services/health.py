"""What `/health` reports: database, vector store, Ollama, both models and index counts."""

import asyncio
from typing import Any

from sqlalchemy import func, select, text

from app.clients.ollama import OllamaClient, OllamaUnavailable, same_model
from app.db import Database
from app.embedding.base import Embedder
from app.embedding.sentence_transformers import remedy
from app.index.chroma_store import VectorStore
from app.models import Chunk
from app.services.settings import SettingsService


class HealthService:
    def __init__(
        self,
        db: Database,
        store: VectorStore,
        runtime: SettingsService,
        embedder: Embedder,
        ollama: OllamaClient | None,
        embedding_provider: str = "ollama",
    ) -> None:
        self.db = db
        self.store = store
        self.runtime = runtime
        self.embedder = embedder
        self.ollama = ollama
        self.embedding_provider = embedding_provider

    def _local(self) -> dict[str, Any]:
        report: dict[str, Any] = {"db": "ok", "chroma": "ok"}
        chunks = vectors = None
        try:
            with self.db.read() as session:
                session.execute(text("SELECT 1"))
                chunks = session.scalar(select(func.count(Chunk.id)))
        except Exception:
            report["db"] = "error"
        try:
            vectors = self.store.count()
        except Exception:
            report["chroma"] = "error"
        report["index"] = {"chunks": chunks, "vectors": vectors, "consistent": chunks == vectors}
        return report

    async def check(self) -> dict[str, Any]:
        report = await asyncio.to_thread(self._local)
        config = self.runtime.get()
        try:
            installed = await self.ollama.list_models() if self.ollama else None
            report["ollama"] = "ok"
        except OllamaUnavailable:
            installed = []
            report["ollama"] = "unavailable"

        def present(name: str) -> bool:
            return installed is None or any(same_model(model, name) for model in installed)

        llm, embedding = config.llm_model, self.embedder.model_name
        report["llm_model"] = _model(llm, None if present(llm) else f"ollama pull {llm}")
        if self.embedding_provider == "sentence_transformers":
            command = await asyncio.to_thread(remedy, embedding)
        else:
            command = None if present(embedding) else f"ollama pull {embedding}"
        report["embedding_model"] = _model(embedding, command)
        report["embedding_model"]["dimension"] = self.embedder.dimension
        healthy = (
            report["db"] == report["chroma"] == report["ollama"] == "ok"
            and report["llm_model"]["present"]
            and report["embedding_model"]["present"]
        )
        report["max_upload_mb"] = config.max_upload_mb
        return {"status": "ok" if healthy else "degraded", **report}


def _model(name: str, command: str | None) -> dict[str, Any]:
    """`command` gets the model when it is missing."""
    entry: dict[str, Any] = {"name": name, "present": command is None}
    if command:
        entry["hint"] = command
    return entry
