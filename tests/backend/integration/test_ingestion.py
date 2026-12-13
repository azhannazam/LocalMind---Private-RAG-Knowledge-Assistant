import asyncio
import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from app.clients.ollama import ModelNotFound
from app.config import Settings
from app.container import Container
from app.embedding.sentence_transformers import is_downloaded
from app.models import Document, Job
from tests.backend.conftest import AppHarness
from tests.backend.files import docx_bytes, pdf_bytes, xlsx_bytes
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.fake_llm import FakeLLM

POLICY = "All supplier payments require two approvals.\nPayments above 5,000 need the finance director."


def ids_in_store(h, document_id):
    return {v for v in h.container.store.all_ids() if v.startswith(f"doc{document_id}-")}


def chunk_rows(h, document_id):
    with sqlite3.connect(h.container.settings.db_path) as db:
        return db.execute(
            "SELECT id, vector_id, text FROM chunks WHERE document_id=? ORDER BY chunk_index", (document_id,)
        ).fetchall()


def fts(h, term):
    with sqlite3.connect(h.container.settings.db_path) as db:
        return [r[0] for r in db.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ?", (term,))]


def test_upload_becomes_ready_with_locations(h):
    pdf = h.upload(
        "alice", "policy.pdf", pdf_bytes(POLICY, "Second page about travel and hotels in general terms.")
    )
    xlsx = h.upload(
        "alice", "limits.xlsx", xlsx_bytes([["Role", "Limit"], *[[f"Role {i}", i] for i in range(30)]])
    )
    h.drain()
    alice = h.user("alice")
    document = alice.get(f"/api/v1/documents/{pdf}").json()
    assert document["status"] == "READY"
    assert document["progress"] == 1
    assert document["page_count"] == 2
    assert document["embedding_model"] == "fake-embedder"
    assert document["chunking_version"] == "v1"
    assert set(document["timings"]) == {"parse_ms", "chunk_ms", "embed_ms", "index_ms", "total_ms"}

    page = alice.get(f"/api/v1/documents/{xlsx}/chunks").json()
    assert page["total"] == alice.get(f"/api/v1/documents/{xlsx}").json()["chunk_count"] == 3
    assert [c["location_label"] for c in page["items"]] == [
        "Sheet 'Sheet', overview", "Sheet 'Sheet', rows 2–21", "Sheet 'Sheet', rows 22–31",
    ]  # fmt: skip
    middle = alice.get(f"/api/v1/chunks/{page['items'][1]['id']}").json()
    assert middle["previous"]["chunk_index"] == 0
    assert middle["next"]["chunk_index"] == 2
    assert middle["document_title"] == "limits"

    for doc_id in (pdf, xlsx):
        assert ids_in_store(h, doc_id) == {row[1] for row in chunk_rows(h, doc_id)}
    assert fts(h, "approvals")


def test_chunks_are_hidden_from_others(h):
    doc_id = h.upload("alice", "policy.pdf", pdf_bytes(POLICY))
    h.drain()
    chunk_id = chunk_rows(h, doc_id)[0][0]
    for name in ("bob", "admin"):
        for path in (f"/documents/{doc_id}/chunks", f"/chunks/{chunk_id}"):
            response = h.user(name).get(f"/api/v1{path}")
            assert response.status_code == 404
            assert "approvals" not in response.text


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("blank.docx", docx_bytes("tiny"), "NO_EXTRACTABLE_TEXT"),
        ("bad.pdf", b"%PDF-1.7 broken", "CORRUPT_FILE"),
    ],
)
def test_permanent_failure_does_not_block_others(h, name, data, code):
    bad = h.upload("alice", name, data)
    good = h.upload("alice", "good.pdf", pdf_bytes(POLICY))
    h.drain()
    alice = h.user("alice")
    failed = alice.get(f"/api/v1/documents/{bad}").json()
    assert (failed["status"], failed["error_code"]) == ("FAILED", code)
    assert ("too little text: 4 characters" in failed["error_message"]) == (name == "blank.docx")
    assert alice.get(f"/api/v1/documents/{good}").json()["status"] == "READY"


