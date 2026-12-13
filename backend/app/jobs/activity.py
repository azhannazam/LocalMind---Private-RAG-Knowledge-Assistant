"""Lets background embedding step aside while someone waits for an answer (TSD 9.10)."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager


class ChatActivity:
    """Ingestion and chat share one CPU; chat goes first."""

    def __init__(self) -> None:
        self._running = 0

    @contextmanager
    def answering(self) -> Iterator[None]:
        self._running += 1
        try:
            yield
        finally:
            self._running -= 1

    async def wait_until_idle(self, at_most_seconds: float = 300) -> None:
        """Bounded, so a busy chat can slow ingestion down but never stop it."""
        waited = 0.0
        while self._running and waited < at_most_seconds:
            await asyncio.sleep(0.5)
            waited += 0.5
