from typing import Any

from fastapi import APIRouter, Response
from fastapi.responses import StreamingResponse

from app.api.deps import PageParams, Services, SessionCookie, SignedIn
from app.clients.ollama import ModelNotFound, OllamaUnavailable, embedder_error
from app.errors import AppError
from app.schemas.chat import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationPatch,
    FeedbackIn,
    FeedbackOut,
    QuestionIn,
    RetrievalOut,
    SearchIn,
    SearchOut,
    SearchResult,
)
from app.schemas.common import Page, RecordId
from app.sse import event_stream

router = APIRouter(tags=["chat"])


@router.post("/search")
async def search(body: SearchIn, user: SignedIn, services: Services) -> SearchOut:
    if not body.query:
        raise AppError(400, "EMPTY_QUESTION", "Enter something to search for.")
    try:
        found = await services.retriever.search(
            user.id, body.query, body.document_ids, services.runtime.get()
        )
    except (OllamaUnavailable, ModelNotFound) as exc:
        raise embedder_error(exc) from exc
    fields = SearchResult.model_fields
    return SearchOut(
        results=[SearchResult(**{name: getattr(c, name) for name in fields}) for c in found[: body.top_k]]
    )


@router.get("/conversations")
def list_conversations(user: SignedIn, services: Services, paging: PageParams) -> Page[ConversationOut]:
    return services.conversations.list_own(user, paging)


@router.post("/conversations", status_code=201)
def create_conversation(
    user: SignedIn, services: Services, body: ConversationCreate | None = None
) -> ConversationDetail:
    scope = body.scope if body else None
    return services.conversations.create(user, scope.document_ids if scope else None)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: RecordId, user: SignedIn, services: Services) -> ConversationDetail:
    return services.conversations.get(user, conversation_id)


@router.patch("/conversations/{conversation_id}")
def update_conversation(
    conversation_id: RecordId, body: ConversationPatch, user: SignedIn, services: Services
) -> ConversationDetail:
    changes: dict[str, Any] = {"title": body.title}
    if "scope" in body.model_fields_set:
        changes["document_ids"] = body.scope.document_ids if body.scope else None
    return services.conversations.update(user, conversation_id, changes)


# The endpoints below are `async`: generations live on the event loop and must be reached from it.


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: RecordId, user: SignedIn, services: Services) -> Response:
    services.chat.cancel_conversation(user, conversation_id)
    services.conversations.delete(user, conversation_id)
    return Response(status_code=204)


@router.post("/conversations/{conversation_id}/messages", response_class=StreamingResponse)
async def ask_question(
    conversation_id: RecordId,
    body: QuestionIn,
    user: SignedIn,
    services: Services,
    token: SessionCookie = None,
) -> StreamingResponse:
    def is_signed_in() -> bool:
        return services.users.is_signed_in(token)

    return event_stream(services.chat.ask(user, conversation_id, body.content, is_signed_in))


@router.post("/messages/{message_id}/regenerate", response_class=StreamingResponse)
async def regenerate_answer(
    message_id: RecordId, user: SignedIn, services: Services, token: SessionCookie = None
) -> StreamingResponse:
    def is_signed_in() -> bool:
        return services.users.is_signed_in(token)

    return event_stream(services.chat.regenerate(user, message_id, is_signed_in))


@router.post("/messages/{message_id}/cancel")
async def cancel_answer(message_id: RecordId, user: SignedIn, services: Services) -> dict[str, Any]:
    return {"message_id": message_id, "status": services.chat.cancel(user, message_id)}


@router.get("/messages/{message_id}/retrieval")
def get_retrieval(message_id: RecordId, user: SignedIn, services: Services) -> RetrievalOut:
    return services.conversations.retrieval(user, message_id)


@router.put("/messages/{message_id}/feedback")
def set_feedback(
    message_id: RecordId, body: FeedbackIn, user: SignedIn, services: Services
) -> FeedbackOut | None:
    return services.conversations.set_feedback(user, message_id, body.rating, body.comment)
