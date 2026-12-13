"""Process configuration, read once from the environment / `.env`."""

import os
import secrets
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore", env_ignore_empty=True)

    data_dir: Path = Path("./data")
    log_level: str = "INFO"

    ollama_base_url: str = "http://localhost:11434"
    llm_model: str = "qwen2.5:7b"
    embedding_provider: Literal["ollama", "sentence_transformers"] = "ollama"
    embedding_model: str = "nomic-embed-text"
    rerank_enabled: bool = False
    rerank_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    llm_timeout_seconds: float = 600
    llm_max_concurrency: int = Field(default=1, ge=1, le=8)

    ocr_enabled: bool = False
    max_upload_mb: int = Field(default=50, ge=1, le=2048)
    max_upload_files: int = 20
    max_pdf_pages: int = 1000
    max_sheet_cells: int = 200_000

    hf_hub_offline: bool = True
    transformers_offline: bool = True
    session_secret: str = ""
    session_idle_hours: int = 12
    scrub_titles_on_delete: bool = False

    @field_validator("data_dir")
    @classmethod
    def _absolute(cls, value: Path) -> Path:
        return value if value.is_absolute() else (PROJECT_ROOT / value).resolve()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def chroma_path(self) -> Path:
        return self.data_dir / "chroma"

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    def prepare(self) -> None:
        """Create the data directories and apply the privacy switches third-party libraries read."""
        for path in (self.data_dir, self.files_dir, self.tmp_dir, self.chroma_path):
            path.mkdir(parents=True, exist_ok=True)
        os.environ["ANONYMIZED_TELEMETRY"] = "False"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        os.environ["HF_HUB_OFFLINE"] = "1" if self.hf_hub_offline else "0"
        os.environ["TRANSFORMERS_OFFLINE"] = "1" if self.transformers_offline else "0"

    def load_session_secret(self) -> str:
        if self.session_secret:
            return self.session_secret
        path = self.data_dir / "secret.key"
        try:
            with path.open("x", encoding="ascii") as handle:
                handle.write(secrets.token_hex(32))
            path.chmod(0o600)
        except FileExistsError:
            pass
        return path.read_text(encoding="ascii").strip()