def make_due(h):
    with h.container.db.write() as session:
        for job in session.query(Job).filter(Job.status == "QUEUED"):
            job.run_after = "2000-01-01T00:00:00.000Z"


def test_embedder_outage_is_retried_then_fails_then_recovers(h):
    doc_id = h.upload("alice", "policy.pdf", pdf_bytes(POLICY))
    alice = h.user("alice")
    h.embedder.available = False
    h.drain()
    waiting = alice.get(f"/api/v1/documents/{doc_id}").json()
    assert (waiting["status"], waiting["error_code"]) == ("QUEUED", "EMBEDDER_UNAVAILABLE")
    with h.container.db.read() as session:
        job = session.query(Job).one()
        assert job.attempts == 1
        assert job.run_after > job.created_at
    for _ in range(2):
        make_due(h)
        h.drain()
    failed = alice.get(f"/api/v1/documents/{doc_id}").json()
    assert (failed["status"], failed["error_code"]) == ("FAILED", "EMBEDDER_UNAVAILABLE")

    h.embedder.available = True
    assert alice.post(f"/api/v1/documents/{doc_id}/reingest").status_code == 202
    h.drain()
    ready = alice.get(f"/api/v1/documents/{doc_id}").json()
    assert (ready["status"], ready["error_code"], ready["error_message"]) == ("READY", None, None)


def test_delete_removes_file_chunks_keywords_and_vectors(h):
    doc_id = h.upload("alice", "policy.pdf", pdf_bytes(POLICY))
    h.drain()
    alice = h.user("alice")
    assert alice.delete(f"/api/v1/documents/{doc_id}").status_code == 202
    assert alice.get(f"/api/v1/documents/{doc_id}").status_code == 404, "hidden before the job runs"
    h.drain()
    assert chunk_rows(h, doc_id) == []
    assert fts(h, "approvals") == []
    assert ids_in_store(h, doc_id) == set()
    assert not (h.container.settings.files_dir / str(doc_id)).exists()
    assert h.upload("alice", "policy.pdf", pdf_bytes(POLICY)) != doc_id


def test_delete_permissions(h):
    doc_id = h.upload("alice", "policy.pdf", pdf_bytes(POLICY), "ALL")
    private = h.upload("alice", "private.pdf", pdf_bytes("x" * 60))
    assert h.user("bob").delete(f"/api/v1/documents/{doc_id}").status_code == 403
    assert h.user("bob").delete(f"/api/v1/documents/{private}").status_code == 404
    assert h.user("admin").delete(f"/api/v1/documents/{private}").status_code == 202
    with sqlite3.connect(h.container.settings.db_path) as db:
        row = db.execute(
            "SELECT actor_user_id, detail_json FROM audit_log WHERE action='DOCUMENT_DELETED'"
        ).fetchone()
    assert row[0] == h.user_id("admin")
    assert json.loads(row[1]) == {"by_owner": False}


def test_replace_keeps_id_and_sharing_and_leaves_no_orphans(h):
    doc_id = h.upload("alice", "policy.pdf", pdf_bytes(POLICY, POLICY, POLICY), "ALL")
    h.drain()
    alice = h.user("alice")
    new = ("new.docx", docx_bytes("# Travel", "Hotels are limited to 145 per night in every city we visit."))
    response = alice.post(f"/api/v1/documents/{doc_id}/replace", files={"file": new})
    assert response.status_code == 202, response.text
    h.drain()
    document = alice.get(f"/api/v1/documents/{doc_id}").json()
    assert (document["file_type"], document["visibility"], document["title"]) == ("DOCX", "ALL", "policy")
    assert document["page_count"] is None
    rows = chunk_rows(h, doc_id)
    assert len(rows) == 1
    assert "145" in rows[0][2]
    assert ids_in_store(h, doc_id) == {rows[0][1]}
    assert fts(h, "approvals") == []
    files = list((h.container.settings.files_dir / str(doc_id)).iterdir())
    assert [f.suffix for f in files] == [".docx"]
    again = alice.post(f"/api/v1/documents/{doc_id}/replace", files={"file": new})
    assert again.status_code == 409
    assert h.user("bob").post(f"/api/v1/documents/{doc_id}/replace", files={"file": new}).status_code == 403


