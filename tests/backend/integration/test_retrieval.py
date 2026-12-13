import asyncio

import pytest
from sqlalchemy import text as sql

from app.index.chroma_store import VectorHit
from app.rag import keyword_search
from tests.backend.files import docx_bytes, pdf_bytes, xlsx_bytes
from tests.fakes.fake_embedder import FakeEmbedder

PAY = "Supplier payments require two approvals from the manager and the finance officer.\n"
CODE = "The reference of the archive rule is POL-FIN-017 and it applies to all paper records.\n"
TRAVEL = "Employees book hotels through the travel desk at least ten days before departure.\n"


def retrieve(h, username, question, scope=None, **changes):
    config = h.container.runtime.get().model_copy(update=changes)
    return asyncio.run(h.container.retriever.retrieve(h.user_id(username), question, scope, config))


def titles(retrieval):
    return [s.document_title for s in retrieval.sources]


@pytest.fixture
def library(h):
    ids = {
        name: h.upload("alice", f"{name}.pdf", pdf_bytes(text * 2))
        for name, text in {"payments": PAY, "archive": CODE, "travel": TRAVEL}.items()
    }
    h.drain()
    return ids


def test_hybrid_ranking_puts_the_best_document_first(h, library):
    result = retrieve(h, "alice", "Who gives the approvals for supplier payments?")
    assert result.reason is None
    assert titles(result)[0] == "payments"
    best = result.candidates[0]
    assert best.vector_rank == best.keyword_rank == 1
    assert best.rrf_score == pytest.approx(2 / 61)


def test_exact_code_is_found_despite_low_similarity(h, library):
    result = retrieve(h, "alice", "POL-FIN-017", min_vector_similarity=0.99)
    assert result.reason is None
    assert titles(result)[0] == "archive"


def test_unrelated_question_stops_at_the_gate(h, library):
    result = retrieve(h, "alice", "Which planet has rings?")
    assert result.reason == "NO_RELEVANT_CONTEXT"
    assert result.sources == []


def test_scope_and_missing_documents(h, library):
    result = retrieve(h, "alice", "supplier payments approvals manager", scope=[library["travel"]])
    assert {c.document_id for c in result.candidates} <= {library["travel"]}
    assert retrieve(h, "alice", "payments", scope=[99999]).reason == "NO_DOCUMENTS"
    h.user("bob")
    assert retrieve(h, "bob", "supplier payments").reason == "NO_DOCUMENTS"


def test_only_ready_documents_are_searched(h, library):
    h.upload(
        "alice", "new.pdf", pdf_bytes("Supplier payments are discussed here, but this is not indexed yet.\n")
    )
    assert "new" not in titles(retrieve(h, "alice", "supplier payments approvals"))


def test_large_allow_list_is_filtered_after_the_query(h, library, monkeypatch):
    mine = h.upload(
        "bob", "mine.pdf", pdf_bytes("Bob notes that supplier payments need a signature first.\n")
    )
    h.drain()
    monkeypatch.setattr("app.rag.retriever.LARGE_ALLOW_LIST", 0)
    result = retrieve(h, "bob", "supplier payments approvals")
    assert {c.document_id for c in result.candidates} == {mine}


def test_leaking_vector_store_is_caught_by_the_second_check(h, library, monkeypatch):
    h.upload(
        "bob", "mine.pdf", pdf_bytes("Bob keeps notes about gardening and tomatoes in his greenhouse.\n")
    )
    h.drain()
    with h.container.db.read() as session:
        from app.models import Chunk

        foreign = session.query(Chunk).filter(Chunk.document_id == library["payments"]).first()
    monkeypatch.setattr(
        h.container.store, "query", lambda *_: [VectorHit(foreign.id, library["payments"], 0.0)]
    )
    result = retrieve(h, "bob", "supplier payments approvals")
    assert result.candidates == []
    assert result.reason == "NO_RELEVANT_CONTEXT"


def test_reranker_reorders_and_falls_back(make_harness):
    class Reranker:
        answer = None

        async def score(self, question, texts):
            return self.answer and [float("travel" in text) for text in texts]

    reranker = Reranker()
    h = make_harness(reranker=reranker, embedder=FakeEmbedder())
    for name, text in {"payments": PAY, "travel": TRAVEL}.items():
        h.upload("alice", f"{name}.pdf", pdf_bytes(text))
    h.drain()
    question = "supplier payments approvals"
    assert titles(retrieve(h, "alice", question, rerank_enabled=True))[0] == "payments"
    reranker.answer = True
    reranked = retrieve(h, "alice", question, rerank_enabled=True)
    assert titles(reranked)[0] == "travel"
    assert reranked.candidates[0].rerank_score == 1.0


