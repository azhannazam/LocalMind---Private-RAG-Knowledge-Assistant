"""Hybrid retrieval: vector + keyword search, rank fusion, relevance gate (TSD 9.5)."""

import asyncio
from collections.abc import Collection

from sqlalchemy import select

from app.access import control as access
from app.db import Database
from app.embedding.base import Embedder
from app.errors import AppError
from app.index.chroma_store import VectorHit, VectorStore
from app.ingestion.locations import location_label
from app.models import Chunk, Document
from app.rag import keyword_search
from app.rag.context import assemble_context
from app.rag.keywords import quoted_terms, strong_match_query
from app.rag.rerank import Reranker
from app.rag.types import Candidate, Retrieval
from app.services.settings import RuntimeConfig

RERANK_LIMIT = 20
LARGE_ALLOW_LIST = 5000
STRONG_LIMIT = 20  # one that is still readable is enough


def rrf_scores(rankings: list[list[int]], k: int) -> dict[int, float]:
    """Reciprocal rank fusion: score = Σ 1 / (k + rank)."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return scores


def index_mismatch() -> AppError:
    """The model behind the configured name changed (E9): its vectors cannot be compared any more."""
    return AppError(
        503,
        "REINDEX_REQUIRED",
        "Search is paused because the index does not fit the embedding model."
        " An administrator has to rebuild the index.",
    )


class Retriever:
    def __init__(self, db: Database, store: VectorStore, embedder: Embedder, reranker: Reranker) -> None:
        self.db = db
        self.store = store
        self.embedder = embedder
        self.reranker = reranker

    async def retrieve(
        self, user_id: int, question: str, scope: Collection[int] | None, config: RuntimeConfig
    ) -> Retrieval:
        """Ranked candidates plus the numbered sources for the prompt."""
        retrieval, best_similarity, strong = await self._search(user_id, question, scope, config)
        if retrieval.reason:
            return retrieval
        if not retrieval.candidates or (best_similarity < config.min_vector_similarity and not strong):
            retrieval.reason = "NO_RELEVANT_CONTEXT"
            return retrieval
        retrieval.sources = assemble_context(
            retrieval.candidates, config.context_top_k, config.context_token_budget
        )
        return retrieval

    async def search(
        self, user_id: int, question: str, scope: Collection[int] | None, config: RuntimeConfig
    ) -> list[Candidate]:
        """Ranking only: no relevance gate, no context assembly."""
        retrieval, _, _ = await self._search(user_id, question, scope, config)
        return retrieval.candidates

    async def _search(
        self, user_id: int, question: str, scope: Collection[int] | None, config: RuntimeConfig
    ) -> tuple[Retrieval, float, bool]:
        allowed = await asyncio.to_thread(self._allowed, user_id, scope)
        if not allowed:
            return Retrieval(reason="NO_DOCUMENTS"), 0.0, False

        model = self.embedder.model_name
        vector = await self.embedder.embed_query(question)
        searches = asyncio.gather(
            asyncio.to_thread(self._vector_hits, vector, allowed, config.retrieval_vector_k),
            asyncio.to_thread(
                self._keyword_hits, quoted_terms(question), allowed, config.retrieval_keyword_k
            ),
            asyncio.to_thread(
                self._strong_match,
                strong_match_query(question) if config.retrieval_keyword_k else None,
                allowed,
            ),
        )
        try:
            vector_hits, keyword_hits, strong = await searches
        except Exception:
            if model == self.embedder.model_name:
                raise
        if model != self.embedder.model_name:  # re-indexing switched the model in this very moment
            return await self._search(user_id, question, scope, config)
        scores = rrf_scores([[h.chunk_id for h in vector_hits], [i for i, _ in keyword_hits]], config.rrf_k)
        candidates = await asyncio.to_thread(self._load, user_id, set(scores), allowed)
        for rank, hit in enumerate(vector_hits, start=1):
            if found := candidates.get(hit.chunk_id):
                found.vector_rank, found.vector_distance = rank, hit.distance
        for rank, (chunk_id, bm25) in enumerate(keyword_hits, start=1):
            if found := candidates.get(chunk_id):
                found.keyword_rank, found.bm25_score = rank, bm25
        for candidate in candidates.values():
            candidate.rrf_score = scores[candidate.chunk_id]
        ranked = sorted(candidates.values(), key=lambda c: (-c.rrf_score, c.vector_rank or 10**6, c.chunk_id))
        if config.rerank_enabled:
            ranked = await self._rerank(question, ranked)
        # Similarity counts only for chunks that survived the access re-check.
        best = max((1 - c.vector_distance for c in ranked if c.vector_distance is not None), default=0.0)
        strong_readable = bool(await asyncio.to_thread(self._load, user_id, strong, allowed))
        return Retrieval(candidates=ranked), best, strong_readable

    def _allowed(self, user_id: int, scope: Collection[int] | None) -> set[int]:
        with self.db.read() as session:
            allowed = access.readable_document_ids(session, user_id)
        return allowed if scope is None else allowed & set(scope)

    def _vector_hits(self, vector: list[float], allowed: set[int], limit: int) -> list[VectorHit]:
        if self.store.dimension() not in (None, len(vector)):
            raise index_mismatch()
        if len(allowed) > LARGE_ALLOW_LIST:
            hits = self.store.query(vector, limit * 10, None)
            return [hit for hit in hits if hit.document_id in allowed][:limit]
        return self.store.query(vector, limit, sorted(allowed))

    def _keyword_hits(self, terms: list[str], allowed: set[int], limit: int) -> list[tuple[int, float]]:
        with self.db.read() as session:
            return keyword_search.rank(session, terms, allowed, limit)

    def _strong_match(self, query: str | None, allowed: set[int]) -> set[int]:
        if query is None:
            return set()
        with self.db.read() as session:
            return set(sorted(keyword_search.matches(session, query, allowed))[:STRONG_LIMIT])

    def _load(self, user_id: int, chunk_ids: set[int], allowed: set[int]) -> dict[int, Candidate]:
        """Read the chunks, checking access a second time against the current state (BR-1)."""
        if not chunk_ids:
            return {}
        with self.db.read() as session:
            readable = access.readable_document_ids(session, user_id) & allowed
            rows = session.execute(
                select(Chunk, Document.title, Document.file_type)
                .join(Document, Document.id == Chunk.document_id)
                .where(Chunk.id.in_(chunk_ids))
            ).all()
        return {
            chunk.id: Candidate(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=title,
                file_type=file_type,
                chunk_index=chunk.chunk_index,
                content_type=chunk.content_type,
                text=chunk.text,
                token_count=chunk.token_count,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section_path=chunk.section_path,
                sheet_name=chunk.sheet_name,
                row_start=chunk.row_start,
                row_end=chunk.row_end,
                location_label=location_label(chunk),
            )
            for chunk, title, file_type in rows
            if chunk.document_id in readable
        }

    async def _rerank(self, question: str, ranked: list[Candidate]) -> list[Candidate]:
        head, rest = ranked[:RERANK_LIMIT], ranked[RERANK_LIMIT:]
        scores = await self.reranker.score(question, [c.text for c in head]) if head else None
        if scores is None:
            return ranked
        for candidate, score in zip(head, scores, strict=True):
            candidate.rerank_score = score
        return sorted(head, key=lambda c: -(c.rerank_score or 0.0)) + rest
