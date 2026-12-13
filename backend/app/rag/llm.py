"""What the pipeline needs from a language model; `OllamaClient` provides it."""

from collections.abc import AsyncGenerator
from typing import Any, Protocol


class LanguageModel(Protocol):
    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        options: dict[str, Any],
        json_format: Any = None,
        outcome: dict[str, Any] | None = None,
    ) -> AsyncGenerator[str, None]:
        """Streams text. `outcome["done_reason"]` is set at the end: `length` means it was cut off."""
        ...
