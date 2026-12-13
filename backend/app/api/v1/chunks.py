from fastapi import APIRouter

from app.api.deps import PageParams, Services, SignedIn
from app.schemas.chunks import ChunkContext, ChunkOut
from app.schemas.common import Page, RecordId

router = APIRouter(tags=["chunks"])


@router.get("/documents/{document_id}/chunks")
def list_chunks(
    document_id: RecordId, user: SignedIn, services: Services, paging: PageParams
) -> Page[ChunkOut]:
    return services.chunks.list_for_document(user, document_id, paging)


@router.get("/chunks/{chunk_id}")
def get_chunk(chunk_id: RecordId, user: SignedIn, services: Services) -> ChunkContext:
    return services.chunks.with_neighbours(user, chunk_id)
