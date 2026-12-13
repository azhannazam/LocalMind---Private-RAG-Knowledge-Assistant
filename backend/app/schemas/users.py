from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.schemas.common import DisplayName, Input, Password, Username

Role = Literal["admin", "member"]


class SetupAdminIn(Input):
    username: Username
    display_name: DisplayName
    password: Password


class LoginIn(Input):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class UserCreateIn(SetupAdminIn):
    role: Role = "member"


class UserUpdateIn(Input):
    display_name: DisplayName | None = None
    password: Password | None = None
    role: Role | None = None
    is_active: bool | None = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: str
    role: Role


class UserAdminOut(UserOut):
    is_active: bool
    created_at: str
    last_login_at: str | None


class DirectoryEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: str
