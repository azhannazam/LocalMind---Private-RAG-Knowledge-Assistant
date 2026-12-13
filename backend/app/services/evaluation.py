"""Starts evaluation runs and reads their stored results. Nothing here computes or invents a score."""

import json
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT
from app.db import Database
from app.errors import AppError, not_found
from app.jobs.evaluation import harness
from app.jobs.queue import enqueue
from app.models import EvalItem, EvalRun, Job
from app.schemas.admin import (
    EvalItemOut,
    EvalRunDetail,
    EvalRunList,
    EvalRunOut,
    EvaluationIn,
    JudgeValidation,
)
from app.services import audit
from app.services.settings import SettingsService
from app.services.users import CurrentUser
from app.timeutil import utcnow_iso

LABELS = PROJECT_ROOT / "evaluation" / "human_labels.jsonl"
MAX_ATTEMPTS = 10  # a run takes hours; restarts of the computer must not end it
SILENT_SECONDS = 3600


class EvaluationService:
    def __init__(self, db: Database, runtime: SettingsService) -> None:
        self.db = db
        self.runtime = runtime

    def start(self, actor: CurrentUser, data: EvaluationIn) -> EvalRunOut:
        try:
            run_eval = harness()
        except ImportError as exc:
            message = "The evaluation folder is not part of this installation."
            raise AppError(503, "EVALUATION_UNAVAILABLE", message) from exc
        with self.db.read() as session:
            running = session.scalars(select(EvalRun).where(EvalRun.status == "RUNNING")).all()
            if self._job_active(session) or any(_status(run, False) == "RUNNING" for run in running):
                raise AppError(409, "EVALUATION_RUNNING", "An evaluation is already running.")
        try:
            spec = run_eval.RunSpec(data.name, data.mode, data.overrides)
            run_id = run_eval.create_run(self.db, self.runtime.get(), spec)
        except ValidationError as exc:
            raise invalid_settings(exc) from exc
        with self.db.write() as session:
            enqueue(session, "RUN_EVALUATION", {"run_id": run_id}, MAX_ATTEMPTS)
            detail = {"mode": data.mode}
            audit.record(session, "EVALUATION_STARTED", "eval_run", run_id, actor_id=actor.id, detail=detail)
        return self.get(run_id)

    def list_all(self) -> EvalRunList:
        with self.db.read() as session:
            active = self._job_active(session)
            counts = session.execute(
                select(EvalItem.eval_run_id, func.count()).group_by(EvalItem.eval_run_id)
            )
            done = {run_id: count for run_id, count in counts}
            runs = session.scalars(select(EvalRun).order_by(EvalRun.id.desc())).all()
        return EvalRunList(
            runs=[EvalRunOut(**_fields(run, done.get(run.id, 0), active)) for run in runs],
            judge_validation=_validation(),
        )

    def get(self, run_id: int) -> EvalRunDetail:
        with self.db.read() as session:
            run = session.get(EvalRun, run_id)
            if run is None:
                raise not_found()
            active = self._job_active(session)
            items = session.scalars(
                select(EvalItem).where(EvalItem.eval_run_id == run_id).order_by(EvalItem.id)
            ).all()
        return EvalRunDetail(
            **_fields(run, len(items), active),
            items=[
                EvalItemOut(
                    question_key=item.question_key,
                    category=item.category,
                    question=item.question,
                    answer=item.answer,
                    abstained=bool(item.abstained),
                    retrieved=json.loads(item.retrieved_json) if item.retrieved_json else None,
                    gold=json.loads(item.gold_json) if item.gold_json else None,
                    scores=json.loads(item.scores_json),
                )
                for item in items
            ],
        )

    @staticmethod
    def _job_active(session: Session) -> bool:
        active = select(Job.id).where(Job.job_type == "RUN_EVALUATION", Job.status.in_(("QUEUED", "RUNNING")))
        return session.scalar(active.limit(1)) is not None


def _validation() -> JudgeValidation:
    """How often the judge model agrees with a person (TSD 13.6)."""
    lines = LABELS.read_text(encoding="utf-8").splitlines() if LABELS.is_file() else []
    labels = [label for line in lines if line.strip() and (label := json.loads(line))["person"] is not None]
    if not labels:
        return JudgeValidation(labels=0, accuracy=None, accuracy_whole_run=None, kappa=None, labelled_by=[])
    result = harness("metrics").agreement(
        [(label["judge"], label["person"]) for label in labels], [label["weight"] for label in labels]
    )
    return JudgeValidation(
        **result,
        labelled_by=sorted({label["labelled_by"] for label in labels}),
        run=labels[0]["run"],  # `draw` takes all of them from one run
        judge_model=labels[0]["judge_model"],
    )


def invalid_settings(exc: ValidationError) -> AppError:
    if not exc.errors()[0]["loc"]:  # about several settings at once
        return AppError(400, "VALIDATION_ERROR", exc.errors()[0]["msg"].removeprefix("Value error, "))
    details = [
        {"field": ".".join(map(str, e["loc"])), "message": e["msg"].removeprefix("Value error, ")}
        for e in exc.errors()
    ]
    first = details[0]
    return AppError(400, "VALIDATION_ERROR", f"{first['field']}: {first['message']}", details)


def _status(run: EvalRun, job_active: bool) -> str:
    """A run started from the command line whose process was killed stays RUNNING in the table."""
    if run.status != "RUNNING" or job_active:
        return run.status
    seen = json.loads(run.metrics_json or "{}").get("last_activity", run.started_at)
    return "RUNNING" if seen > utcnow_iso(-SILENT_SECONDS) else "FAILED"


def _fields(run: EvalRun, done: int, job_active: bool) -> dict[str, Any]:
    described = json.loads(run.retrieval_config_json)
    metrics = json.loads(run.metrics_json) if run.metrics_json else {}
    status = _status(run, job_active)
    copied = ("name", "mode", "partial", "judge_prompt", "code_version", "hardware", "settings", "overrides")
    columns = (
        *("id", "dataset_version", "llm_model", "embedding_model", "judge_model", "prompt_version"),
        *("chunking_version", "git_commit", "started_at", "finished_at"),
    )
    return {
        **{name: described[name] for name in copied},
        **{name: getattr(run, name) for name in columns},
        "dataset": run.dataset_name,
        "status": status,
        "question_count": described["question_count"],
        "done": done,
        "metrics": metrics if status == "SUCCEEDED" else None,
        "error": metrics.get("error", "The run was interrupted.") if status == "FAILED" else None,
    }
