import json

import httpx
import pytest

from app.clients.ollama import ModelNotFound, OllamaClient, OllamaUnavailable
from app.embedding.ollama import OllamaEmbedder


def client(handler):
    return OllamaClient("http://ollama", 5, httpx.MockTransport(handler))


async def test_embedder_prefixes_batches_and_normalises():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body["input"])
        return httpx.Response(200, json={"embeddings": [[3.0, 4.0]] * len(body["input"])})

    embedder = OllamaEmbedder(client(handler), "nomic-embed-text")
    vectors = await embedder.embed_documents([f"t{i}" for i in range(10)])
    assert [len(batch) for batch in seen] == [8, 2]
    assert seen[0][0] == "search_document: t0"
    assert vectors[0] == [0.6, 0.8]
    assert await embedder.embed_query("q") == [0.6, 0.8]
    assert seen[-1] == ["search_query: q"]
    assert embedder.dimension == 2


async def test_errors_are_classified():
    with pytest.raises(ModelNotFound):
        await client(lambda r: httpx.Response(404)).embed("m", ["x"])
    with pytest.raises(OllamaUnavailable):
        await client(lambda r: httpx.Response(500)).embed("m", ["x"])

    def refuse(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(OllamaUnavailable):
        await client(refuse).list_models()


async def test_chat_streams_and_reports_midstream_errors():
    lines = [
        {"message": {"content": "Hel"}},
        {"message": {"content": "lo"}},
        {"done": True, "message": {"content": ""}},
    ]
    stream = "\n".join(json.dumps(line) for line in lines)
    parts = [p async for p in client(lambda r: httpx.Response(200, text=stream)).chat("m", [], {})]
    assert parts == ["Hel", "lo"]
    with pytest.raises(OllamaUnavailable):
        async for _ in client(lambda r: httpx.Response(200, text='{"error": "boom"}')).chat("m", [], {}):
            pass


async def test_chat_tells_complete_from_cut_off_streams():
    def answer(*lines):
        text = "\n".join(json.dumps(line) for line in lines)
        return client(lambda r: httpx.Response(200, text=text))

    outcome = {}
    full = answer({"message": {"content": "Hi"}}, {"done": True, "done_reason": "length"})
    assert [p async for p in full.chat("m", [], {}, outcome=outcome)] == ["Hi"]
    assert outcome == {"done_reason": "length"}
    with pytest.raises(OllamaUnavailable):  # the connection closed without the final line
        async for _ in answer({"message": {"content": "Hi"}}).chat("m", [], {}):
            pass
