"""Runtime settings (TSD 6.6): defaults, overridden by rows in the `settings` table."""

import json
import logging
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import Database
from app.ingestion.chunker import ChunkingConfig
from app.models import Setting
from app.services import audit
from app.timeutil import utcnow_iso

log = logging.getLogger(__name__)

ModelName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$"),
]


class RuntimeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    chunk_target_tokens: int = Field(default=400, ge=50, le=1000)
    chunk_max_tokens: int = Field(default=512, ge=100, le=1200)
    chunk_overlap_tokens: int = Field(default=60, ge=0, le=300)
    sheet_rows_per_chunk: int = Field(default=20, ge=1, le=200)
    retrieval_vector_k: int = Field(default=20, ge=1, le=100)
    retrieval_keyword_k: int = Field(default=20, ge=0, le=100)
    rrf_k: int = Field(default=60, ge=1, le=1000)
    rerank_enabled: bool = False
    context_top_k: int = Field(default=6, ge=1, le=20)
    context_token_budget: int = Field(default=3000, ge=300, le=12_000)
    # Calibrated for nomic-embed-text, which scores unrelated text around 0.5 (docs/technical-design.md D21).
    min_vector_similarity: float = Field(default=0.58, ge=0, le=1)
    answer_prompt: Literal["answer_v3", "answer_v4", "answer_v5"] = "answer_v5"
    history_turns: int = Field(default=4, ge=0, le=10)
    # Calibrated like the gate above: at 0.45 even an unrelated sentence counts as supported (D22).
    support_threshold: float = Field(default=0.80, ge=0, le=1)
    max_upload_mb: int = Field(default=50, ge=1, le=2048)
    scrub_titles_on_delete: bool = False
    llm_model: ModelName = "qwen2.5:7b"
    embedding_model: ModelName = "nomic-embed-text"

    @model_validator(mode="after")
    def _consistent(self) -> "RuntimeConfig":
        if self.chunk_target_tokens > self.chunk_max_tokens:
            raise ValueError("The target size must not be larger than the largest size.")
        if self.chunk_overlap_tokens >= self.chunk_target_tokens:
            raise ValueError("The overlap must be smaller than the target size.")
        return self

    @property
    def chunking(self) -> ChunkingConfig:
        return ChunkingConfig(
            self.chunk_target_tokens,
            self.chunk_max_tokens,
            self.chunk_overlap_tokens,
            self.sheet_rows_per_chunk,
        )


class SettingsService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self._environment = {
            "llm_model": settings.llm_model,
            "embedding_model": settings.embedding_model,
            "rerank_enabled": settings.rerank_enabled,
            "max_upload_mb": settings.max_upload_mb,
            "scrub_titles_on_delete": settings.scrub_titles_on_delete,
        }

    def get(self) -> RuntimeConfig:
        with self.db.read() as session:
            return self._stored(session)

    def _stored(self, session: Session) -> RuntimeConfig:
        rows = session.scalars(select(Setting).order_by(Setting.key))
        stored = {row.key: json.loads(row.value_json) for row in rows}
        known = {key: value for key, value in stored.items() if key in RuntimeConfig.model_fields}
        try:
            return RuntimeConfig(**{**self._environment, **known})
        except ValidationError:
            # Edited by hand or written by another version. One bad row must not stop the application.
            log.exception("stored settings do not fit together; some are ignored")
        config = self.defaults()
        for key, value in known.items():
            try:
                config = RuntimeConfig(**{**config.model_dump(), key: value})
            except ValidationError:
                continue
        return config

    def defaults(self) -> RuntimeConfig:
        """What applies without any change made in the application."""
        return RuntimeConfig(**self._environment)

    def update(self, actor_id: int, changes: dict[str, Any]) -> RuntimeConfig:
        """Raises pydantic's `ValidationError`; nothing is stored then."""
        now = utcnow_iso()
        with self.db.write() as session:
            # Read under the write lock: two changes that are fine alone may not fit together.
            current = self._stored(session).model_dump()
            config = RuntimeConfig.model_validate({**current, **changes}, strict=True)
            for key in changes:
                value = json.dumps(getattr(config, key))
                session.merge(Setting(key=key, value_json=value, updated_by=actor_id, updated_at=now))
            audit.record(
                session, "SETTINGS_UPDATED", "settings", actor_id=actor_id, detail={"keys": sorted(changes)}
            )
        return config
