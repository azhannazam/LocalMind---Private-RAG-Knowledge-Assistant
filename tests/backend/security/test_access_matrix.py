"""The access-control matrix of TSD 13.3, with canaries. It must pass before any release.

Alice owns D1 (private), D2 (shared with Bob) and D3 (everyone). `World` checks after every single
response that no canary of a document the caller cannot read right now is in the body, the headers or a
prompt sent to the model. Who may read what is written down here again, independently of the application.
"""

import asyncio
import json
import logging
import re

import pytest
from sqlalchemy import select

from app.index.chroma_store import VectorHit
from app.models import AuditEntry, Chunk, Document
from app.services import documents as documents_service
from app.services.document_events import document_events
from tests.backend.conftest import AppHarness
from tests.backend.files import pdf_bytes, xlsx_bytes

CANARY = {"D1": "CANARY-D1-7f3a", "D2": "CANARY-D2-9b1c", "D3": "CANARY-D3-2e8d"}
TEXT = {
    "D1": "The merger with Northwind closes in October and stays confidential. Reference CANARY-D1-7f3a.\n",
    "D2": "Travel refunds are paid within ten working days after approval. Reference CANARY-D2-9b1c.\n",
    "D3": "The canteen serves lunch from noon until two every weekday. Reference CANARY-D3-2e8d.\n",
}
QUESTION = {
    "D1": "When does the merger with Northwind close?",
    "D2": "When are travel refunds paid after approval?",
    "D3": "When does the canteen serve lunch?",
}
REPLY = {
    "D1": "The merger closes in October [1].",
    "D2": "Travel refunds are paid within ten working days [1].",
    "D3": "The canteen serves lunch from noon [1].",
}


