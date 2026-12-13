from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import Input, Title
from app.services.settings import RuntimeConfig


class SettingsOut(BaseModel):
    settings: RuntimeConfig
    defaults: RuntimeConfig
    installed_models: list[str]  # empty when Ollama does not answer


# --- index ---


class IndexJob(BaseModel):
    status: str
    progress: float
    error_code: str | None


class RepairOut(BaseModel):
    orphan_vectors: int
    missing_vectors: int
    documents: int
    checked_at: str


class AttentionDocument(BaseModel):
    """No title: an administrator has no more right to read documents than anyone else (FR-AU-3)."""

    id: int
    owner: str
    file_type: str
    status: str
    error_code: str | None
    missing_vectors: int


class IndexStatus(BaseModel):
    state: Literal["OK", "INCONSISTENT", "REINDEX_REQUIRED", "REINDEXING"]
    embedding_model: str
    configured_embedding_model: str
    dimension: int | None
    chunking_version: str
    chunks: int
    vectors: int
    orphan_vectors: int
    missing_vectors: int
    consistent: bool
    checked_at: str
    repairs_waiting: int
    last_repair: RepairOut | None
    job: IndexJob | None
    documents_by_status: dict[str, int]
    attention: list[AttentionDocument]


class ReindexIn(Input):
    rechunk: bool = Field(default=False, strict=True)


# --- audit log ---


class AuditOut(BaseModel):
    id: int
    occurred_at: str
    actor: str | None
    action: str
    entity_type: str
    entity_id: int | None
    detail: dict[str, Any] | None


class AuditCheck(BaseModel):
    entries: int
    intact: bool


# --- evaluation ---


class EvaluationIn(Input):
    name: Title
    mode: Literal["full", "retrieval"] = "full"
    overrides: dict[str, Any] = Field(default_factory=dict, max_length=30)


class EvalRunOut(BaseModel):
    id: int
    name: str
    mode: str
    status: str
    partial: bool
    dataset: str
    dataset_version: str
    llm_model: str
    embedding_model: str
    judge_model: str | None
    prompt_version: str
    judge_prompt: str | None
    chunking_version: str
    git_commit: str | None
    code_version: str | None
    hardware: str | None
    settings: dict[str, Any]
    overrides: dict[str, Any]
    question_count: int
    done: int
    metrics: dict[str, Any] | None
    error: str | None
    started_at: str
    finished_at: str | None


class JudgeValidation(BaseModel):
    labels: int
    accuracy: float | None
    accuracy_whole_run: float | None
    kappa: float | None
    labelled_by: list[str]
    run: str | None = None
    judge_model: str | None = None
    judge_supported_person_not: int = 0
    person_supported_judge_not: int = 0


class EvalRunList(BaseModel):
    runs: list[EvalRunOut]
    judge_validation: JudgeValidation


class EvalItemOut(BaseModel):
    question_key: str
    category: str
    question: str
    answer: str | None
    abstained: bool
    retrieved: dict[str, Any] | None
    gold: dict[str, Any] | None
    scores: dict[str, Any]


class EvalRunDetail(EvalRunOut):
    items: list[EvalItemOut]
