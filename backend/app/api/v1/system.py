from typing import Any

from fastapi import APIRouter

from app.api.deps import Services

router = APIRouter(tags=["system"])


@router.get("/health")
async def health(services: Services) -> dict[str, Any]:
    return await services.health.check()
