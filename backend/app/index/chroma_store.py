"""The only module that talks to ChromaDB. Holds vectors and IDs, never document text."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

_WRITE_BATCH = 1000


@dataclass(frozen=True, slots=True)
class VectorHit:
    chunk_id: int
    document_id: int
    distance: float

    @property
    def similarity(self) -> float:
        return 1.0 - self.distance


def collection_name(model: str, chunking_version: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9-]+", "-", model).strip("-").lower()[:200]
    if slug != model:  # "Model:a" and "model-a" must not share a collection
        slug += "-" + hashlib.sha256(model.encode()).hexdigest()[:8]
    return f"chunks__{slug}__{chunking_version}"


class VectorStore:
    def __init__(self, path: Path, model: str, chunking_version: str) -> None:
        self._client: Any = chromadb.PersistentClient(
            path=str(path), settings=ChromaSettings(anonymized_telemetry=False)
        )
        self._lock = Lock()
        self._open(collection_name(model, chunking_version))

    def _open(self, name: str) -> None:
        self.name = name
        self._dimension: int | None = None
        self._collection: Any = self._client.get_or_create_collection(
            name, configuration={"hnsw": {"space": "cosine"}}, embedding_function=None
        )

    def beside(self, model: str, chunking_version: str) -> "VectorStore":
        """An empty collection for another model, filled while this one still answers. One collection
        per embedding model and chunking version: models are never mixed (BR-5)."""
        other = object.__new__(VectorStore)
        other._client, other._lock = self._client, self._lock
        other._open(collection_name(model, chunking_version))
        other.clear()
        return other

    def switch_to(self, other: "VectorStore") -> None:
        with self._lock:
            self.name, self._collection, self._dimension = other.name, other._collection, other._dimension

    def clear(self) -> None:
        with self._lock:
            self._client.delete_collection(self.name)
            self._open(self.name)

    def close(self) -> None:
        """Closes the index files. Each collection keeps four of them open, and a collection that was
        replaced by a rebuild keeps its own until then."""
        self._client.close()

    def heartbeat(self) -> None:
        self._client.heartbeat()

    def count(self) -> int:
        return int(self._collection.count())

    def dimension(self) -> int | None:
        """Vector size already stored, or None for an empty collection."""
        if self._dimension is None:
            sample = self._collection.peek(1)["embeddings"]
            self._dimension = len(sample[0]) if sample is not None and len(sample) else None
        return self._dimension

    def upsert(self, document_id: int, rows: list[tuple[str, int, str]], vectors: list[list[float]]) -> None:
        """`rows` are (vector_id, chunk_id, content_type)."""
        with self._lock:
            for start in range(0, len(rows), _WRITE_BATCH):
                part = rows[start : start + _WRITE_BATCH]
                self._collection.upsert(
                    ids=[vector_id for vector_id, _, _ in part],
                    embeddings=vectors[start : start + _WRITE_BATCH],
                    metadatas=[
                        {"document_id": document_id, "chunk_id": chunk_id, "content_type": content_type}
                        for _, chunk_id, content_type in part
                    ],
                )

    def delete_document(self, document_id: int) -> None:
        with self._lock:
            self._collection.delete(where={"document_id": document_id})

    def delete_stale(self, vectors: dict[str, int]) -> None:
        """Deletes vector IDs unless they were written again meanwhile. A document that is processed again
        uses the same vector IDs, but chunk IDs are never used twice."""
        ids = list(vectors)
        with self._lock:
            for start in range(0, len(ids), _WRITE_BATCH):
                page = self._collection.get(ids=ids[start : start + _WRITE_BATCH], include=["metadatas"])
                found = zip(page["ids"], page["metadatas"], strict=True)
                if stale := [key for key, metadata in found if metadata["chunk_id"] == vectors[key]]:
                    self._collection.delete(ids=stale)

    def drop_other_collections(self) -> None:
        with self._lock:
            for collection in self._client.list_collections():
                if collection.name != self.name:
                    self._client.delete_collection(collection.name)

    def all_ids(self) -> dict[str, int]:
        """Every stored vector ID with its chunk ID, for reconciliation."""
        found: dict[str, int] = {}
        offset = 0
        while True:
            page = self._collection.get(include=["metadatas"], limit=5000, offset=offset)
            if not page["ids"]:
                return found
            for vector_id, metadata in zip(page["ids"], page["metadatas"], strict=True):
                found[vector_id] = metadata["chunk_id"]
            offset += len(page["ids"])

    def query(self, vector: list[float], limit: int, allowed: list[int] | None) -> list[VectorHit]:
        """Nearest chunks; `allowed` restricts the search itself, not just its result."""
        where: Any = None if allowed is None else {"document_id": {"$in": allowed}}
        result = self._collection.query(
            query_embeddings=[vector], n_results=limit, where=where, include=["metadatas", "distances"]
        )
        return [
            VectorHit(int(meta["chunk_id"]), int(meta["document_id"]), float(distance))
            for meta, distance in zip(result["metadatas"][0], result["distances"][0], strict=True)
        ]
