import asyncio
import json
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from app.clients.ollama import OllamaClient
from app.config import Settings
from app.container import Container
from app.main import create_app
from tests.fakes.fake_embedder import FakeEmbedder
from tests.fakes.fake_llm import FakeLLM

PASSWORD = "correct horse battery"
CSRF = {"X-Requested-With": "localmind"}


class NoReranker:
    """As if the optional package were missing, whether or not it is installed on this computer."""

    async def score(self, question: str, texts: list[str]) -> None:
        return None


class AppHarness:
    """One application with helpers to act as several users."""

    def __init__(self, container: Container) -> None:
        self.container = container
        self.app = create_app(container)
        self.embedder = container.embedder.current
        self.llm = container.pipeline.llm
        self._clients: dict[str, TestClient] = {}

    def anonymous(self) -> TestClient:
        return TestClient(self.app, headers=CSRF, raise_server_exceptions=False)

    def user(self, username: str, role: str = "member") -> TestClient:
        """A signed-in client; the account is created on first use. `admin` always exists."""
        if username in self._clients:
            return self._clients[username]
        client = self.anonymous()
        if username == "admin":
            body = {"username": "admin", "display_name": "Admin", "password": PASSWORD}
            assert client.post("/api/v1/setup/admin", json=body).status_code == 201
        else:
            body = {
                "username": username,
                "display_name": username.title(),
                "password": PASSWORD,
                "role": role,
            }
            response = self.user("admin").post("/api/v1/users", json=body)
            assert response.status_code == 201, response.text
            login = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
            assert login.status_code == 200
        self._clients[username] = client
        return client

    def drain(self) -> None:
        """Run all queued background jobs now."""
        asyncio.run(self.container.worker.drain())

    def user_id(self, username: str) -> int:
        return self.user(username).get("/api/v1/auth/me").json()["id"]

    def upload(self, username: str, name: str, data: bytes, visibility: str = "PRIVATE") -> int:
        response = self.user(username).post(
            "/api/v1/documents", files=[("files", (name, data))], data={"visibility": visibility}
        )
        assert response.status_code == 202, response.text
        return response.json()["accepted"][0]["document_id"]

    def conversation(self, username: str, document_ids: list[int] | None = None) -> int:
        scope = {"document_ids": document_ids} if document_ids else None
        response = self.user(username).post("/api/v1/conversations", json={"scope": scope})
        assert response.status_code == 201, response.text
        return response.json()["id"]

    def ask(self, username: str, question: str, conversation_id: int | None = None) -> "Answer":
        conversation_id = conversation_id or self.conversation(username)
        path = f"/api/v1/conversations/{conversation_id}/messages"
        response = self.user(username).post(path, json={"content": question})
        assert response.status_code == 200, response.text
        return Answer(response.text, conversation_id)


class Answer:
    """A parsed event stream."""

    def __init__(self, raw: str, conversation_id: int) -> None:
        self.raw = raw
        self.conversation_id = conversation_id
        self.events = []
        for block in raw.split("\n\n"):
            if block.startswith("event: "):
                name, data = block.split("\n", 1)
                self.events.append((name[7:], json.loads(data[6:])))

    def data(self, name: str) -> dict:
        return next(data for event, data in self.events if event == name)

    @property
    def names(self) -> list[str]:
        return [event for event, _ in self.events]

    @property
    def final(self) -> dict:
        return self.data("message.completed")

    @property
    def streamed(self) -> str:
        return "".join(data["text"] for event, data in self.events if event == "token")


@pytest.fixture(autouse=True)
def cheap_password_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Still Argon2id, but with minimal cost: tests create hundreds of accounts."""
    monkeypatch.setattr("app.security._hasher", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(_env_file=None, data_dir=tmp_path / "data", max_upload_mb=2)


@pytest.fixture
def make_harness(settings: Settings) -> Iterator[Callable[..., AppHarness]]:
    created: list[Container] = []

    def build(**overrides: object) -> AppHarness:
        doubles = {"embedder": FakeEmbedder(), "llm": FakeLLM(), "reranker": NoReranker()}
        container = Container(settings, **{**doubles, **overrides})
        # The defaults are calibrated for nomic-embed-text; the fake embedder scores on another scale.
        container.runtime._environment.update(
            min_vector_similarity=0.35, support_threshold=0.45, embedding_model="fake-embedder"
        )
        # No test may depend on, or reach, an Ollama that happens to run on this computer.
        unreachable = httpx.MockTransport(lambda _: httpx.Response(503))
        container.ollama = OllamaClient("http://ollama.invalid", 5, unreachable)
        created.append(container)
        return AppHarness(container)

    yield build
    for container in created:
        container.close()


@pytest.fixture
def h(make_harness: Callable[..., AppHarness]) -> AppHarness:
    return make_harness()
