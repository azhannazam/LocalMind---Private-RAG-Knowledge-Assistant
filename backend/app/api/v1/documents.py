from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from app.api.deps import PageParams, Services, SessionCookie, SignedIn
from app.errors import AppError
from app.schemas.common import Page, RecordId
from app.schemas.documents import (
    AcceptedUpload,
    DocumentOut,
    DocumentPatch,
    DocumentStatus,
    FileType,
    RejectedUpload,
    SharingIn,
    SharingOut,
    UploadResult,
    Visibility,
)
from app.services.document_events import document_events
from app.services.uploads import clean_filename
from app.sse import event_stream

router = APIRouter(tags=["documents"])


@router.post("/documents", status_code=202)
def upload_documents(
    user: SignedIn,
    services: Services,
    files: Annotated[list[UploadFile], File()],
    visibility: Annotated[Visibility, Form()] = "PRIVATE",
) -> UploadResult:
    limit = services.settings.max_upload_files
    if len(files) > limit:
        raise AppError(400, "VALIDATION_ERROR", f"Upload at most {limit} files at a time.")
    result = UploadResult(accepted=[], rejected=[])
    first_error: AppError | None = None
    for file in files:
        try:
            document = services.documents.upload(user, file.file, file.filename, visibility)
            result.accepted.append(
                AcceptedUpload(document_id=document.id, title=document.title, status=document.status)
            )
        except AppError as exc:
            first_error = first_error or exc
            existing = exc.details[0]["document_id"] if exc.details else None
            result.rejected.append(
                RejectedUpload(
                    filename=clean_filename(file.filename),
                    code=exc.code,
                    message=exc.message,
                    document_id=existing,
                )
            )
    if first_error and not result.accepted:
        details = [item.model_dump() for item in result.rejected]
        raise AppError(first_error.status, first_error.code, first_error.message, details)
    return result


@router.get("/documents")
def list_documents(
    user: SignedIn,
    services: Services,
    paging: PageParams,
    q: Annotated[str | None, Query(max_length=200)] = None,
    file_type: FileType | None = None,
    status: DocumentStatus | None = None,
    owner: Literal["me", "others"] | None = None,
    sort: Literal[
        "created_at", "-created_at", "title", "-title", "file_size_bytes", "-file_size_bytes"
    ] = "-created_at",
) -> Page[DocumentOut]:
    return services.documents.list_readable(
        user, paging, q=q, file_type=file_type, status=status, owner=owner, sort=sort
    )


@router.get("/documents/events", response_class=StreamingResponse)
async def stream_events(user: SignedIn, services: Services, token: SessionCookie = None) -> StreamingResponse:
    def is_signed_in() -> bool:
        return services.users.is_signed_in(token)

    return event_stream(document_events(services.db, user.id, is_signed_in))


@router.get("/documents/{document_id}")
def get_document(document_id: RecordId, user: SignedIn, services: Services) -> DocumentOut:
    return services.documents.get(user, document_id)


@router.patch("/documents/{document_id}")
def rename_document(
    document_id: RecordId, body: DocumentPatch, user: SignedIn, services: Services
) -> DocumentOut:
    return services.documents.rename(user, document_id, body.title)


@router.get("/documents/{document_id}/file", response_class=FileResponse)
def download_file(
    document_id: RecordId, request: Request, user: SignedIn, services: Services
) -> FileResponse:
    document, path = services.documents.open_file(user, document_id, partial="range" in request.headers)
    return FileResponse(
        path,
        media_type=document.mime_type,
        filename=document.original_filename,
        content_disposition_type="inline" if document.file_type == "PDF" else "attachment",
        headers={
            # The browser's own PDF viewer needs inline styles; nothing else may load or run.
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; object-src 'self'",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/documents/{document_id}", status_code=202)
def delete_document(document_id: RecordId, user: SignedIn, services: Services) -> dict[str, Any]:
    services.documents.delete(user, document_id)
    return {"document_id": document_id, "status": "DELETING"}


@router.put("/documents/{document_id}/sharing")
def share_document(document_id: RecordId, body: SharingIn, user: SignedIn, services: Services) -> SharingOut:
    return services.documents.share(user, document_id, body.visibility, body.user_ids)


@router.post("/documents/{document_id}/replace", status_code=202)
def replace_document(
    document_id: RecordId, user: SignedIn, services: Services, file: Annotated[UploadFile, File()]
) -> DocumentOut:
    return services.documents.replace(user, document_id, file.file, file.filename)


@router.post("/documents/{document_id}/reingest", status_code=202)
def reingest_document(document_id: RecordId, user: SignedIn, services: Services) -> dict[str, Any]:
    services.documents.reingest(user, document_id)
    return {"document_id": document_id, "status": "QUEUED"}
