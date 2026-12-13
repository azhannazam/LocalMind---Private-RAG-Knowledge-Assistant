"""Deterministic embeddings: a hashed bag of words, so shared vocabulary means similarity."""

import hashlib
import re

from app.clients.ollama import OllamaUnavailable
from app.embedding.base import normalise

DIMENSION = 256
_STOP = set(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "the",
        "to",
        "what",
        "when",
        "which",
        "who",
        "with",
    ]
)


def _stem(word: str) -> str:
    return re.sub(r"(ing|ed|es|s)$", "", word) if len(word) > 4 else word


class FakeEmbedder:
    def __init__(self, model_name: str = "fake-embedder") -> None:
        self.model_name = model_name
        self.available = True
        self.calls: list[list[str]] = []

    @property
    def dimension(self) -> int | None:
        return DIMENSION

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * DIMENSION
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            if word not in _STOP:
                digest = hashlib.sha256(_stem(word).encode()).digest()
                vector[int.from_bytes(digest[:4], "big") % DIMENSION] += 1.0
        if not any(vector):
            vector[0] = 1.0
        return normalise(vector)

    async def probe(self) -> int:
        return DIMENSION

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not self.available:
            raise OllamaUnavailable
        self.calls.append(texts)
        return [self._vector(text) for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        if not self.available:
            raise OllamaUnavailable
        return self._vector(text)
