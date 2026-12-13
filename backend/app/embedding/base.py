import math
from typing import Protocol


class Embedder(Protocol):
    @property
    def model_name(self) -> str: ...

    @property
    def dimension(self) -> int | None:
        """Vector size reported by the model; None until `probe()` has succeeded."""

    async def probe(self) -> int: ...

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


def normalise(vector: list[float]) -> list[float]:
    length = math.sqrt(sum(value * value for value in vector))
    return [value / length for value in vector] if length else vector


# Task prefixes the models were trained with: (document, query).
PREFIXES = {
    "nomic-embed-text": ("search_document: ", "search_query: "),
    "mxbai-embed-large": ("", "Represent this sentence for searching relevant passages: "),
}


def prefixes_for(model: str) -> tuple[str, str]:
    name = model.split("/")[-1].split(":")[0]
    return next((value for key, value in PREFIXES.items() if name.startswith(key)), ("", ""))
