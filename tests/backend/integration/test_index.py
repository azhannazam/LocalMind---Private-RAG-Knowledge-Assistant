"""Repairing and rebuilding the index (TSD 9.9, E9, E20)."""

import asyncio
import os
import time

import pytest
from sqlalchemy import select, text

from app.clients.ollama import OllamaUnavailable
from app.config import Settings
from app.container import Container
from app.index.chroma_store import collection_name
from app.models import Chunk, Document, Job
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.fake_llm import FakeLLM

LEAVE = b"Every employee has 27 days of annual leave. Leave is requested in the staff portal before the trip."
PARKING = (
    b"Visitors park on level P1 of the garage. Parking is free for four hours and then costs three euros."
)


class OtherEmbedder(FakeEmbedder):
    """Another model: other vectors with another size."""

    @property
    def dimension(self) -> int:
        return 257

    def _vector(self, text: str) -> list[float]:
        return [*super()._vector(text), 0.0]

    async def probe(self) -> int:
        return 257


def vectors(h) -> dict[str, int]:
    return h.container.store.all_ids()


def titles(h, user: str, query: str) -> list[str]:
    response = h.user(user).post("/api/v1/search", json={"query": query})
    assert response.status_code == 200, response.text
    return [result["document_title"] for result in response.json()["results"] if result["vector_rank"]]


@pytest.fixture
def two(h):
    h.leave = h.upload("alice", "leave.txt", LEAVE)
    h.parking = h.upload("alice", "parking.txt", PARKING)
    h.drain()
    return h


def status(h) -> dict:
    response = h.user("admin").get("/api/v1/admin/index/status")
    assert response.status_code == 200, response.text
    return response.json()


def test_crash_between_sqlite_and_chroma_is_repaired_at_startup(two, settings):
    h = two
    whole = vectors(h)
    h.container.store.delete_document(h.leave)  # the commit happened, the vectors never arrived
    h.container.store.upsert(999, [("doc999-c0000-v1", 12345, "TEXT")], [[1.0] + [0.0] * 255])
    found = status(h)
    assert found["state"] == "INCONSISTENT" and found["orphan_vectors"] == 1 and found["missing_vectors"] == 1
    assert [d["id"] for d in found["attention"]] == [h.leave]
    h.container.db.dispose()

    async def restart() -> None:
        same = settings.model_copy(update={"embedding_model": "fake-embedder"})
        container = Container(same, embedder=FakeEmbedder(), llm=FakeLLM())
        await container.start()
        await container.worker.drain()
        assert container.store.all_ids() == whole
        assert container.index.last_repair.missing == {h.leave: 1}
        assert container.index.status().state == "OK"
        await container.stop()

    asyncio.run(restart())


def test_stopping_closes_the_index_files(tmp_path):
    """Windows allows a process 512 open files, and every index that is not closed keeps four."""
    settings = Settings(_env_file=None, data_dir=tmp_path / "data", embedding_model="fake-embedder")
    container = Container(settings, embedder=FakeEmbedder(), llm=FakeLLM())
    container.store.upsert(1, [("doc1-c0000-v1", 1, "TEXT")], [[1.0] + [0.0] * 255])
    asyncio.run(container.stop())
    if os.name == "nt":  # a folder with open files cannot be renamed
        for wait in (0.2, 0.5, 1, 2, 4, None):
            try:
                (tmp_path / "data" / "chroma").rename(tmp_path / "moved")
                break
            except PermissionError:  # a virus scanner lets go after a moment, a forgotten file never
                if wait is None:
                    raise
                time.sleep(wait)
    else:
        held = [os.path.realpath(f"/proc/self/fd/{fd}") for fd in os.listdir("/proc/self/fd")]
        assert not [path for path in held if path.startswith(str(tmp_path))]


def test_vectors_of_another_model_count_as_missing(two):
    h = two
    with h.container.db.write() as session:
        session.execute(
            text("UPDATE chunks SET embedding_model = 'old' WHERE document_id = :id"), {"id": h.leave}
        )
    assert status(h)["missing_vectors"] == 1
    result = h.user("admin").post("/api/v1/admin/index/reconcile").json()
    assert result["documents"] == 1 and result["orphan_vectors"] == 0
    # Pressing the button twice does not do the work twice.
    h.user("admin").post("/api/v1/admin/index/reconcile")
    with h.container.db.read() as session:
        assert len(session.scalars(select(Job).where(Job.job_type == "REINDEX_DOCUMENT")).all()) == 1
    h.drain()
    assert status(h)["state"] == "OK"


