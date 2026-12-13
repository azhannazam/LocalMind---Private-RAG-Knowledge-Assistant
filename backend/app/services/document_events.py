"""Live ingestion status for one user.

Polling SQLite once a second keeps this correct by construction: every tick applies the current
access rules, so a revoked document disappears from the stream like from any other request.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from typing import Any

from sqlalchemy import case, func, select

from app.access import control as access
from app.db import Database
from app.models import Document, DocumentPermission
from app.schemas.documents import DocumentOut
from app.sse import sse

INTERVAL_SECONDS = 1.0
PING_EVERY = 5  # an event, not a comment: the browser uses it to notice a dead connection


def _versions(db: Database, user_id: int) -> dict[int, tuple[Any, ...]]:
    people = (
        select(func.group_concat(DocumentPermission.user_id))
        .where(DocumentPermission.document_id == Document.id)
        .correlate(Document)
        .scalar_subquery()
    )
    columns = (
        Document.id,
        Document.status,
        Document.progress,
        Document.updated_at,
        Document.visibility,
        case((Document.owner_id == user_id, people)).label("people"),  # the owner's business only
    )
    with db.read() as session:
        rows = session.execute(select(*columns).where(access.readable_clause(user_id)))
        return {row.id: tuple(row) for row in rows}


def _changed(db: Database, user_id: int, ids: set[int]) -> list[dict[str, Any]]:
    with db.read() as session:
        rows = session.scalars(select(Document).where(Document.id.in_(ids), access.readable_clause(user_id)))
        return [DocumentOut.build(row, user_id).model_dump() for row in rows]


async def document_events(db: Database, user_id: int, is_signed_in: Callable[[], bool]) -> AsyncIterator[str]:
    """Ends as soon as the session does: after a sign-out, a password change or a deactivation."""
    known = await asyncio.to_thread(_versions, db, user_id)
    yield sse("connected", {})
    tick = 0
    while True:
        await asyncio.sleep(INTERVAL_SECONDS)
        tick += 1
        if not await asyncio.to_thread(is_signed_in):
            return
        current = await asyncio.to_thread(_versions, db, user_id)
        if ids := {i for i, version in current.items() if known.get(i) != version}:
            for document in await asyncio.to_thread(_changed, db, user_id, ids):
                yield sse("document.updated", document)
        for removed in known.keys() - current.keys():
            yield sse("document.removed", {"id": removed})
        known = current
        if tick % PING_EVERY == 0:
            yield sse("ping", {})
