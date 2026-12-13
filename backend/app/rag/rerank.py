"""Optional cross-encoder re-ranking (TSD 9.5), off by default. Runs in-process."""

import asyncio
import logging
import math
from typing import Any, Protocol

log = logging.getLogger(__name__)


class Reranker(Protocol):
    async def score(self, question: str, texts: list[str]) -> list[float] | None:
        """Relevance per text, or None when the model is not available."""


class CrossEncoderReranker:
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._model: Any = None
        self._failed = False

    def _score(self, question: str, texts: list[str]) -> list[float]:
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self.model_name)
        raw = self._model.predict([(question, text) for text in texts], show_progress_bar=False)
        return [float(value) for value in raw]

    async def score(self, question: str, texts: list[str]) -> list[float] | None:
        if self._failed:
            return None
        try:
            scores = await asyncio.to_thread(self._score, question, texts)
        except (ImportError, OSError) as exc:  # package missing, or model not downloaded while offline
            self._failed = True
            log.warning(
                "re-ranker not available, using fused ranking", extra={"error_code": type(exc).__name__}
            )
            return None
        return scores if all(math.isfinite(s) for s in scores) else None