def test_documents_being_processed_are_left_alone(two):
    h = two
    waiting = h.upload(
        "alice", "new.txt", b"A new text that has not been processed yet, with enough words in it."
    )
    h.container.store.delete_document(h.leave)
    h.user("alice").post(f"/api/v1/documents/{h.leave}/reingest")
    assert h.user("admin").post("/api/v1/admin/index/reconcile").json()["documents"] == 0
    assert {d["id"]: d["status"] for d in status(h)["attention"]} == {h.leave: "QUEUED", waiting: "QUEUED"}


def test_the_model_changes_without_mixing_vectors_and_without_a_gap(make_harness, settings):
    made: dict[str, OtherEmbedder] = {}

    def factory(name: str) -> OtherEmbedder:
        return made.setdefault(name, OtherEmbedder(name))

    h = make_harness(embedder_factory=factory)
    h.upload("alice", "leave.txt", LEAVE)
    h.drain()
    admin = h.user("admin")
    old_collection = h.container.store.name
    assert admin.put("/api/v1/settings", json={"embedding_model": "new-model"}).status_code == 200
    found = status(h)
    assert found["state"] == "REINDEX_REQUIRED" and found["embedding_model"] == "fake-embedder"
    assert found["configured_embedding_model"] == "new-model"
    assert titles(h, "alice", "annual leave days") == ["leave"]  # still answered by the old index

    made["new-model"] = OtherEmbedder("new-model")
    made["new-model"].available = False
    assert admin.post("/api/v1/admin/index/reindex").json()["state"] == "REINDEXING"
    again = admin.post("/api/v1/admin/index/reindex")
    assert again.status_code == 409 and again.json()["error"]["code"] == "REINDEX_RUNNING"
    h.drain()  # the new model does not answer
    assert titles(h, "alice", "annual leave days") == ["leave"]
    assert h.container.store.name == old_collection

    made["new-model"].available = True
    with h.container.db.write() as session:
        session.execute(
            text("UPDATE jobs SET run_after = '2000-01-01T00:00:00.000Z' WHERE status = 'QUEUED'")
        )
    h.drain()
    found = status(h)
    assert found["state"] == "OK" and found["embedding_model"] == "new-model" and found["dimension"] == 257
    assert h.container.store.name != old_collection
    assert [c.name for c in h.container.store._client.list_collections()] == [h.container.store.name]
    assert titles(h, "alice", "annual leave days") == ["leave"]
    with h.container.db.read() as session:
        assert set(session.scalars(select(Chunk.embedding_model))) == {"new-model"}
        assert set(session.scalars(select(Document.embedding_model))) == {"new-model"}
    # A restart opens the index of the new model, whatever the environment says.
    second = Container(settings, llm=FakeLLM(), embedder_factory=factory)
    assert second.embedder.model_name == "new-model" and second.store.count() == 1
    second.close()


def test_a_search_is_repeated_when_the_model_changes_in_between(make_harness, monkeypatch):
    h = make_harness(embedder_factory=OtherEmbedder)
    h.upload("alice", "leave.txt", LEAVE)
    h.drain()
    h.user("admin").put("/api/v1/settings", json={"embedding_model": "new-model"})
    query = h.container.store.query
    asked = []

    def switching(vector, limit, allowed):
        asked.append(len(vector))
        if len(asked) == 1:
            asyncio.run(h.container.worker.handlers["REINDEX_ALL"].run(0, {}))
        return query(vector, limit, allowed)

    monkeypatch.setattr(h.container.store, "query", switching)
    assert titles(h, "alice", "annual leave days") == ["leave"]
    assert asked == [256, 257]


def test_after_a_changed_setting_a_restart_keeps_the_old_index_until_it_is_rebuilt(two, settings):
    two.user("admin").put("/api/v1/settings", json={"embedding_model": "new-model"})
    second = Container(settings, llm=FakeLLM(), embedder_factory=OtherEmbedder)
    assert second.embedder.model_name == "fake-embedder" and second.store.count() == 2
    second.close()


