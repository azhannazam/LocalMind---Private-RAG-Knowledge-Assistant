"""Keyword ranking over the documents one user may read (TSD 9.5.1).

SQLite's own `bm25()` weighs words by their frequency in the whole index. The order of a user's results
would then tell whether a word occurs in documents they cannot read. So FTS5 only finds the matches, and
every statistic used for the ranking is computed from the allowed documents.
"""

import heapq
import json
import math
import sqlite3
from contextlib import closing

from sqlalchemy import text
from sqlalchemy.orm import Session

K1, B = 1.2, 0.75

# `json_each` takes an allow-list of any length as one bound parameter.
_MATCHES = text(
    """SELECT c.id FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
       WHERE chunks_fts MATCH :query AND c.document_id IN (SELECT value FROM json_each(:allowed))"""
)
# Answered from an index alone: reading the rows would load the text of every passage.
_LENGTHS = "SELECT id, token_count FROM chunks WHERE document_id IN (SELECT value FROM json_each(?))"
_COUNTS = "SELECT doc, count(*) FROM chunks_terms WHERE term = ? GROUP BY doc"
_PHRASE = text("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH :query")
_POSITIONS = text(
    """SELECT doc, offset FROM chunks_terms
       WHERE term = :token AND doc IN (SELECT value FROM json_each(:ids))"""
)


def _tokens(terms: list[str]) -> dict[str, list[str]]:
    """The words FTS5 makes of each term: `"pol-fin-017"` becomes pol, fin and 017; endings are cut."""
    with closing(sqlite3.connect(":memory:")) as scratch:
        scratch.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize='porter unicode61')")  # as chunks_fts
        scratch.execute("CREATE VIRTUAL TABLE v USING fts5vocab(t, instance)")
        scratch.executemany("INSERT INTO t(rowid, x) VALUES (?, ?)", enumerate(terms))
        tokens: dict[str, list[str]] = {term: [] for term in terms}
        for row, token in scratch.execute("SELECT doc, term FROM v ORDER BY doc, offset"):
            tokens[terms[row]].append(token)
    return tokens


def _pairs(session: Session, query: str, value: str) -> dict[int, int]:
    """Straight from the driver: these results have tens of thousands of rows."""
    with closing(session.connection().connection.cursor()) as cursor:
        cursor.execute(query, (value,))
        return dict(cursor.fetchall())


def _counts(session: Session, term: str, tokens: list[str]) -> dict[int, int]:
    """How often each chunk contains the term, over the whole index."""
    if len(tokens) == 1:
        return _pairs(session, _COUNTS, tokens[0])
    ids = json.dumps(list(session.scalars(_PHRASE, {"query": term})))
    starts: dict[int, set[int]] = {}
    for index, token in enumerate(tokens):
        places: dict[int, set[int]] = {}
        for row in session.execute(_POSITIONS, {"token": token, "ids": ids}):
            places.setdefault(row.doc, set()).add(row.offset - index)
        starts = places if index == 0 else {i: starts[i] & places[i] for i in starts.keys() & places.keys()}
    return {chunk_id: len(found) for chunk_id, found in starts.items() if found}


def matches(session: Session, query: str, allowed: set[int]) -> set[int]:
    return set(session.scalars(_MATCHES, {"query": query, "allowed": json.dumps(sorted(allowed))}))


def rank(session: Session, terms: list[str], allowed: set[int], limit: int) -> list[tuple[int, float]]:
    """Chunk IDs with their BM25 score, best first. `terms` are quoted FTS5 phrases."""
    if limit <= 0:
        return []
    lengths = _pairs(session, _LENGTHS, json.dumps(sorted(allowed)))
    if not lengths:
        return []
    average = sum(lengths.values()) / len(lengths)
    tokens = _tokens(terms)
    scores: dict[int, float] = {}
    for term in terms:
        counts = {i: n for i, n in _counts(session, term, tokens[term]).items() if i in lengths}
        weight = math.log(1 + (len(lengths) - len(counts) + 0.5) / (len(counts) + 0.5))
        for chunk_id, count in counts.items():
            length = lengths[chunk_id] / average
            score = weight * count * (K1 + 1) / (count + K1 * (1 - B + B * length))
            scores[chunk_id] = scores.get(chunk_id, 0.0) + score
    return heapq.nsmallest(limit, scores.items(), key=lambda item: (-item[1], item[0]))
