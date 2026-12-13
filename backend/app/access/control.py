"""The only place that decides who may read or change a document (TSD 6.5, 9.8).

Every path that returns document content calls one of these functions. Nothing here caches: a
visibility change applies to the next call.
"""

from sqlalchemy import ColumnElement, and_, exists, or_, select
from sqlalchemy.orm import Session

from app.errors import forbidden, not_found
from app.models import Document, DocumentPermission


def readable_clause(user_id: int) -> ColumnElement[bool]:
    """The definition of "can read", as an SQL condition on `documents`.

    Roles are deliberately not an input: administrators get no extra read access (FR-AU-3).
    """
    shared_with_user = exists().where(
        DocumentPermission.document_id == Document.id, DocumentPermission.user_id == user_id
    )
    return and_(
        Document.status != "DELETING",
        or_(
            Document.owner_id == user_id,
            Document.visibility == "ALL",
            and_(Document.visibility == "SHARED", shared_with_user),
        ),
    )


def readable_document_ids(session: Session, user_id: int) -> set[int]:
    """Documents whose content may be searched for this user (status READY only, BR-4)."""
    statement = select(Document.id).where(Document.status == "READY", readable_clause(user_id))
    return set(session.scalars(statement))


def visible_document_ids(session: Session, user_id: int, document_ids: set[int]) -> set[int]:
    """Subset of `document_ids` the user may see, regardless of ingestion status."""
    if not document_ids:
        return set()
    readable = set(session.scalars(select(Document.id).where(readable_clause(user_id))))
    return readable & document_ids


def require_readable(session: Session, user_id: int, document_id: int) -> Document:
    document = session.scalar(select(Document).where(Document.id == document_id, readable_clause(user_id)))
    if document is None:
        raise not_found()
    return document


def require_owner(session: Session, user_id: int, document_id: int) -> Document:
    """404 when the user cannot even read it; 403 when they can read but do not own it."""
    document = require_readable(session, user_id, document_id)
    if document.owner_id != user_id:
        raise forbidden("Only the owner can change this document.")
    return document


def require_manageable(session: Session, user_id: int, role: str, document_id: int) -> Document:
    """Owner or administrator: housekeeping (delete, re-ingest) that reveals no content."""
    if role == "admin":
        document = session.get(Document, document_id)
        if document is None or document.status == "DELETING":
            raise not_found()
        return document
    return require_owner(session, user_id, document_id)
