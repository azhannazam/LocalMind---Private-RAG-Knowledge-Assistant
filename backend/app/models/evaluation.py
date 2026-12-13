from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_name: Mapped[str]
    dataset_version: Mapped[str]
    llm_model: Mapped[str]
    embedding_model: Mapped[str]
    judge_model: Mapped[str | None]
    chunking_version: Mapped[str]
    prompt_version: Mapped[str]
    retrieval_config_json: Mapped[str]  # name, mode, all settings and what else is needed to repeat it
    git_commit: Mapped[str | None]
    status: Mapped[str]
    metrics_json: Mapped[str | None]
    started_at: Mapped[str]
    finished_at: Mapped[str | None]


class EvalItem(Base):
    __tablename__ = "eval_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    eval_run_id: Mapped[int] = mapped_column(ForeignKey("eval_runs.id", ondelete="CASCADE"))
    question_key: Mapped[str]
    category: Mapped[str]
    question: Mapped[str]
    answer: Mapped[str | None]
    abstained: Mapped[bool]
    retrieved_json: Mapped[str | None]
    gold_json: Mapped[str | None]
    scores_json: Mapped[str]
