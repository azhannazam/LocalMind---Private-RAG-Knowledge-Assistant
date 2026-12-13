"""Settings, audit log and evaluation endpoints."""

import asyncio
import json

import pytest
from sqlalchemy import text

from app.clients.ollama import OllamaUnavailable
from app.jobs.worker import RetryableJobError
from app.models import EvalRun
from tests.backend.conftest import NoReranker
from tests.fakes.fake_embedder import FakeEmbedder

ENDPOINTS = [
    ("GET", "/settings"),
    ("PUT", "/settings"),
    ("GET", "/admin/index/status"),
    ("POST", "/admin/index/reconcile"),
    ("POST", "/admin/index/reindex"),
    ("GET", "/audit"),
    ("GET", "/audit/check"),
    ("GET", "/evaluation/runs"),
    ("POST", "/evaluation/runs"),
    ("GET", "/evaluation/runs/1"),
]


@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
def test_only_administrators(h, method, path):
    body = {} if method == "PUT" else {"name": "x"} if path == "/evaluation/runs" else None
    body = body if method != "GET" else None
    h.user("admin")
    for client, code in ((h.anonymous(), 401), (h.user("alice"), 403)):
        assert client.request(method, f"/api/v1{path}", json=body).status_code == code


def test_settings_are_checked_stored_and_audited(h):
    admin = h.user("admin")
    before = admin.get("/api/v1/settings").json()
    assert before["settings"]["context_top_k"] == 6
    changed = admin.put("/api/v1/settings", json={"context_top_k": 4, "rerank_enabled": False}).json()
    assert changed["settings"]["context_top_k"] == 4 and changed["defaults"]["context_top_k"] == 6
    bad = [
        {"context_top_k": 0},
        {"context_top_k": "5"},
        {"context_top_k": True},
        {"chunk_target_tokens": 600},  # above chunk_max_tokens
        {"answer_prompt": "../secret"},
        {"unknown": 1},
        {"llm_model": ""},
        {"llm_model": "   "},
        {"llm_model": "a\nb"},
        {"support_threshold": None},
    ]
    for body in bad:
        response = admin.put("/api/v1/settings", json=body)
        assert response.status_code == 400, body
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert admin.get("/api/v1/settings").json()["settings"] == changed["settings"]
    entries = admin.get("/api/v1/audit", params={"action": "SETTINGS_UPDATED"}).json()
    assert entries["total"] == 1 and entries["items"][0]["detail"] == {
        "keys": ["context_top_k", "rerank_enabled"]
    }


def test_the_upload_limit_follows_the_setting(h):
    h.user("admin").put("/api/v1/settings", json={"max_upload_mb": 1})
    big = [("files", ("a.txt", b"word " * 300_000))]
    response = h.user("alice").post("/api/v1/documents", files=big, data={"visibility": "PRIVATE"})
    assert response.json()["error"]["details"][0]["code"] == "FILE_TOO_LARGE"
    h.user("admin").put("/api/v1/settings", json={"max_upload_mb": 60})
    assert (
        h.user("alice").post("/api/v1/documents", files=big, data={"visibility": "PRIVATE"}).status_code
        == 202
    )


def test_audit_log_names_people_but_no_content(h):
    secret = "The merger with Larchmere closes in spring and nobody may know about it yet."
    document = h.upload("alice", "merger plan.txt", secret.encode())
    h.drain()
    h.ask("alice", "When does the merger with Larchmere close?")
    h.user("alice").delete(f"/api/v1/documents/{document}")
    admin = h.user("admin")
    page = admin.get("/api/v1/audit", params={"page_size": 100}).json()
    actions = [entry["action"] for entry in page["items"]]
    assert {"DOCUMENT_UPLOADED", "DOCUMENT_DELETED", "QUERY_ASKED", "LOGIN", "USER_CREATED"} <= set(actions)
    assert page["items"][0]["id"] > page["items"][-1]["id"]
    assert "archmere" not in json.dumps(page) and "merger" not in json.dumps(page)
    mine = admin.get("/api/v1/audit", params={"actor_id": h.user_id("alice")}).json()
    assert {entry["actor"] for entry in mine["items"]} == {"Alice"}
    assert len(admin.get("/api/v1/audit", params={"page_size": 2, "page": 2}).json()["items"]) == 2