def test_reingest_refused_while_processing(h):
    doc_id = h.upload("alice", "policy.pdf", pdf_bytes(POLICY))
    response = h.user("alice").post(f"/api/v1/documents/{doc_id}/reingest")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DOCUMENT_NOT_READY"


def test_delete_during_ingestion_wins(h, monkeypatch):
    doc_id = h.upload("alice", "policy.pdf", pdf_bytes(POLICY))
    original = h.embedder.embed_documents

    async def delete_midway(texts):
        with h.container.db.write() as session:
            session.get(Document, doc_id).status = "DELETING"
        return await original(texts)

    monkeypatch.setattr(h.embedder, "embed_documents", delete_midway)
    h.drain()
    with h.container.db.read() as session:
        assert session.get(Document, doc_id).status == "DELETING"
    assert chunk_rows(h, doc_id) == []


def test_restart_resumes_interrupted_jobs(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path / "data")
    first = Container(settings, embedder=FakeEmbedder())
    h = AppHarness(first)
    doc_id = h.upload("alice", "policy.pdf", pdf_bytes(POLICY))
    lost = h.upload(
        "alice",
        "lost.pdf",
        pdf_bytes("A second document that lost its job row somehow, long enough to index."),
    )
    with first.db.write() as session:
        job, orphan = session.query(Job).order_by(Job.id)
        job.status, job.attempts = "RUNNING", 1
        session.delete(orphan)
        session.get(Document, doc_id).status = "EMBEDDING"
    first.close()

    async def restart():
        second = Container(settings, embedder=FakeEmbedder())
        await second.start()
        for _ in range(100):
            await asyncio.sleep(0.1)
            with second.db.read() as session:
                states = {session.get(Document, i).status for i in (doc_id, lost)}
            if states == {"READY"}:
                break
        await second.stop()
        return states

    assert asyncio.run(restart()) == {"READY"}


def test_an_ordinary_stop_does_not_use_up_an_attempt(settings):
    class Slow(FakeEmbedder):
        async def embed_documents(self, texts):
            await asyncio.sleep(60)

    container = Container(settings, embedder=Slow())
    h = AppHarness(container)
    h.upload("alice", "policy.pdf", pdf_bytes(POLICY))

    async def stop_while_embedding():
        container.worker.start()
        for _ in range(100):
            await asyncio.sleep(0.1)
            with container.db.read() as session:
                if session.query(Document).one().status == "EMBEDDING":
                    break
        with container.db.read() as session:
            before = session.query(Job).one()
        await container.worker.stop()
        return before.status, before.attempts

    assert asyncio.run(stop_while_embedding()) == ("RUNNING", 1)
    with container.db.read() as session:
        job = session.query(Job).one()
    assert (job.status, job.attempts) == ("QUEUED", 0)
    container.close()


def test_job_that_keeps_crashing_the_process_gives_up(h):
    doc_id = h.upload("alice", "policy.pdf", pdf_bytes(POLICY))
    with h.container.db.write() as session:
        job = session.query(Job).one()
        job.status, job.attempts = "RUNNING", 3
    h.container.worker.recover()
    document = h.user("alice").get(f"/api/v1/documents/{doc_id}").json()
    assert (document["status"], document["error_code"]) == ("FAILED", "INTERRUPTED")


