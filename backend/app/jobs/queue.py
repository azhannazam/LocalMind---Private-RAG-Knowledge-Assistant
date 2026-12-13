"""Enqueueing. Call inside the transaction that creates the work, so neither exists without the other."""

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Job
from app.timeutil import utcnow_iso


def enqueue(session: Session, job_type: str, payload: dict[str, Any], max_attempts: int = 3) -> Job:
    now = utcnow_iso()
    job = Job(
        job_type=job_type,
        payload_json=json.dumps(payload),
        max_attempts=max_attempts,
        run_after=now,
        created_at=now,
    )
    session.add(job)
    session.flush()
    return job


def active_document_ids(session: Session) -> set[int]:
    """Documents a waiting or running job will take care of."""
    active = select(Job.payload_json).where(Job.status.in_(("QUEUED", "RUNNING")))
    payloads = (json.loads(payload) for payload in session.scalars(active))
    return {payload["document_id"] for payload in payloads if "document_id" in payload}
