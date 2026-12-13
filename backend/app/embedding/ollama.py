"""Default embedder: an embedding model served by the local Ollama."""

from app.clients.ollama import OllamaClient
from app.embedding.base import normalise, prefixes_for

# Short requests keep a waiting chat question from queueing behind a long ingestion call on a CPU.
REQUEST_SIZE = 8


class OllamaEmbedder:
    def __init__(self, client: OllamaClient, model_name: str) -> None:
        self._client = client
        self.model_name = model_name
        self._dimension: int | None = None
        self._document_prefix, self._query_prefix = prefixes_for(model_name)

    @property
    def dimension(self) -> int | None:
        return self._dimension

    async def probe(self) -> int:
        (vector,) = await self._client.embed(self.model_name, [self._query_prefix + "probe"])
        self._dimension = len(vector)
        return self._dimension

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), REQUEST_SIZE):
            batch = [self._document_prefix + text for text in texts[start : start + REQUEST_SIZE]]
            vectors.extend(normalise(v) for v in await self._client.embed(self.model_name, batch))
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        (vector,) = await self._client.embed(self.model_name, [self._query_prefix + text])
        self._dimension = len(vector)
        return normalise(vector)
