"""AC-14/AC-15: upload, index, ask and delete with every connection but the one to Ollama refused."""

import asyncio
import json
import socket
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.container import Container
from app.main import create_app
from tests.backend.conftest import CSRF, PASSWORD, Answer
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.fake_llm import extractive_reply

LOCAL = {"127.0.0.1", "::1", "localhost", None, ""}


class Blocked(OSError):
    pass


class _Guard:
    """Sees name lookups and connections of every Python library in the process."""

    def __init__(self) -> None:
        self.active = False
        self.refused: list[str] = []
        self.local_ports: set[int] = set()

    def __call__(self, event: str, args: tuple) -> None:
        if not self.active:
            return
        if event == "socket.connect":
            host, port = args[1][0], args[1][1]
        elif event in ("socket.getaddrinfo", "socket.gethostbyname"):
            host, port = args[0], args[1] if len(args) > 1 else None
        else:
            return
        self.check(host, port)

    def check(self, host: str | bytes | None, port: object) -> None:
        name = host.decode() if isinstance(host, bytes) else host
        if name in LOCAL:
            if isinstance(port, int):
                self.local_ports.add(port)
            return
        self.refused.append(f"{name}:{port}")
        raise Blocked(f"connection to {name} refused by the test")


_guard = _Guard()
sys.addaudithook(_guard)  # cannot be removed again, therefore the `active` switch


@pytest.fixture
def guard(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Guard]:
    # On Windows asyncio connects to plain IP addresses without any of the audited calls.
    original = asyncio.BaseEventLoop.create_connection

    async def create_connection(self, factory, host=None, port=None, **options):
        _guard.check(host, port)
        return await original(self, factory, host, port, **options)

    monkeypatch.setattr(asyncio.BaseEventLoop, "create_connection", create_connection)
    _guard.refused, _guard.local_ports = [], set()
    _guard.active = True
    yield _guard
    _guard.active = False


@pytest.fixture
def ollama() -> Iterator[ThreadingHTTPServer]:
    """Speaks the part of Ollama's protocol that the application uses."""
    embedder = FakeEmbedder()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, *lines: dict) -> None:
            body = "".join(json.dumps(line) + "\n" for line in lines).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self._reply({"models": [{"name": "qwen2.5:7b"}, {"name": "nomic-embed-text:latest"}]})

        def do_POST(self) -> None:
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/embed":
                self._reply({"embeddings": [embedder._vector(text) for text in request["input"]]})
            else:
                text = extractive_reply(request["messages"])
                self._reply(
                    {"message": {"content": text}, "done": False}, {"done": True, "done_reason": "stop"}
                )

        def log_message(self, *_: object) -> None: ...

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def test_the_guard_notices_connections(guard: _Guard) -> None:
    with pytest.raises(Blocked):
        socket.create_connection(("telemetry.example", 443), timeout=1)
    with pytest.raises(Blocked), socket.socket() as raw:
        raw.connect(("192.0.2.1", 443))

    async def by_address() -> None:
        await asyncio.get_running_loop().create_connection(asyncio.Protocol, "192.0.2.2", 443)

    with pytest.raises(Blocked):
        asyncio.run(by_address())
    assert guard.refused == ["telemetry.example:443", "192.0.2.1:443", "192.0.2.2:443"]


def test_the_whole_way_without_the_internet(guard: _Guard, ollama: ThreadingHTTPServer, tmp_path) -> None:
    port = ollama.server_address[1]
    settings = Settings(_env_file=None, data_dir=tmp_path, ollama_base_url=f"http://127.0.0.1:{port}")
    container = Container(settings)
    container.runtime._environment.update(min_vector_similarity=0.2, support_threshold=0.45)
    text = b"Every employee has 27 days of annual leave. The human resources office approves each request."
    with TestClient(create_app(container), headers=CSRF) as client:
        admin = {"username": "alice", "display_name": "Alice", "password": PASSWORD}
        assert client.post("/api/v1/setup/admin", json=admin).status_code == 201
        assert client.get("/api/v1/health").json()["status"] == "ok"
        upload = client.post("/api/v1/documents", files=[("files", ("leave.txt", text))])
        document = upload.json()["accepted"][0]["document_id"]
        deadline = time.monotonic() + 60
        while client.get(f"/api/v1/documents/{document}").json()["status"] != "READY":
            assert time.monotonic() < deadline, "the document was not processed"
            time.sleep(0.2)
        conversation = client.post("/api/v1/conversations", json={}).json()["id"]
        stream = client.post(
            f"/api/v1/conversations/{conversation}/messages",
            json={"content": "How many days of annual leave does an employee have?"},
        )
        answer = Answer(stream.text, conversation)
        assert "27 days" in answer.streamed and answer.final["citations"]
        assert client.get("/api/v1/admin/index/status").json()["state"] == "OK"
        assert client.delete(f"/api/v1/documents/{document}").status_code == 202
    assert guard.refused == []
    assert port in guard.local_ports