def test_search_endpoint(h, library):
    xlsx = h.upload(
        "alice",
        "limits.xlsx",
        xlsx_bytes([["Role", "Limit"], ["Manager", 5000], ["Finance director", 50000]]),
    )
    h.drain()
    alice = h.user("alice")
    body = alice.post("/api/v1/search", json={"query": "manager limit 5000", "top_k": 2}).json()
    assert len(body["results"]) == 2
    first = body["results"][0]
    assert first["document_id"] == xlsx
    assert set(first) == {
        "chunk_id", "document_id", "document_title", "location_label", "text",
        "vector_rank", "keyword_rank", "rrf_score", "rerank_score",
    }  # fmt: skip
    assert alice.post("/api/v1/search", json={"query": "  "}).json()["error"]["code"] == "EMPTY_QUESTION"
    assert alice.post("/api/v1/search", json={"query": '" OR * NEAR('}).status_code == 200
    h.embedder.available = False
    down = alice.post("/api/v1/search", json={"query": "manager"})
    assert (down.status_code, down.json()["error"]["code"]) == (503, "EMBEDDER_UNAVAILABLE")


def test_docx_location_reaches_the_source(h):
    h.upload("alice", "guide.docx", docx_bytes())
    h.drain()
    result = retrieve(h, "alice", "payment approval rules", min_vector_similarity=0.0)
    assert all(s.location_label for s in result.sources)


def test_words_are_counted_as_fts5_marks_them(h):
    """Counting from positions must agree with FTS5's own `highlight`: endings, accents, codes, overlaps."""
    texts = [
        "Payments: the payment was paid. Paying twice? payment, PAYMENT!",
        "POL-FIN-017 replaces pol fin 017 but not pol-017-fin or 017.",
        "Café and cafe; résumé. 12.5 percent, 12 5, 5 12, and some more words.",
        "fin pol fin fin 017 pol_fin_017, a list of codes without any meaning",
    ]
    for number, text in enumerate(texts):
        h.upload("alice", f"{number}.txt", text.encode())
    h.drain()
    terms = ['"payment"', '"paying"', '"pol-fin-017"', '"fin"', '"cafe"', '"résumé"', '"12.5"', '"absent"']
    marks = sql(
        "SELECT rowid, highlight(chunks_fts, 0, char(1), '') FROM chunks_fts WHERE chunks_fts MATCH :term"
    )
    with h.container.db.read() as session:
        tokens = keyword_search._tokens(terms)
        assert tokens['"pol-fin-017"'] == ["pol", "fin", "017"]
        for term in terms:
            expected = {row[0]: row[1].count("\x01") for row in session.execute(marks, {"term": term})}
            assert keyword_search._counts(session, term, tokens[term]) == expected, term
            assert bool(expected) == (term != '"absent"'), term


def test_the_best_passage_wins_however_many_others_match(h):
    """Hundreds of old passages name the word once; the newest one is about it."""
    h.container.runtime._environment.update(chunk_target_tokens=50, chunk_max_tokens=100)
    h.container.runtime._environment.update(chunk_overlap_tokens=0)
    for number in range(3):
        rows = "\n\n".join(f"Note {number}-{i}: one payment among many other matters." for i in range(400))
        h.upload("alice", f"old{number}.txt", rows.encode())
    newest = h.upload("alice", "new.txt", b"Payment rules. " + b"A payment follows the payment plan. " * 5)
    h.drain()
    with h.container.db.read() as session:
        ids = set(session.scalars(sql("SELECT id FROM documents")))
        assert session.scalar(sql("SELECT count(*) FROM chunks")) > 250
        best, _ = keyword_search.rank(session, ['"payment"'], ids, 5)[0]
        assert session.scalar(sql("SELECT document_id FROM chunks WHERE id = :id"), {"id": best}) == newest


def test_without_keyword_search_a_code_does_not_open_the_gate(h, library):
    changes = {"min_vector_similarity": 0.99, "retrieval_keyword_k": 0}
    assert retrieve(h, "alice", "POL-FIN-017", **changes).reason == "NO_RELEVANT_CONTEXT"


def test_a_mention_counts_more_in_a_short_passage(h):
    long = "The payment is named here once. " + "Other matters fill the rest of this long passage. " * 20
    h.upload("alice", "long.txt", long.encode())
    short = h.upload("alice", "short.txt", b"The payment is named here once, and little else is said.")
    h.drain()
    with h.container.db.read() as session:
        ids = set(session.scalars(sql("SELECT id FROM documents")))
        (first, better), (_, worse) = keyword_search.rank(session, ['"payment"'], ids, 5)
        assert session.scalar(sql("SELECT document_id FROM chunks WHERE id = :id"), {"id": first}) == short
    assert better > worse