def test_event_stream_reports_changes_and_respects_access(h, monkeypatch):
    from app.services import document_events as events

    monkeypatch.setattr(events, "INTERVAL_SECONDS", 0.01)
    mine = h.upload("bob", "mine.pdf", pdf_bytes(POLICY))
    secret = h.upload("alice", "secret.pdf", pdf_bytes("The secret text of a private document, sixty chars."))

    async def scenario():
        stream = events.document_events(h.container.db, h.user_id("bob"), lambda: True)
        assert "connected" in await anext(stream)
        await h.container.worker.drain()
        text = await anext(stream)
        with h.container.db.write() as session:
            session.get(Document, mine).status = "DELETING"
        removed = await anext(stream)
        await stream.aclose()
        return text, removed

    text, removed = asyncio.run(scenario())
    assert '"status": "READY"' in text
    assert f'"id": {mine}' in text
    assert "secret" not in text
    assert "document.removed" in removed
    assert str(secret) not in json.loads(removed.split("data: ")[1]).values()


def test_health_reports_index_and_models(h):
    h.upload("alice", "policy.pdf", pdf_bytes(POLICY))
    h.drain()
    report = h.anonymous().get("/api/v1/health").json()
    assert report["max_upload_mb"] == 2
    assert report["status"] == "ok"
    assert report["index"] == {"chunks": 1, "vectors": 1, "consistent": True}
    assert report["embedding_model"]["dimension"] == 256


@pytest.mark.parametrize("downloaded", [True, False])
def test_health_looks_for_a_hugging_face_embedder_on_the_disk(h, monkeypatch, downloaded):
    monkeypatch.setattr("app.embedding.sentence_transformers.find_spec", lambda _: object())
    monkeypatch.setattr("app.embedding.sentence_transformers.is_downloaded", lambda _: downloaded)
    h.container.health.embedding_provider = "sentence_transformers"
    report = h.anonymous().get("/api/v1/health").json()
    assert report["status"] == ("ok" if downloaded else "degraded")
    name = "sentence-transformers/" + report["embedding_model"]["name"]
    assert report["embedding_model"].get("hint") == (None if downloaded else f"hf download {name}")


@pytest.mark.parametrize("problem", [ImportError("no package"), OSError("not in the cache")])
async def test_start_without_the_hugging_face_model(settings, monkeypatch, problem):
    def missing(*_, **__):
        raise problem

    module = SimpleNamespace(SentenceTransformer=missing)
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    monkeypatch.setattr("app.embedding.sentence_transformers.find_spec", lambda _: object())
    settings = settings.model_copy(
        update={"embedding_provider": "sentence_transformers", "embedding_model": "org/absent"}
    )
    container = Container(settings, llm=FakeLLM())
    await container.start()
    try:
        with pytest.raises(ModelNotFound) as raised:
            await container.embedder.embed_query("question")
        assert raised.value.remedy.startswith("pip" if isinstance(problem, ImportError) else "hf download")
        report = await container.health.check()
        assert not report["embedding_model"]["present"]
    finally:
        await container.stop()


def test_short_hugging_face_names_are_found(monkeypatch):
    cache = {"sentence-transformers/all-MiniLM-L6-v2": "C:/cache/config.json"}
    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        SimpleNamespace(try_to_load_from_cache=lambda name, _: cache.get(name)),
    )
    assert is_downloaded("all-MiniLM-L6-v2") and is_downloaded("sentence-transformers/all-MiniLM-L6-v2")
    assert not is_downloaded("other")


# --- findings of the Phase 2 QA ---


def test_replacing_a_file_removes_its_passages_at_once(h):
    document = h.upload(
        "alice", "a.pdf", pdf_bytes("OLDSECRET is the first version of this text, long enough.")
    )
    h.drain()
    alice = h.user("alice")
    path = f"/api/v1/documents/{document}"
    damaged = {"file": ("b.pdf", b"%PDF-1.4 damaged beyond repair")}
    assert alice.post(f"{path}/replace", files=damaged).status_code == 202
    assert alice.get(f"{path}/chunks").json()["total"] == 0
    h.drain()
    after = alice.get(path).json()
    assert (after["status"], after["error_code"]) == ("FAILED", "CORRUPT_FILE")
    assert (after["chunk_count"], after["page_count"], after["ready_at"]) == (0, None, None)
    assert ids_in_store(h, document) == set()
    assert alice.get("/api/v1/health").json()["index"]["consistent"]


