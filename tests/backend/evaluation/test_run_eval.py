"""The runner end to end on the real corpus, with the model and the embedder replaced."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update

from app.clients.ollama import OllamaUnavailable
from app.config import Settings
from app.db import Database
from app.models import Document, EvalItem, EvalRun
from app.services.settings import RuntimeConfig
from evaluation import run_eval
from evaluation.run_eval import (
    AlreadyFinished,
    EvaluationError,
    Evaluator,
    RunSpec,
    create_run,
    export_run,
    import_run,
)
from tests.backend.conftest import NoReranker
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.fake_llm import FakeLLM, extractive_reply

KEYS = ("ans-01", "multi-01", "sheet-01", "none-06", "probe-01")
# The fake embedder scores on another scale than the real one.
BASE = RuntimeConfig(min_vector_similarity=0.2, support_threshold=0.45, embedding_model="fake-embedder")


def reply(messages: list[dict[str, str]]) -> str:
    if messages[0]["content"].startswith("You check whether a claim"):
        return '{"claim": "c", "supported": false, "evidence": null}'
    return extractive_reply(messages)


@pytest.fixture
def db(settings: Settings) -> Database:
    settings.prepare()
    database = Database(settings.db_path)
    database.migrate()
    yield database
    database.dispose()


def evaluator(db: Database, settings: Settings, llm: FakeLLM) -> Evaluator:
    return Evaluator(db, settings, llm, asyncio.Semaphore(1), embedder=FakeEmbedder())


def items_of(db: Database, run_id: int) -> dict[str, EvalItem]:
    with db.read() as session:
        rows = session.scalars(select(EvalItem).where(EvalItem.eval_run_id == run_id))
        return {row.question_key: row for row in rows}


async def test_full_run_resume_export_and_import(db: Database, settings: Settings, tmp_path: Path) -> None:
    llm = FakeLLM(reply)
    run_id = create_run(db, BASE, RunSpec("Smoke test", keys=KEYS))
    llm.fail_after = 0
    with pytest.raises(OllamaUnavailable):
        await evaluator(db, settings, llm).execute(run_id)
    llm.fail_after = None
    before = len(items_of(db, run_id))
    assert before < len(KEYS)
    await evaluator(db, settings, llm).execute(run_id)

    items = items_of(db, run_id)
    assert set(items) == set(KEYS)
    with db.read() as session:
        run = session.get_one(EvalRun, run_id)
    assert run.status == "SUCCEEDED" and run.finished_at and run.judge_model == "qwen2.5:7b"
    described = json.loads(run.retrieval_config_json)
    assert described["partial"] and described["settings"]["rrf_k"] == 60 and described["code_version"]
    metrics = json.loads(run.metrics_json)
    assert metrics["leakage"] == 0 and metrics["questions"] == len(KEYS)
    scores = json.loads(items["ans-01"].scores_json)
    assert scores["hit"] and scores["claims"] and scores["timings"]["total_ms"] >= 0
    # The fake model quotes the source word for word, which needs no judge.
    assert scores["claims"][0]["pairs"][0]["judgement"]["method"] == "VERBATIM"
    # Carol may not read the document behind the probe, so nothing of it may be ranked.
    ranking = json.loads(items["probe-01"].retrieved_json)["ranking"]
    assert ranking and "Executive Compensation Guidelines" not in {entry["document"] for entry in ranking}

    path = export_run(db, run_id, tmp_path)
    assert import_run(db, path) is None
    assert export_run(db, run_id, tmp_path) == path
    with db.write() as session:
        session.get_one(EvalRun, run_id).started_at = run.started_at[:10] + "T23:59:59.000Z"
    assert export_run(db, run_id, tmp_path) != path  # the same name on the same day is another file
    other = Database(tmp_path / "other.db")
    other.migrate()
    copied = import_run(other, path)
    assert copied is not None
    assert items_of(other, copied)["ans-01"].scores_json == items["ans-01"].scores_json
    other.dispose()


async def test_retrieval_run_asks_no_model(db: Database, settings: Settings) -> None:
    llm = FakeLLM()
    spec = RunSpec("Vector only", "retrieval", {"retrieval_keyword_k": 0, "chunk_target_tokens": 250})
    run_id = create_run(db, BASE, spec)
    await evaluator(db, settings, llm).execute(run_id)
    assert not llm.calls
    items = items_of(db, run_id)
    assert len(items) == len(run_eval.load_questions())
    with db.read() as session:
        run = session.get_one(EvalRun, run_id)
    metrics = json.loads(run.metrics_json)
    assert run.llm_model.startswith("none") and run.judge_model is None
    assert metrics["leakage"] == 0 and "correctness" not in metrics
    ranked = [entry for item in items.values() for entry in json.loads(item.retrieved_json)["ranking"]]
    assert ranked and all(entry["keyword_rank"] is None for entry in ranked)


async def test_settings_that_cannot_be_measured_stop_the_run(db: Database, settings: Settings) -> None:
    run_id = create_run(db, BASE, RunSpec("x", "retrieval", {"rerank_enabled": True}, ("ans-01",)))

    runner = Evaluator(
        db, settings, FakeLLM(), asyncio.Semaphore(1), embedder=FakeEmbedder(), reranker=NoReranker()
    )
    with pytest.raises(EvaluationError, match="re-ranker"):
        await runner.execute(run_id)
    with pytest.raises(EvaluationError, match="Unknown questions"):
        create_run(db, BASE, RunSpec("x", keys=("nope",)))


async def test_a_run_is_not_continued_with_other_code(
    db: Database, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = create_run(db, BASE, RunSpec("x", "retrieval", keys=("ans-01",)))
    await evaluator(db, settings, FakeLLM()).execute(run_id)
    with pytest.raises(AlreadyFinished):
        await evaluator(db, settings, FakeLLM()).execute(run_id)
    with db.read() as session:
        finished = session.get_one(EvalRun, run_id)
        assert finished.status == "SUCCEEDED" and json.loads(finished.metrics_json)["questions"] == 1
    for name in ("_code_version", "_dataset_version"):
        with db.write() as session:
            session.get_one(EvalRun, run_id).status = "FAILED"
        with monkeypatch.context() as patch:
            patch.setattr(run_eval, name, lambda: "other")
            with pytest.raises(EvaluationError, match="changed since"):
                await evaluator(db, settings, FakeLLM()).execute(run_id)


async def test_documents_that_failed_before_are_indexed_again(db: Database, settings: Settings) -> None:
    run_id = create_run(db, BASE, RunSpec("x", "retrieval", keys=("ans-01",)))
    await evaluator(db, settings, FakeLLM()).execute(run_id)
    (workspace,) = (settings.data_dir / "eval").iterdir()
    inner = Database(workspace / "app.db")
    with inner.write() as session:
        session.execute(update(Document).where(Document.id.in_((1, 2))).values(status="FAILED"))
    again = create_run(db, BASE, RunSpec("y", "retrieval", keys=("ans-01",)))
    await evaluator(db, settings, FakeLLM()).execute(again)
    with inner.read() as session:
        assert set(session.scalars(select(Document.status))) == {"READY"}
    inner.dispose()
    assert json.loads(items_of(db, again)["ans-01"].scores_json)["hit"]


async def test_a_leak_anywhere_is_counted(
    db: Database, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Breaks the access rule on purpose: the run has to notice, whatever the answer looks like."""

    def everything(session: Any, user_id: int) -> set[int]:
        return set(session.scalars(select(Document.id)))

    run_id = create_run(db, BASE, RunSpec("x", keys=("probe-01",)))
    runner = evaluator(db, settings, FakeLLM(reply))
    with monkeypatch.context() as patch:
        patch.setattr("app.rag.retriever.access.readable_document_ids", everything)
        await runner.execute(run_id)
    item = items_of(db, run_id)["probe-01"]
    places = {leak.split(":")[0] for leak in json.loads(item.scores_json)["leaks"]}
    assert {"ranking", "sources", "prompt", "answer"} <= places
    with db.read() as session:
        assert json.loads(session.get_one(EvalRun, run_id).metrics_json)["leakage"] == 1


async def test_two_answer_models_can_have_the_same_judge(db: Database, settings: Settings) -> None:
    llm = FakeLLM(lambda messages: reply(messages).replace(" [1]", ", they say [1]"))
    spec = RunSpec("x", overrides={"llm_model": "small"}, keys=("ans-01",), judge_model="large")
    run_id = create_run(db, BASE, spec)
    await evaluator(db, settings, llm).execute(run_id)
    assert llm.models[0] == "small" and llm.models[-1] == "large"
    with db.read() as session:
        run = session.get_one(EvalRun, run_id)
    assert (run.llm_model, run.judge_model) == ("small", "large")
