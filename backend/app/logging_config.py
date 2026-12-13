"""Structured JSON logs. Document, question and answer text must never be passed to a logger."""

import json
import logging
import sys
from contextvars import ContextVar
from typing import Any

from app.timeutil import utcnow_iso

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_FIELDS = (
    "user_id", "document_id", "conversation_id", "message_id", "job_id", "job_type", "stage",
    "duration_ms", "method", "path", "status", "error_code", "count",
)  # fmt: skip


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": utcnow_iso(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if request_id := request_id_var.get():
            entry["request_id"] = request_id
        for field in _FIELDS:
            if (value := getattr(record, field, None)) is not None:
                entry[field] = value
        if record.exc_info and record.exc_info[0]:
            entry["exc_type"] = record.exc_info[0].__name__
            entry["trace"] = _safe_trace(record)
        return json.dumps(entry, ensure_ascii=False)


def _safe_trace(record: logging.LogRecord) -> list[str]:
    """Code locations only: exception messages can quote document or question text."""
    frames, tb = [], record.exc_info[2] if record.exc_info else None
    while tb is not None:
        frames.append(f"{tb.tb_frame.f_code.co_filename}:{tb.tb_lineno} {tb.tb_frame.f_code.co_name}")
        tb = tb.tb_next
    return frames[-12:]


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    for noisy in ("httpx", "httpcore", "pdfminer", "chromadb", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
