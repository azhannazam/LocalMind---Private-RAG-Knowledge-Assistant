import json
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models import Document
from app.schemas.common import BodyId, Input, Title

Visibility = Literal["PRIVATE", "SHARED", "ALL"]
FileType = Literal["PDF", "DOCX", "XLSX", "TXT", "MD", "CSV"]
DocumentStatus = Literal[
    "UPLOADED", "QUEUED", "PARSING", "CHUNKING", "EMBEDDING", "READY", "FAILED", "DELETING"
]


class PersonOut(BaseModel):
    id: int
    display_name: str


class AcceptedUpload(BaseModel):
    document_id: int
    title: str
    status: str


class RejectedUpload(BaseModel):
    filename: str
    code: str
    message: str
    document_id: int | None = None


class UploadResult(BaseModel):
    accepted: list[AcceptedUpload]
    rejected: list[RejectedUpload]


class DocumentPatch(Input):
    title: Title


class SharingIn(Input):
    visibility: Visibility
    user_ids: list[BodyId] = Field(default=[], max_length=1000)


class SharingOut(BaseModel):
    document_id: int
    visibility: Visibility
    shared_with: list[PersonOut]


class DocumentOut(BaseModel):
    id: int
    title: str
    original_filename: str
    file_type: FileType
    file_size_bytes: int
    visibility: Visibility
    status: DocumentStatus
    progress: float
    page_count: int | None
    sheet_count: int | None
    chunk_count: int
    token_count: int
    used_ocr: bool
    embedding_model: str | None
    chunking_version: str | None
    error_code: str | None
    error_message: str | None
    timings: dict[str, Any] | None
    created_at: str
    updated_at: str
    ready_at: str | None
    owner: PersonOut
    is_owner: bool
    shared_with: list[PersonOut] | None = None  # owner only

    @classmethod
    def build(
        cls, document: Document, viewer_id: int, shared_with: list[PersonOut] | None = None
    ) -> "DocumentOut":
        computed = {"timings", "owner", "is_owner", "shared_with"}
        fields = {name: getattr(document, name) for name in cls.model_fields if name not in computed}
        return cls(
            **fields,
            timings=json.loads(document.timings_json) if document.timings_json else None,
            owner=PersonOut(id=document.owner.id, display_name=document.owner.display_name),
            is_owner=document.owner_id == viewer_id,
            shared_with=shared_with,
        )
