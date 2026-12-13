"""`RUN_EVALUATION`: the harness of the `evaluation` folder, run beside the application."""

import asyncio
import importlib
import sys
from typing import Any

from app.clients.ollama import ModelNotFound, OllamaUnavailable, llm_error
from app.config import PROJECT_ROOT, Settings
from app.db import Database
from app.jobs.worker import RetryableJobError
from app.rag.llm import LanguageModel


def harness(module: str = "run_eval") -> Any:
    """The harness lives next to `backend` (TSD 14) and is not part of the installed package."""
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.append(str(PROJECT_ROOT))
    return importlib.import_module(f"evaluation.{module}")


class EvaluationHandler:
    """Finished questions are stored one by one, so a retry or a restart continues the run."""

    def __init__(
        self, db: Database, settings: Settings, llm: LanguageModel, slots: asyncio.Semaphore
    ) -> None:
        self.db = db
        self.settings = settings
        self.llm = llm
        self.slots = slots
        self.replacements: dict[str, Any] = {}  # an embedder or re-ranker other than the real one

    async def run(self, job_id: int, payload: dict[str, Any]) -> None:
        run_eval = harness()
        evaluator = run_eval.Evaluator(self.db, self.settings, self.llm, self.slots, **self.replacements)
        try:
            await evaluator.execute(payload["run_id"])
        except run_eval.AlreadyFinished:
            return
        except run_eval.EvaluationError as exc:
            run_eval.finish_run(self.db, payload["run_id"], str(exc))
        except (OllamaUnavailable, ModelNotFound) as exc:
            error = llm_error(exc)
            raise RetryableJobError(error.code, error.message) from exc

    def on_retry(self, payload: dict[str, Any], code: str, message: str) -> None:
        """The run stays RUNNING and continues with the next attempt."""

    def on_failed(self, payload: dict[str, Any], code: str, message: str) -> None:
        # The worker's own messages speak of a document.
        reason = f"The run stopped ({code})." if code in ("INTERNAL_ERROR", "INTERRUPTED") else message
        harness().finish_run(self.db, payload["run_id"], reason)