def test_only_the_latest_of_several_replacements_is_processed(h):
    document = h.upload(
        "alice", "a.pdf", pdf_bytes("The first version of this text is long enough to be indexed.")
    )
    alice = h.user("alice")
    for number in range(3):
        data = pdf_bytes(f"Version {number} of this text is long enough to be indexed as well.")
        assert alice.post(f"/api/v1/documents/{document}/replace", files={"file": ("a.pdf", data)}).is_success
    h.drain()
    assert len(h.embedder.calls) == 1
    assert "Version 2" in chunk_rows(h, document)[0][2]
    assert len(list((h.container.settings.files_dir / str(document)).iterdir())) == 1


def test_leftover_files_are_removed_with_the_next_run(h):
    document = h.upload(
        "alice", "a.pdf", pdf_bytes("Some text that is long enough to be indexed by the worker.")
    )
    stale = h.container.settings.files_dir / str(document) / "old.pdf"
    stale.write_bytes(b"old")
    h.drain()
    assert not stale.exists()


def test_busy_database_is_retried_not_fatal(h, monkeypatch):
    from sqlalchemy.exc import OperationalError

    monkeypatch.setattr("app.jobs.worker.BUSY_WAIT_SECONDS", 0.01)
    document = h.upload(
        "alice", "a.pdf", pdf_bytes("Some text that is long enough to be indexed by the worker.")
    )
    worker, handler = h.container.worker, h.container.worker.handlers["INGEST_DOCUMENT"]
    real_run, real_retry = handler.run, handler.on_retry
    failures = {"run": 1, "retry": 2}

    def busy(name):
        failures[name] -= 1
        if failures[name] >= 0:
            raise OperationalError("BEGIN IMMEDIATE", {}, Exception("database is locked"))

    async def run(job_id, payload):
        busy("run")
        await real_run(job_id, payload)

    def on_retry(*args):
        busy("retry")
        real_retry(*args)

    monkeypatch.setattr(handler, "run", run)
    monkeypatch.setattr(handler, "on_retry", on_retry)
    monkeypatch.setattr("app.jobs.worker.BACKOFF_SECONDS", (0, 0, 0))
    asyncio.run(worker.drain())
    assert h.user("alice").get(f"/api/v1/documents/{document}").json()["status"] == "READY"


async def test_event_stream_ends_with_the_session(h, monkeypatch):
    from app.services import document_events as events

    monkeypatch.setattr(events, "INTERVAL_SECONDS", 0.01)
    signed_in = True
    stream = events.document_events(h.container.db, h.user_id("bob"), lambda: signed_in)
    assert "connected" in await anext(stream)
    h.upload("alice", "shared.pdf", pdf_bytes("Text for everybody to read in this file."), "ALL")
    assert "document.updated" in await anext(stream)
    signed_in = False
    h.upload("alice", "later.pdf", pdf_bytes("More text for everybody to read in this file."), "ALL")
    assert [event async for event in stream] == []


def test_event_stream_checks_the_session_that_opened_it(h, monkeypatch):
    seen = []
    monkeypatch.setattr(
        "app.api.v1.documents.document_events", lambda db, user, check: seen.append(check) or iter_once()
    )
    bob = h.user("bob")
    assert bob.get("/api/v1/documents/events").status_code == 200
    assert seen[0]()
    bob.post("/api/v1/auth/logout")
    assert not seen[0]()


async def iter_once():
    yield "event: connected\ndata: {}\n\n"


def test_crash_between_sqlite_and_chroma_is_repaired_by_the_job(h, monkeypatch):
    document = h.upload(
        "alice", "a.pdf", pdf_bytes("Some text that is long enough to be indexed by the worker.")
    )
    monkeypatch.setattr(h.container.store, "upsert", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        h.drain()
    assert chunk_rows(h, document)
    assert ids_in_store(h, document) == set()
    monkeypatch.undo()
    h.container.worker.recover()
    h.drain()
    assert ids_in_store(h, document) == {row[1] for row in chunk_rows(h, document)}
    assert h.user("alice").get(f"/api/v1/documents/{document}").json()["status"] == "READY"