def test_a_changed_audit_entry_is_noticed(h):
    admin = h.user("admin")
    h.user("alice")
    assert admin.get("/api/v1/audit/check").json()["intact"] is True
    with h.container.db.write() as session:
        session.execute(text("DROP TRIGGER audit_log_no_update"))
        session.execute(text("UPDATE audit_log SET action = 'LOGOUT' WHERE id = 2"))
    assert admin.get("/api/v1/audit/check").json()["intact"] is False


# --- evaluation ----------------------------------------------------------------------------


def test_evaluation_run_from_start_to_result(h):
    h.container.worker.handlers["RUN_EVALUATION"].replacements.update(
        embedder=FakeEmbedder(), reranker=NoReranker()
    )
    admin = h.user("admin")
    assert admin.get("/api/v1/evaluation/runs").json()["runs"] == []
    body = {"name": "Vector only", "mode": "retrieval", "overrides": {"retrieval_keyword_k": 0}}
    started = admin.post("/api/v1/evaluation/runs", json=body)
    assert started.status_code == 202, started.text
    run = started.json()
    assert run["status"] == "RUNNING" and run["done"] == 0 and run["metrics"] is None
    second = admin.post("/api/v1/evaluation/runs", json=body)
    assert second.status_code == 409 and second.json()["error"]["code"] == "EVALUATION_RUNNING"
    h.drain()
    (listed,) = admin.get("/api/v1/evaluation/runs").json()["runs"]
    assert listed["status"] == "SUCCEEDED" and listed["done"] == listed["question_count"] >= 80
    assert listed["metrics"]["leakage"] == 0 and listed["overrides"] == {"retrieval_keyword_k": 0}
    detail = admin.get(f"/api/v1/evaluation/runs/{run['id']}").json()
    assert len(detail["items"]) == listed["question_count"]
    assert detail["items"][0]["retrieved"]["ranking"] and detail["items"][0]["gold"]["sources"]
    assert admin.get("/api/v1/evaluation/runs/99").status_code == 404
    # The corpus of the evaluation never reaches the library of the application.
    assert admin.get("/api/v1/documents").json()["total"] == 0
    assert admin.get("/api/v1/audit", params={"action": "EVALUATION_STARTED"}).json()["total"] == 1


def test_evaluation_input_is_checked(h):
    admin = h.user("admin")
    for body in ({"name": " "}, {"name": "x", "mode": "fast"}, {"name": "x", "overrides": {"nope": 1}}):
        assert admin.post("/api/v1/evaluation/runs", json=body).status_code in (400, 422), body
    assert admin.get("/api/v1/evaluation/runs").json()["runs"] == []


def test_a_run_that_cannot_work_says_why(h):
    h.container.worker.handlers["RUN_EVALUATION"].replacements.update(
        embedder=FakeEmbedder(), reranker=NoReranker()
    )
    admin = h.user("admin")
    body = {"name": "Re-ranker", "mode": "retrieval", "overrides": {"rerank_enabled": True}}
    admin.post("/api/v1/evaluation/runs", json=body)
    h.drain()
    (run,) = admin.get("/api/v1/evaluation/runs").json()["runs"]
    assert run["status"] == "FAILED" and "re-ranker" in run["error"] and run["metrics"] is None


