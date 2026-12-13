"""Application errors and their single JSON representation."""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.logging_config import request_id_var


class AppError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: list[Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or []
        self.headers = headers


def not_found() -> AppError:
    """Same body for "does not exist" and "not permitted" (FR-AC-6)."""
    return AppError(404, "NOT_FOUND", "Not found.")


def forbidden(message: str = "You do not have permission to do this.") -> AppError:
    return AppError(403, "FORBIDDEN", message)


def error_body(code: str, message: str, details: list[Any] | None = None) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or [],
            "request_id": request_id_var.get(),
        }
    }


_HTTP_CODES = {401: "NOT_AUTHENTICATED", 403: "FORBIDDEN", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


def install_error_handlers(app: FastAPI) -> None:
    """Unexpected exceptions are handled by `RequestContextMiddleware`, where the request ID is known."""

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(error_body(exc.code, exc.message, exc.details), exc.status, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # `input` is dropped: it would echo passwords or question text back.
        details = [{"field": ".".join(map(str, e["loc"][1:])), "message": e["msg"]} for e in exc.errors()]
        return JSONResponse(error_body("VALIDATION_ERROR", "The request is not valid.", details), 400)

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException) -> JSONResponse:
        if exc.detail == "FILE_TOO_LARGE":
            text = "The request is larger than the configured limit."
            return JSONResponse(error_body("FILE_TOO_LARGE", text), 400)
        fallback = "VALIDATION_ERROR" if exc.status_code < 500 else "INTERNAL_ERROR"
        message = "Not found." if exc.status_code == 404 else "The request could not be processed."
        return JSONResponse(error_body(_HTTP_CODES.get(exc.status_code, fallback), message), exc.status_code)
