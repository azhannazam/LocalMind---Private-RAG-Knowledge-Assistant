"""The embedder in use. Re-indexing replaces it without a restart."""

from app.embedding.base import Embedder


class ActiveEmbedder:
    """Everything that embeds holds this object, so all parts change the model at the same moment."""

    def __init__(self, current: Embedder) -> None:
        self.current = current

    @property
    def model_name(self) -> str:
        return self.current.model_name

    @property
    def dimension(self) -> int | None:
        return self.current.dimension

    async def probe(self) -> int:
        return await self.current.probe()

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self.current.embed_documents(texts)

    async def embed_query(self, text: str) -> list[float]:
        return await self.current.embed_query(text)
