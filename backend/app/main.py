"""Application factory. Run with `uvicorn app.main:app`."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from app.api.v1 import api_router
from app.config import Settings
from app.container import Container
from app.errors import install_error_handlers
from app.logging_config import configure_logging
from app.security import RequestContextMiddleware


def create_app(container: Container) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await container.start()
        try:
            yield
        finally:
            await container.stop()

    app = FastAPI(
        title="LocalMind",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None,  # Swagger UI loads its assets from a CDN
        redoc_url=None,
        openapi_url=None,
    )
    app.state.container = container
    install_error_handlers(app)
    app.include_router(api_router)
    settings = container.settings
    app.add_middleware(
        RequestContextMiddleware,
        max_upload_bytes=lambda: (
            container.runtime.get().max_upload_mb * 1024 * 1024 * settings.max_upload_files + 1_000_000
        ),
        is_signed_in=container.users.is_signed_in,
    )
    return app


def __getattr__(name: str) -> Any:
    """Build the real application on first access, so importing this module has no side effects."""
    if name != "app":
        raise AttributeError(name)
    settings = Settings()
    configure_logging(settings.log_level)
    instance = create_app(Container(settings))
    globals()["app"] = instance
    return instance
