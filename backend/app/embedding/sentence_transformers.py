"""Alternative embedder running a Hugging Face model in-process (`pip install .[hf]`)."""

import asyncio
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from app.clients.ollama import ModelNotFound
from app.embedding.base import prefixes_for

INSTALL = 'pip install -e "backend[hf]"'


def download_command(model_name: str) -> str:
    return f"hf download {model_name if '/' in model_name else f'sentence-transformers/{model_name}'}"


def remedy(model_name: str) -> str | None:
    """The command that is still needed before the model can be used; None when it is ready."""
    if find_spec("sentence_transformers") is None:
        return INSTALL
    return None if is_downloaded(model_name) else download_command(model_name)


def is_downloaded(model_name: str) -> bool:
    """Whether the model is on this computer. Looks only at the disk."""
    if Path(model_name).is_dir():
        return True
    try:
        from huggingface_hub import try_to_load_from_cache

        # The library adds its own organisation to a name without one.
        names = [model_name] if "/" in model_name else [f"sentence-transformers/{model_name}", model_name]
        return any(isinstance(try_to_load_from_cache(name, "config.json"), str) for name in names)
    except (ImportError, ValueError):  # the optional packages are missing, or this is no Hugging Face name
        return False


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._model: Any = None
        self._dimension: int | None = None
        self._document_prefix, self._query_prefix = prefixes_for(model_name)

    @property
    def dimension(self) -> int | None:
        return self._dimension

    def _encode(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name, trust_remote_code=False)
            except ImportError as exc:
                raise ModelNotFound(self.model_name, INSTALL) from exc
            except OSError as exc:  # not on the disk while the network is off
                raise ModelNotFound(self.model_name, download_command(self.model_name)) from exc
        vectors: list[list[float]] = self._model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False
        ).tolist()
        self._dimension = len(vectors[0])
        return vectors

    async def probe(self) -> int:
        return len(await self.embed_query("probe"))

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self._encode, [self._document_prefix + text for text in texts])

    async def embed_query(self, text: str) -> list[float]:
        return (await asyncio.to_thread(self._encode, [self._query_prefix + text]))[0]
