"""Append-only, hash-chained audit log (FR-AL-1/2). Never receives document or chat text."""

import hashlib
import json
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from app.models import AuditEntry, User
from app.timeutil import utcnow_iso

GENESIS = "0" * 64


def _hash(prev_hash: str, fields: list[Any]) -> str:
    payload = json.dumps([prev_hash, *fields], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _fields(entry: AuditEntry) -> list[Any]:
    return [
        entry.occurred_at, entry.actor_type, entry.actor_user_id, entry.action,
        entry.entity_type, entry.entity_id, entry.detail_json,
    ]  # fmt: skip


def record(
    session: Session,
    action: str,
    entity_type: str,
    entity_id: int | None = None,
    *,
    actor_id: int | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Call inside `Database.write()`: the write lock keeps the chain linear."""
    session.flush()
    previous = session.scalar(select(AuditEntry.entry_hash).order_by(AuditEntry.id.desc()).limit(1))
    entry = AuditEntry(
        occurred_at=utcnow_iso(),
        actor_type="USER" if actor_id else "SYSTEM",
        actor_user_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        detail_json=json.dumps(detail, sort_keys=True) if detail else None,
        prev_hash=previous or GENESIS,
        entry_hash="",
    )
    entry.entry_hash = _hash(entry.prev_hash, _fields(entry))
    session.add(entry)
    session.flush()


def verify_chain(session: Session) -> bool:
    """Finds entries that were changed, or removed from between others. The chain alone cannot tell
    whether the newest entries are missing."""
    previous = GENESIS
    for entry in session.scalars(select(AuditEntry).order_by(AuditEntry.id)):
        if entry.prev_hash != previous or entry.entry_hash != _hash(previous, _fields(entry)):
            return False
        previous = entry.entry_hash
    return True


def entries(
    session: Session, *, action: str | None, actor_id: int | None, offset: int, limit: int
) -> tuple[list[tuple[AuditEntry, str | None]], int]:
    """Newest first, with the name of the person who acted."""
    conditions: list[ColumnElement[bool]] = []
    if action:
        conditions.append(AuditEntry.action == action)
    if actor_id:
        conditions.append(AuditEntry.actor_user_id == actor_id)
    total = session.scalar(select(func.count(AuditEntry.id)).where(*conditions)) or 0
    rows = session.execute(
        select(AuditEntry, User.display_name)
        .outerjoin(User, User.id == AuditEntry.actor_user_id)
        .where(*conditions)
        .order_by(AuditEntry.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return [(entry, name) for entry, name in rows], total
