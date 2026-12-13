"""Password hashing, signed sessions, login throttling and the ASGI security middleware."""

import hashlib
import hmac
import logging
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from threading import Lock
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from itsdangerous import BadSignature, URLSafeTimedSerializer
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.errors import error_body
from app.logging_config import request_id_var

log = logging.getLogger(__name__)

SESSION_COOKIE = "lm_session"
CSRF_HEADER = b"x-requested-with"
CSRF_VALUE = b"localmind"

_hasher = PasswordHasher()  # Argon2id
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Spends the same effort for unknown users, so timing does not reveal account names."""
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


@dataclass(frozen=True)
class SessionToken:
    user_id: int
    session_id: str
    fingerprint: str
    age_seconds: float


class SessionSigner:
    def __init__(self, secret: str, idle_seconds: int) -> None:
        self._serializer = URLSafeTimedSerializer(secret, salt="localmind.session")
        self._secret = secret.encode()
        self.idle_seconds = idle_seconds

    def fingerprint(self, password_hash: str) -> str:
        """Changes with the password, which ends every session opened under the old one."""
        return hmac.new(self._secret, password_hash.encode(), hashlib.sha256).hexdigest()[:16]

    def issue(self, user_id: int, password_hash: str, session_id: str | None = None) -> str:
        payload = {
            "u": user_id,
            "s": session_id or secrets.token_urlsafe(16),
            "f": self.fingerprint(password_hash),
        }
        return str(self._serializer.dumps(payload))

    def read(self, token: str) -> SessionToken | None:
        try:
            data, signed_at = self._serializer.loads(token, max_age=self.idle_seconds, return_timestamp=True)
            return SessionToken(data["u"], data["s"], data["f"], time.time() - signed_at.timestamp())
        except (BadSignature, KeyError, TypeError):
            return None


class LoginThrottle:
    """Five failures per username within 15 minutes (TSD 12.1)."""

    def __init__(self, limit: int = 5, window_seconds: int = 900) -> None:
        self.limit, self.window = limit, window_seconds
        self._failures: dict[str, deque[float]] = {}
        self._lock = Lock()

    def _prune(self, key: str) -> deque[float]:
        failures = self._failures.get(key, deque())
        while failures and failures[0] < time.monotonic() - self.window:
            failures.popleft()
        if not failures:
            self._failures.pop(key, None)
        return failures

    def begin(self, username: str) -> int | None:
        """Counts the attempt as failed *before* the slow hash, so parallel guesses cannot slip through.

        Returns the seconds to wait when the limit is reached; `reset()` clears it after a success.
        """
        key = username.casefold()
        with self._lock:
            if len(self._failures) > 10_000:
                for name in list(self._failures):
                    self._prune(name)
            failures = self._prune(key)
            if len(failures) >= self.limit:
                return max(1, int(failures[0] + self.window - time.monotonic()))
            self._failures.setdefault(key, deque()).append(time.monotonic())
            return None

    def reset(self, username: str) -> None:
        with self._lock:
            self._failures.pop(username.casefold(), None)


class RequestContextMiddleware:
    """Request ID, security headers, CSRF header check and request-size limit."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_upload_bytes: Callable[[], int],
        is_signed_in: Callable[[str | None], bool],
        max_json_bytes: int = 1_000_000,
    ) -> None:
        self.app = app
        self.is_signed_in = is_signed_in
        self.max_upload_bytes = max_upload_bytes
        self.max_json_bytes = max_json_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = secrets.token_hex(4)
        token = request_id_var.set(request_id)
        headers = dict(scope["headers"])

        started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                out = MutableHeaders(scope=message)
                out["X-Request-ID"] = request_id
                out.setdefault("X-Content-Type-Options", "nosniff")
                out.setdefault("X-Frame-Options", "DENY")
                out.setdefault("Referrer-Policy", "no-referrer")
                out.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
                out.setdefault("Cache-Control", "no-store")
            await send(message)

        async def reject(status: int, code: str, text: str) -> None:
            await JSONResponse(error_body(code, text), status)(scope, receive, send_with_headers)

        try:
            if scope["method"] not in ("GET", "HEAD", "OPTIONS") and headers.get(CSRF_HEADER) != CSRF_VALUE:
                await reject(403, "CSRF_HEADER_MISSING", "The X-Requested-With header is required.")
                return
            multipart = headers.get(b"content-type", b"").startswith(b"multipart/form-data")
            limit = self.max_upload_bytes() if multipart else self.max_json_bytes
            declared = headers.get(b"content-length", b"0")
            if not declared.isdigit() or int(declared) > limit:
                await reject(400, "FILE_TOO_LARGE", "The request is larger than the configured limit.")
                return
            # The framework reads a whole form before it runs any dependency. Refuse strangers first.
            if multipart and not await run_in_threadpool(self.is_signed_in, _session_cookie(headers)):
                await reject(401, "NOT_AUTHENTICATED", "Sign in to continue.")
                return
            await self.app(scope, _limited(receive, limit), send_with_headers)
        except Exception as exc:
            log.error("unhandled error", exc_info=exc)
            if started:
                raise
            await reject(500, "INTERNAL_ERROR", "Something went wrong on the server.")
        finally:
            request_id_var.reset(token)


class BodyTooLarge(HTTPException):
    def __init__(self) -> None:
        super().__init__(400, "FILE_TOO_LARGE")


def _session_cookie(headers: dict[bytes, bytes]) -> str | None:
    try:
        morsel = SimpleCookie(headers.get(b"cookie", b"").decode("latin-1")).get(SESSION_COOKIE)
    except CookieError:
        return None
    return morsel.value if morsel else None


def _limited(receive: Receive, limit: int) -> Receive:
    """Enforces the limit for chunked bodies that do not declare a length."""
    seen = 0

    async def wrapped() -> Any:
        nonlocal seen
        message = await receive()
        if message["type"] == "http.request":
            seen += len(message.get("body", b""))
            if seen > limit:
                raise BodyTooLarge
        return message

    return wrapped
