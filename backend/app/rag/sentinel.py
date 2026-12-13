"""Keeps the model's `NOT_IN_DOCUMENTS` signal from ever reaching the client (TSD 9.7.2)."""

import re

SENTINEL = "NOT_IN_DOCUMENTS"
HOLD = 20
_PLAIN = re.sub(r"[^A-Z]", "", SENTINEL)


def starts_with_sentinel(text: str) -> bool:
    """Also recognises `not in documents`, `**NOT_IN_DOCUMENTS**` and similar spellings."""
    return re.sub(r"[^A-Z]", "", text.upper()).startswith(_PLAIN)


class SentinelFilter:
    """Feed tokens in, get text that is safe to show out."""

    def __init__(self) -> None:
        self._buffer = ""
        self._started = False
        self.abstained = False  # the answer began with the sentinel

    def push(self, token: str) -> str:
        self._buffer += token
        if not self._started:
            if starts_with_sentinel(self._buffer):
                self.abstained = True
                return ""
            if len(self._buffer.strip()) < HOLD:
                return ""
            self._started = True
        return self._release(final=False)

    def finish(self) -> str:
        if self.abstained or starts_with_sentinel(self._buffer):
            self.abstained = self.abstained or not self._started
            return ""
        return self._release(final=True)

    def _release(self, final: bool) -> str:
        self._buffer = self._buffer.replace(SENTINEL, "")
        keep = 0
        if not final:  # hold back an ending that may grow into the sentinel
            keep = next(
                (n for n in range(len(SENTINEL) - 1, 0, -1) if self._buffer.endswith(SENTINEL[:n])), 0
            )
        cut = len(self._buffer) - keep
        ready, self._buffer = self._buffer[:cut], self._buffer[cut:]
        return ready