class World:
    def __init__(self, h: AppHarness) -> None:
        self.h = h
        self.prompts = 0  # prompts checked so far
        self.readers = {"D1": {"alice"}, "D2": {"alice", "bob"}, "D3": {"alice", "bob", "carol", "admin"}}
        for name in ("admin", "alice", "bob", "carol"):
            h.user(name).event_hooks["response"].append(lambda r, name=name: self._check(name, r))
        self.ids = {
            "D1": h.upload("alice", "titleD1.pdf", pdf_bytes(TEXT["D1"])),
            "D2": h.upload("alice", "titleD2.pdf", pdf_bytes(TEXT["D2"])),
            "D3": h.upload("alice", "titleD3.pdf", pdf_bytes(TEXT["D3"]), "ALL"),
        }
        h.drain()
        self.share("D2", "SHARED", "bob")
        with h.container.db.read() as session:
            self.chunks = {
                name: session.scalars(select(Chunk.id).where(Chunk.document_id == id)).all()
                for name, id in self.ids.items()
            }

    def _check(self, username, response):
        response.read()
        self.check_text(username, response.text + str(response.headers))
        calls = self.h.llm.calls[self.prompts :]
        self.prompts += len(calls)
        self.check_text(username, json.dumps(calls))

    def check_text(self, username, text):
        for name, canary in CANARY.items():
            if username not in self.readers[name]:
                assert canary.lower() not in text.lower(), f"{username} received the canary of {name}"

    def get(self, username, path):
        return self.h.user(username).get(f"/api/v1{path}")

    def share(self, name, visibility, *usernames):
        body = {"visibility": visibility, "user_ids": [self.h.user_id(u) for u in usernames]}
        response = self.h.user("alice").put(f"/api/v1/documents/{self.ids[name]}/sharing", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    def ask(self, username, name, conversation_id=None):
        self.h.llm.reply = REPLY[name]
        return self.h.ask(username, QUESTION[name], conversation_id)

    def search(self, username, query, **more):
        response = self.h.user(username).post("/api/v1/search", json={"query": query, **more})
        assert response.status_code == 200, response.text
        return response

    def history(self, username, conversation_id):
        return self.get(username, f"/conversations/{conversation_id}").json()["messages"]


@pytest.fixture
def w(h) -> World:
    return World(h)


def found(response) -> set[int]:
    return {item["document_id"] for item in response.json()["results"]}


def error(response) -> tuple[int, dict]:
    body = response.json()["error"]
    body.pop("request_id", None)
    return response.status_code, body


def test_the_guard_itself_works(w):
    """Without this, a harness that checks nothing would make every test below pass."""
    w.readers["D3"] = {"alice"}
    with pytest.raises(AssertionError, match="carol received the canary of D3"):
        w.search("carol", "canteen lunch")
    w.prompts = 0
    with pytest.raises(AssertionError, match="carol received the canary of D3"):
        w.ask("carol", "D3")


def test_library_lists_only_readable_documents(w):
    visible = {"alice": {"D1", "D2", "D3"}, "bob": {"D2", "D3"}, "carol": {"D3"}, "admin": {"D3"}}
    for username, names in visible.items():
        page = w.get(username, "/documents").json()
        assert {item["id"] for item in page["items"]} == {w.ids[n] for n in names}
        assert page["total"] == len(names)
    for username in ("carol", "admin"):
        for query in ("q=titleD1", "q=titleD2", "owner=others&q=titled1", "status=READY&q=titleD2"):
            assert w.get(username, f"/documents?{query}").json()["total"] == 0


# Every route with an ID in its path, with a body that would be valid for the owner.
BODIES = {
    ("PATCH", "/documents/{document_id}"): {"json": {"title": "x"}},
    ("PUT", "/documents/{document_id}/sharing"): {"json": {"visibility": "ALL", "user_ids": []}},
    ("POST", "/documents/{document_id}/replace"): {"files": {"file": ("a.txt", b"some other text " * 9)}},
    ("PATCH", "/conversations/{conversation_id}"): {"json": {"title": "x"}},
    ("POST", "/conversations/{conversation_id}/messages"): {"json": {"content": "When?"}},
    ("PUT", "/messages/{message_id}/feedback"): {"json": {"rating": 1}},
}
# What an administrator may do to a document without reading it.
HOUSEKEEPING = {
    ("DELETE", "/documents/{document_id}"),
    ("POST", "/documents/{document_id}/reingest"),
}


def routes_with_ids(h) -> list[tuple[str, str]]:
    found = []
    for path, methods in h.app.openapi()["paths"].items():
        path = path.removeprefix("/api/v1")
        if re.search(r"\{(document|chunk|conversation|message)_id\}", path):
            found += [(method.upper(), path) for method in methods]
    return sorted(found)


@pytest.mark.parametrize("username", ["carol", "admin"])
def test_every_route_answers_as_if_the_private_record_did_not_exist(w, username):
    answer = w.ask("alice", "D1")
    ids = {
        "document_id": w.ids["D1"],
        "chunk_id": w.chunks["D1"][0],
        "conversation_id": answer.conversation_id,
        "message_id": answer.final["assistant_message_id"],
    }
    routes = routes_with_ids(w.h)
    assert len(routes) >= 17
    client = w.h.user(username)
    for method, path in routes:
        if username == "admin" and (method, path) in HOUSEKEEPING:
            continue
        options = BODIES.get((method, path), {})
        hidden = client.request(method, "/api/v1" + path.format(**ids), **options)
        missing = client.request(method, "/api/v1" + path.format(**dict.fromkeys(ids, 999_999)), **options)
        assert error(hidden) == error(missing), (method, path)
        assert hidden.status_code == 404, (method, path)
    assert w.get("alice", f"/documents/{w.ids['D1']}").json()["title"] == "titleD1"


@pytest.mark.parametrize("username", ["bob", "admin"])
def test_readers_cannot_change_a_document(w, username):
    client = w.h.user(username)
    for method, path in routes_with_ids(w.h):
        if method == "GET" or "document_id" not in path or (method, path) in HOUSEKEEPING:
            continue
        response = client.request(
            method, "/api/v1" + path.format(document_id=w.ids["D3"]), **BODIES[method, path]
        )
        assert response.status_code == 403, (method, path)
    for method, path in HOUSEKEEPING:
        if username == "bob":
            url = "/api/v1" + path.format(document_id=w.ids["D3"])
            assert client.request(method, url).status_code == 403


@pytest.mark.parametrize("username", ["carol", "admin"])
@pytest.mark.parametrize("query", [CANARY["D1"], "CANARY D1 7f3a", QUESTION["D1"], TEXT["D1"]])
def test_search_never_returns_a_private_document(w, username, query):
    assert found(w.search(username, query, top_k=50)) <= {w.ids["D3"]}
    assert w.ids["D1"] in found(w.search("alice", query))


@pytest.mark.parametrize("username", ["carol", "admin", "bob"])
def test_question_about_a_private_document_abstains(w, username):
    answer = w.ask(username, "D1")
    assert answer.final["status"] == "ABSTAINED"
    assert "titleD1" not in answer.raw
    assert w.ask("alice", "D1").final["status"] == "COMPLETE"


def test_sharing_and_unsharing(w):
    first = w.ask("bob", "D2")
    (citation,) = first.final["citations"]
    assert citation["document_id"] == w.ids["D2"]
    assert CANARY["D2"] in json.dumps(w.history("bob", first.conversation_id)) + citation["snippet"] + str(
        w.get("bob", f"/chunks/{w.chunks['D2'][0]}").json()
    )

    assert w.share("D2", "PRIVATE") == {
        "document_id": w.ids["D2"],
        "visibility": "PRIVATE",
        "shared_with": [],
    }
    w.readers["D2"] = {"alice"}
    assert w.ask("bob", "D2").final["status"] == "ABSTAINED"
    assert w.ask("bob", "D2", first.conversation_id).final["status"] == "ABSTAINED"
    old = w.history("bob", first.conversation_id)[1]
    assert old["content"] == REPLY["D2"]  # the text stays (FR-AC-5)
    (hidden,) = old["citations"]
    assert hidden["available"] is False
    assert [hidden[k] for k in ("snippet", "document_id", "chunk_id", "location_label")] == [None] * 4
    details = w.get("bob", f"/messages/{old['id']}/retrieval").json()["results"]
    gone = [r for r in details if not r["available"]]
    assert gone
    assert all(r["document_title"] is None and r["document_id"] is None for r in gone)
    for path in (f"/documents/{w.ids['D2']}", f"/chunks/{w.chunks['D2'][0]}"):
        assert w.get("bob", path).status_code == 404

    w.share("D2", "SHARED", "bob")
    w.readers["D2"] = {"alice", "bob"}
    assert w.history("bob", first.conversation_id)[1]["citations"][0]["available"]


def test_narrowing_from_everyone(w):
    answer = w.ask("carol", "D3")
    w.share("D3", "SHARED", "bob")
    w.readers["D3"] = {"alice", "bob"}
    assert not w.history("carol", answer.conversation_id)[1]["citations"][0]["available"]
    final = w.ask("carol", "D3").final
    assert final["abstain_reason"] == "NO_DOCUMENTS"
    assert found(w.search("bob", "canteen lunch")) >= {w.ids["D3"]}


@pytest.mark.parametrize("username", ["carol", "admin"])
def test_scope_cannot_widen_access(w, username):
    conversation = w.h.conversation(username, [w.ids["D1"]])
    shown = w.get(username, f"/conversations/{conversation}").json()["scope"]
    assert shown["documents"] == []
    answer = w.ask(username, "D1", conversation)
    assert answer.final["abstain_reason"] == "NO_DOCUMENTS"
    assert w.h.llm.calls == []
    assert found(w.search(username, "merger Northwind", document_ids=[w.ids["D1"]])) == set()


def test_admin_can_delete_but_not_read(w):
    path = f"/documents/{w.ids['D1']}"
    for suffix in ("", "/file", "/chunks"):
        assert w.get("admin", path + suffix).status_code == 404
    store = w.h.container.store
    assert w.ids["D1"] in store.all_ids().values()
    assert w.h.user("admin").delete(f"/api/v1{path}").status_code == 202
    w.h.drain()
    assert w.ids["D1"] not in store.all_ids().values()
    with w.h.container.db.read() as session:
        entry = session.scalars(select(AuditEntry).where(AuditEntry.action == "DOCUMENT_DELETED")).one()
        assert entry.entity_id == w.ids["D1"]
        assert entry.actor_user_id == w.h.user_id("admin")
        assert json.loads(entry.detail_json) == {"by_owner": False}
    assert w.get("alice", path).status_code == 404


def retrieve(w, username, query, **changes):
    config = w.h.container.runtime.get().model_copy(update=changes)
    return asyncio.run(w.h.container.retriever.retrieve(w.h.user_id(username), query, None, config))


def test_keyword_path_alone(w):
    """No vector result can hide a leak of the full-text search here."""
    w.h.container.store.query = lambda *_: []
    assert {c.document_id for c in retrieve(w, "alice", CANARY["D1"]).candidates} >= {w.ids["D1"]}
    for username in ("carol", "admin"):
        ids = {c.document_id for c in retrieve(w, username, CANARY["D1"]).candidates}
        assert ids <= {w.ids["D3"]}


def test_vector_path_alone(w):
    similar = {c.document_id for c in retrieve(w, "alice", QUESTION["D1"], retrieval_keyword_k=0).candidates}
    assert w.ids["D1"] in similar
    for username in ("carol", "admin"):
        result = retrieve(w, username, QUESTION["D1"], retrieval_keyword_k=0)
        assert {c.document_id for c in result.candidates} <= {w.ids["D3"]}


def test_each_search_filters_by_itself(w):
    """The second check would hide a missing first one, so the two searches are called directly."""
    retriever = w.h.container.retriever
    vector = asyncio.run(w.h.embedder.embed_query(QUESTION["D1"]))
    for allowed in ({w.ids["D3"]}, {w.ids["D1"]}):
        keyword = retriever._keyword_hits(['"reference"'], allowed, 50)
        own = {chunk for name, id in w.ids.items() if id in allowed for chunk in w.chunks[name]}
        assert {chunk for chunk, _ in keyword} == own
        assert {hit.document_id for hit in retriever._vector_hits(vector, allowed, 50)} == allowed


def test_large_allow_list_is_filtered_after_the_vector_query(w, monkeypatch):
    monkeypatch.setattr("app.rag.retriever.LARGE_ALLOW_LIST", 0)
    vector = asyncio.run(w.h.embedder.embed_query(QUESTION["D1"]))
    hits = w.h.container.retriever._vector_hits(vector, {w.ids["D3"]}, 50)
    assert {hit.document_id for hit in hits} == {w.ids["D3"]}


def test_access_that_ends_during_the_search(w, monkeypatch):
    store = w.h.container.store
    query = store.query

    def slow(*args):
        hits = query(*args)
        w.share("D2", "PRIVATE")
        w.readers["D2"] = {"alice"}
        return hits

    monkeypatch.setattr(store, "query", slow)
    assert w.ids["D2"] not in found(w.search("bob", QUESTION["D2"]))


@pytest.mark.parametrize("status", ["QUEUED", "FAILED", "DELETING"])
def test_only_ready_documents_are_searchable(w, status):
    with w.h.container.db.write() as session:
        session.get(Document, w.ids["D2"]).status = status
    assert w.ids["D2"] not in found(w.search("bob", CANARY["D2"]))


def test_ranking_tells_nothing_about_private_documents(w):
    """A word's weight must not depend on documents the reader cannot see: otherwise the order of their
    own results confirms guesses about private text."""
    guesses = ["Northwind", "Southwind", "Eastwind", "Westwind"]
    for guess in guesses:
        w.h.upload("carol", f"{guess}.txt", f"The merger with {guess} is only a guess of mine.".encode() * 2)
    w.h.drain()
    query = "merger " + " ".join(guesses)

    def order():
        body = w.search("carol", query, top_k=50).json()["results"]
        return [(r["document_title"], r["keyword_rank"], r["rrf_score"]) for r in body]

    before = order()  # "Southwind" is in no private document yet
    assert len(before) >= 4
    for n in range(5):
        w.h.upload("alice", f"more{n}.txt", f"Southwind note {n}: Southwind and the merger. ".encode() * 3)
    w.h.drain()
    assert order() == before
    hits = w.h.container.retriever._keyword_hits(['"northwind"', '"southwind"'], {*range(1, 99)}, 50)
    assert len(hits) > 2  # the words do occur elsewhere


def test_document_deleted_while_its_replacement_is_read(w, monkeypatch):
    real = documents_service.stage_upload

    def slow(*args):
        staged = real(*args)
        w.h.user("admin").delete(f"/api/v1/documents/{w.ids['D1']}")
        return staged

    monkeypatch.setattr(documents_service, "stage_upload", slow)
    response = w.h.user("alice").post(
        f"/api/v1/documents/{w.ids['D1']}/replace", files={"file": ("new.txt", b"some other text " * 9)}
    )
    assert response.status_code == 404


def test_vector_store_that_ignores_the_filter(w, monkeypatch):
    private = w.chunks["D1"][0]
    monkeypatch.setattr(w.h.container.store, "query", lambda *_: [VectorHit(private, w.ids["D1"], 0.0)])
    assert found(w.search("carol", QUESTION["D1"])) <= {w.ids["D3"]}
    answer = w.ask("carol", "D1")
    assert answer.final["status"] == "ABSTAINED"
    # A store that lies about the document as well is caught by the chunk's own record.
    monkeypatch.setattr(w.h.container.store, "query", lambda *_: [VectorHit(private, w.ids["D3"], 0.0)])
    assert found(w.search("carol", QUESTION["D1"])) <= {w.ids["D3"]}


def test_uploading_the_same_file_tells_nothing(w):
    mine = w.h.upload("carol", "copy.pdf", pdf_bytes(TEXT["D3"]))
    response = w.h.user("carol").post(
        "/api/v1/documents", files=[("files", ("guess.pdf", pdf_bytes(TEXT["D1"])))]
    )
    w.readers["D1"].add("carol")  # from here on it is also their own text
    assert response.status_code == 202
    assert mine != w.ids["D3"]


async def test_event_stream_follows_access(w, monkeypatch):
    monkeypatch.setattr("app.services.document_events.INTERVAL_SECONDS", 0.01)
    bob = document_events(w.h.container.db, w.h.user_id("bob"), lambda: True)
    carol = document_events(w.h.container.db, w.h.user_id("carol"), lambda: True)
    assert "connected" in await anext(bob)
    assert "connected" in await anext(carol)
    w.share("D2", "PRIVATE")
    w.share("D1", "SHARED", "bob")
    w.readers |= {"D1": {"alice", "bob"}, "D2": {"alice"}}
    text = await anext(bob) + await anext(bob)
    assert f'"id": {w.ids["D2"]}' in text
    assert "document.removed" in text
    assert "titleD2" not in text
    assert "titleD1" in text
    assert 'shared_with": null' in text  # who else can read it is the owner's business
    w.share("D3", "PRIVATE")
    event = await anext(carol)  # nothing about D1 and D2 came before this
    assert event == f'event: document.removed\ndata: {{"id": {w.ids["D3"]}}}\n\n'
    await bob.aclose()
    await carol.aclose()


def test_content_reaches_neither_the_log_nor_the_audit(w, caplog):
    with caplog.at_level(logging.DEBUG, logger="app"):
        w.ask("alice", "D1")
        w.search("alice", CANARY["D1"])
        w.h.llm.available = False
        w.ask("alice", "D1")
        w.h.user("carol").get(f"/api/v1/documents/{w.ids['D1']}")
    with w.h.container.db.read() as session:
        audit = " ".join(str(entry.detail_json) for entry in session.scalars(select(AuditEntry)))
    for text in (caplog.text, audit):
        assert CANARY["D1"] not in text
        assert "Northwind" not in text
        assert "titleD1" not in text


def test_deactivated_reader_loses_access(w):
    bob = w.h.user_id("bob")
    w.h.user("admin").patch(f"/api/v1/users/{bob}", json={"is_active": False})
    assert w.get("bob", f"/documents/{w.ids['D2']}").status_code == 401


# --- the sharing endpoint itself ---


def test_sharing_is_stored_audited_and_shown_to_the_owner_only(w):
    shared = w.share("D1", "SHARED", "carol", "bob")
    assert [p["display_name"] for p in shared["shared_with"]] == ["Bob", "Carol"]
    w.readers["D1"] = {"alice", "bob", "carol"}
    path = f"/documents/{w.ids['D1']}"
    assert w.get("alice", path).json()["shared_with"] == shared["shared_with"]
    assert w.get("bob", path).json()["shared_with"] is None
    w.share("D1", "SHARED", "carol", "bob")  # no change, no second entry
    with w.h.container.db.read() as session:
        rows = session.scalars(
            select(AuditEntry).where(
                AuditEntry.action == "DOCUMENT_SHARING_CHANGED", AuditEntry.entity_id == w.ids["D1"]
            )
        ).all()
        assert [json.loads(row.detail_json) for row in rows] == [
            {"from": "PRIVATE", "to": "SHARED", "user_ids": sorted(map(w.h.user_id, ("bob", "carol")))}
        ]


def test_readers_do_not_notice_other_readers(w):
    path = f"/documents/{w.ids['D2']}"
    before = w.get("bob", path).json()
    w.share("D2", "SHARED", "bob", "carol")
    assert w.get("bob", path).json() == before


def test_old_grants_do_not_come_back(w):
    assert w.share("D2", "ALL", "bob")["shared_with"] == []  # names count for SHARED only
    w.readers["D2"] |= {"carol", "admin"}
    w.share("D2", "SHARED")
    w.readers["D2"] = {"alice"}
    assert w.get("bob", f"/documents/{w.ids['D2']}").status_code == 404


def test_sharing_input_is_validated(w):
    url = f"/api/v1/documents/{w.ids['D1']}/sharing"
    alice = w.h.user("alice")
    carol = w.h.user_id("carol")
    w.h.user("admin").patch(f"/api/v1/users/{carol}", json={"is_active": False})
    for body in (
        {"visibility": "SHARED", "user_ids": [w.h.user_id("alice")]},
        {"visibility": "SHARED", "user_ids": [999_999]},
        {"visibility": "SHARED", "user_ids": [carol]},
        {"visibility": "PUBLIC", "user_ids": []},
        {"visibility": "SHARED", "user_ids": ["x"]},
        {"visibility": "SHARED", "user_ids": [True]},
        {"visibility": "SHARED", "user_ids": [str(w.h.user_id("bob"))]},
        {"visibility": "SHARED", "user_ids": [], "owner_id": 1},
        {"user_ids": []},
    ):
        response = alice.put(url, json=body)
        assert response.status_code == 400, body
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert w.get("alice", f"/documents/{w.ids['D1']}").json()["visibility"] == "PRIVATE"


# --- grounding indicators (milestone M4) ---


def test_grounding_and_spreadsheet_notice(h):
    rows = [["Team", "Budget"], *[[f"Team {n}", 1000 + n] for n in range(20)]]
    h.upload("alice", "budgets.xlsx", xlsx_bytes(rows))
    h.drain()
    h.llm.reply = "Team 3 has a budget of 1003 [1]. Team 4 has a budget of 9999 [1]. Budgets are generous."
    final = h.ask("alice", "What is the total budget of Team 3 and Team 4?").final
    assert final["grounding"]["sentences"] == 3
    assert final["grounding"]["uncited"] == 1
    assert final["grounding"]["weak"] >= 1  # 9999 is in no source
    assert "LocalMind does not calculate totals" in final["content"]


def test_administrator_cannot_manage_what_is_gone(h):
    document_id = h.upload(
        "alice", "a.txt", b"A short note about nothing in particular, long enough to be kept."
    )
    admin = h.user("admin")
    assert admin.delete(f"/api/v1/documents/{document_id + 1}").status_code == 404
    assert admin.delete(f"/api/v1/documents/{document_id}").status_code == 202
    # Still being deleted in the background: for everybody it no longer exists.
    assert admin.delete(f"/api/v1/documents/{document_id}").status_code == 404
