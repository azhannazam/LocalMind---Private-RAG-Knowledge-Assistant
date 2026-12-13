from fastapi import APIRouter, Request, Response

from app.api.deps import Admin, Services, SessionCookie, SignedIn, set_session_cookie
from app.schemas.common import RecordId
from app.schemas.users import (
    DirectoryEntry,
    LoginIn,
    SetupAdminIn,
    UserAdminOut,
    UserCreateIn,
    UserOut,
    UserUpdateIn,
)
from app.security import SESSION_COOKIE
from app.services.users import CurrentUser

router = APIRouter()


@router.get("/setup/status", tags=["setup"])
def setup_status(services: Services) -> dict[str, bool]:
    return {"setup_required": services.users.setup_required()}


@router.post("/setup/admin", tags=["setup"], status_code=201, response_model=UserOut)
def setup_admin(body: SetupAdminIn, request: Request, response: Response, services: Services) -> CurrentUser:
    user, token = services.users.create_first_admin(body)
    set_session_cookie(request, response, services, token)
    return user


@router.post("/auth/login", tags=["auth"], response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, services: Services) -> CurrentUser:
    user, token = services.users.login(body.username, body.password)
    set_session_cookie(request, response, services, token)
    return user


@router.post("/auth/logout", tags=["auth"], status_code=204)
def logout(response: Response, services: Services, token: SessionCookie = None) -> None:
    services.users.logout(token)
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/auth/me", tags=["auth"], response_model=UserOut)
def me(user: SignedIn) -> CurrentUser:
    return user


@router.get("/users/directory", tags=["users"], response_model=list[DirectoryEntry])
def directory(_: SignedIn, services: Services) -> object:
    return services.users.directory()


@router.get("/users", tags=["users"], response_model=list[UserAdminOut])
def list_users(_: Admin, services: Services) -> object:
    return services.users.list_all()


@router.post("/users", tags=["users"], status_code=201, response_model=UserAdminOut)
def create_user(body: UserCreateIn, admin: Admin, services: Services) -> object:
    return services.users.create(admin, body)


@router.patch("/users/{user_id}", tags=["users"], response_model=UserAdminOut)
def update_user(user_id: RecordId, body: UserUpdateIn, admin: Admin, services: Services) -> object:
    return services.users.update(admin, user_id, body)
