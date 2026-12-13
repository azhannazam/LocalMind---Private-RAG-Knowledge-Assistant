"""FastAPI dependencies shared by all routers."""

from typing import Annotated

from fastapi import Cookie, Depends, Query, Request, Response

from app.container import Container
from app.errors import forbidden
from app.schemas.common import Paging
from app.security import SESSION_COOKIE
from app.services.users import CurrentUser


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


Services = Annotated[Container, Depends(get_container)]
SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE)]


def set_session_cookie(request: Request, response: Response, services: Container, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=services.signer.idle_seconds,
        httponly=True,
        samesite="lax",
        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
        path="/",
    )


def current_user(
    request: Request, response: Response, services: Services, token: SessionCookie = None
) -> CurrentUser:
    user, refreshed = services.users.authenticate(token)
    if refreshed:
        set_session_cookie(request, response, services, refreshed)
    return user


SignedIn = Annotated[CurrentUser, Depends(current_user)]


def admin_user(user: SignedIn) -> CurrentUser:
    if not user.is_admin:
        raise forbidden("This action requires an administrator.")
    return user


Admin = Annotated[CurrentUser, Depends(admin_user)]
PageParams = Annotated[Paging, Query()]
