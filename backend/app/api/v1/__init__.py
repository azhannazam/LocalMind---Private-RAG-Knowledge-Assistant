from fastapi import APIRouter

from app.api.v1 import admin, auth, chat, chunks, documents, evaluation, system

api_router = APIRouter(prefix="/api/v1")
for module in (system, auth, documents, chunks, chat, admin, evaluation):
    api_router.include_router(module.router)