def test_a_run_waits_for_a_model_that_stops_answering(h, monkeypatch):
    embedder = FakeEmbedder()

    async def gone(_: str) -> list[float]:
        raise OllamaUnavailable

    monkeypatch.setattr(embedder, "embed_query", gone)  # after the documents were indexed
    evaluation = h.container.worker.handlers["RUN_EVALUATION"]
    evaluation.replacements.update(embedder=embedder, reranker=NoReranker())
    admin = h.user("admin")
    admin.post("/api/v1/evaluation/runs", json={"name": "x", "mode": "retrieval"})
    with h.container.db.read() as session:
        job_id, payload = session.execute(text("SELECT id, payload_json FROM jobs")).one()
    with pytest.raises(RetryableJobError):
        asyncio.run(evaluation.run(job_id, json.loads(payload)))
    (run,) = admin.get("/api/v1/evaluation/runs").json()["runs"]
    assert run["status"] == "RUNNING" and run["error"] is None


def test_the_note_on_the_judge_names_its_run(h):
    """The published labels, as the evaluation page shows them."""
    note = h.user("admin").get("/api/v1/evaluation/runs").json()["judge_validation"]
    assert note["labels"] == 40 and note["labelled_by"]
    assert note["run"] and note["judge_model"]


def test_a_killed_run_is_not_shown_as_running_forever(h):
    admin = h.user("admin")
    evaluation = h.container.worker.handlers["RUN_EVALUATION"]
    evaluation.replacements.update(embedder=FakeEmbedder(), reranker=NoReranker())
    admin.post("/api/v1/evaluation/runs", json={"name": "x", "mode": "retrieval"})
    with h.container.db.write() as session:
        session.execute(text("DELETE FROM jobs"))
    (run,) = admin.get("/api/v1/evaluation/runs").json()["runs"]
    assert run["status"] == "RUNNING"  # perhaps started from the command line a moment ago
    with h.container.db.write() as session:
        session.execute(text("UPDATE eval_runs SET started_at = '2020-01-01T00:00:00.000Z'"))
    (run,) = admin.get("/api/v1/evaluation/runs").json()["runs"]
    assert run["status"] == "FAILED" and run["error"]


def test_an_exhausted_run_is_closed(h):
    admin = h.user("admin")
    run_id = admin.post("/api/v1/evaluation/runs", json={"name": "x"}).json()["id"]
    handler = h.container.worker.handlers["RUN_EVALUATION"]
    handler.on_failed({"run_id": run_id}, "LLM_UNAVAILABLE", "The local AI model is not reachable.")
    with h.container.db.read() as session:
        run = session.get_one(EvalRun, run_id)
    assert run.status == "FAILED" and "not reachable" in run.metrics_json


def test_two_changes_at_once_cannot_contradict_each_other(h, monkeypatch):
    """The second administrator saves between the reading and the writing of the first."""
    admin, runtime = h.user("admin"), h.container.runtime
    write = h.container.db.write
    responses = []

    def interrupted():
        monkeypatch.setattr(h.container.db, "write", write)
        responses.append(admin.put("/api/v1/settings", json={"chunk_max_tokens": 450}))
        return write()

    monkeypatch.setattr(h.container.db, "write", interrupted)
    responses.append(admin.put("/api/v1/settings", json={"chunk_target_tokens": 500}))
    assert [response.status_code for response in responses] == [200, 400]
    assert responses[1].json()["error"]["message"] == (
        "The target size must not be larger than the largest size."
    )
    assert (runtime.get().chunk_target_tokens, runtime.get().chunk_max_tokens) == (400, 450)


def test_contradicting_rows_do_not_stop_the_application(h):
    rows = {"chunk_target_tokens": "500", "chunk_max_tokens": "450", "context_top_k": "3", "rrf_k": '"x"'}
    with h.container.db.write() as session:
        for key, value in rows.items():
            session.execute(
                text("INSERT INTO settings (key, value_json, updated_at) VALUES (:k, :v, 'now')"),
                {"k": key, "v": value},
            )
    admin = h.user("admin")
    settings = admin.get("/api/v1/settings").json()["settings"]
    assert settings["context_top_k"] == 3 and settings["rrf_k"] == 60
    assert settings["chunk_target_tokens"] <= settings["chunk_max_tokens"] == 450
    changes = {"chunk_target_tokens": 300, "rrf_k": 50}
    assert admin.put("/api/v1/settings", json=changes).json()["settings"]["chunk_target_tokens"] == 300