def test_search_pauses_when_the_vectors_no_longer_fit(two):
    """E9: the model behind the same name was replaced by one with another vector size."""
    h = two
    changed = OtherEmbedder()
    h.container.embedder.current = changed
    asyncio.run(h.container.embedder.probe())
    response = h.user("alice").post("/api/v1/search", json={"query": "annual leave"})
    assert response.status_code == 503 and response.json()["error"]["code"] == "REINDEX_REQUIRED"
    answer = h.ask("alice", "How much annual leave do I get?")
    assert answer.data("error")["error"]["code"] == "REINDEX_REQUIRED"
    assert not h.llm.calls
    h.user("admin").post("/api/v1/admin/index/reindex")
    h.drain()
    assert titles(h, "alice", "annual leave days")[0] == "leave"
    assert status(h)["state"] == "OK"


def test_new_chunk_settings_apply_to_old_documents_on_request(two):
    h = two
    admin = h.user("admin")
    many = h.upload(
        "alice", "long.txt", b"\n\n".join(b"Paragraph %d tells something new." % i for i in range(60))
    )
    h.drain()
    before = h.user("alice").get(f"/api/v1/documents/{many}").json()["chunk_count"]
    changes = {"chunk_target_tokens": 60, "chunk_max_tokens": 100, "chunk_overlap_tokens": 10}
    assert admin.put("/api/v1/settings", json=changes).status_code == 200
    assert admin.post("/api/v1/admin/index/reindex", json={"rechunk": True}).status_code == 202
    h.drain()
    assert h.user("alice").get(f"/api/v1/documents/{many}").json()["chunk_count"] > before
    assert status(h)["state"] == "OK"


def test_a_broken_vector_store_does_not_keep_the_application_from_starting(two, monkeypatch):
    monkeypatch.setattr(two.container.store, "all_ids", lambda: 1 / 0)
    two.container.index.repair()
    assert two.container.index.last_repair is None


def test_repair_spares_vectors_that_were_written_meanwhile(two):
    """A repair compares, then the document is processed again, then the repair deletes."""
    h = two
    store, compare = h.container.store, h.container.index.reconciler.compare
    h.user("alice").post(f"/api/v1/documents/{h.leave}/reingest")
    with h.container.db.write() as session:  # the new passages are stored, the new vectors are not
        session.execute(text("UPDATE chunks SET id = id + 1000 WHERE document_id = :id"), {"id": h.leave})

    def slow_compare(model: str):
        found = compare(model)
        assert len(found.orphans) == 1
        h.drain()
        return found

    h.container.index.reconciler.compare = slow_compare
    h.user("admin").post("/api/v1/admin/index/reconcile")
    h.container.index.reconciler.compare = compare
    assert status(h)["consistent"] and store.count() == 2
    assert "leave" in titles(h, "alice", "annual leave days")


def test_models_with_similar_names_do_not_share_an_index(make_harness):
    names = ["nomic-embed-text", "Nomic-embed-text", "nomic:embed-text", "nomic.embed-text"]
    assert len({collection_name(name, "v1") for name in names}) == len(names)
    assert collection_name(names[0], "v1") == "chunks__nomic-embed-text__v1"

    made: dict[str, OtherEmbedder] = {}
    h = make_harness(embedder_factory=lambda name: made.setdefault(name, OtherEmbedder(name)))
    h.upload("alice", "leave.txt", LEAVE)
    h.drain()
    h.user("admin").put("/api/v1/settings", json={"embedding_model": "fake:embedder"})
    made["fake:embedder"] = broken = OtherEmbedder("fake:embedder")

    async def stopped(texts: list[str]) -> list[list[float]]:
        raise OllamaUnavailable

    broken.embed_documents = stopped
    h.user("admin").post("/api/v1/admin/index/reindex")
    h.drain()
    assert titles(h, "alice", "annual leave days") == ["leave"]


def test_status_names_no_title(two):
    reply = two.user("admin").get("/api/v1/admin/index/status")
    two.container.store.delete_document(two.leave)
    broken = two.user("admin").get("/api/v1/admin/index/status")
    assert broken.json()["attention"][0]["id"] == two.leave
    for response in (reply, broken):
        assert "leave" not in response.text.lower() and "parking" not in response.text.lower()
