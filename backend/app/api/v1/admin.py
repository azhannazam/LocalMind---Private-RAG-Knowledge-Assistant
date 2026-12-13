"""Administration: settings, search index and audit log."""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import ValidationError

from app.api.deps import Admin, PageParams, Services
from app.clients.ollama import OllamaUnavailable
from app.schemas.admin import AuditCheck, AuditOut, IndexStatus, ReindexIn, RepairOut, SettingsOut
from app.schemas.common import MAX_ID, Page
from app.services import audit
from app.services.evaluation import invalid_settings

router = APIRouter(tags=["admin"])


async def _settings(services: Services) -> SettingsOut:
    try:
        installed = sorted(await services.ollama.list_models())
    except OllamaUnavailable:
        installed = []
    return SettingsOut(
        settings=services.runtime.get(), defaults=services.runtime.defaults(), installed_models=installed
    )


@router.get("/settings")
async def get_settings(_: Admin, services: Services) -> SettingsOut:
    return await _settings(services)


@router.put("/settings")
async def put_settings(body: dict[str, Any], user: Admin, services: Services) -> SettingsOut:
    """Only the settings named in the body change."""
    try:
        services.runtime.update(user.id, body)
    except ValidationError as exc:
        raise invalid_settings(exc) from exc
    return await _settings(services)


@router.get("/admin/index/status")
def index_status(_: Admin, services: Services) -> IndexStatus:
    return services.index.status()


@router.post("/admin/index/reconcile")
def reconcile(user: Admin, services: Services) -> RepairOut:
    return services.index.reconcile(user)


@router.post("/admin/index/reindex", status_code=202)
def reindex(user: Admin, services: Services, body: ReindexIn | None = None) -> IndexStatus:
    services.index.reindex(user, bool(body and body.rechunk))
    return services.index.status()


@router.get("/audit")
def audit_log(
    _: Admin,
    services: Services,
    paging: PageParams,
    action: Annotated[str | None, Query(max_length=50)] = None,
    actor_id: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
) -> Page[AuditOut]:
    with services.db.read() as session:
        rows, total = audit.entries(
            session, action=action, actor_id=actor_id, offset=paging.offset, limit=paging.page_size
        )
    items = [
        AuditOut(
            id=entry.id,
            occurred_at=entry.occurred_at,
            actor=name,
            action=entry.action,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            detail=json.loads(entry.detail_json) if entry.detail_json else None,
        )
        for entry, name in rows
    ]
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)


@router.get("/audit/check")
def check_audit_log(_: Admin, services: Services) -> AuditCheck:
    """Each entry contains the hash of the one before. Missing newest entries cannot be noticed."""
    with services.db.read() as session:
        _rows, total = audit.entries(session, action=None, actor_id=None, offset=0, limit=1)
        return AuditCheck(entries=total, intact=audit.verify_chain(session))
