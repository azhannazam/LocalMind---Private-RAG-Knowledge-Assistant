from typing import Annotated, Any, Generic, TypeVar

from fastapi import Path
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from app.textutil import strip_invisible

T = TypeVar("T")


def _visible(value: Any) -> Any:
    return strip_invisible(value) if isinstance(value, str) else value


Title = Annotated[
    str, BeforeValidator(_visible), StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Username = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=50, pattern=r"^[A-Za-z0-9._-]+$")
]
DisplayName = Annotated[
    str, BeforeValidator(_visible), StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
MAX_ID = 2**63 - 1  # what SQLite can store
RecordId = Annotated[int, Path(ge=1, le=MAX_ID)]
BodyId = Annotated[int, Field(ge=1, le=MAX_ID, strict=True)]  # `true` is not user 1
Password = Annotated[str, StringConstraints(min_length=10, max_length=200)]


class Input(BaseModel):
    """Base for request bodies: unknown fields are an error, not silently ignored."""

    model_config = ConfigDict(extra="forbid")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class Paging(BaseModel):
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=25, ge=1, le=100)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size
