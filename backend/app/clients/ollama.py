"""Minimal client for the local Ollama HTTP API: model list, embeddings and streamed chat."""

import json
from collections.abc import AsyncGenerator
from typing import Any

import httpx

from app.errors import AppError


class OllamaUnavailable(Exception):
    """The server cannot be reached or failed; worth retrying later."""


class ModelNotFound(Exception):
    def __init__(self, model: str, remedy: str | None = None) -> None:
        super().__init__(model)
        self.model = model
        self.remedy = remedy or f"ollama pull {model}"  # the command that gets it


def llm_error(exc: Exception) -> AppError:
    if isinstance(exc, ModelNotFound):
        return AppError(503, "MODEL_NOT_FOUND", f"The model is not installed. Run: {exc.remedy}")
    return AppError(
        503, "LLM_UNAVAILABLE", "The local AI model is not reachable. Check that Ollama is running."
    )


def embedder_error(exc: Exception) -> AppError:
    if isinstance(exc, ModelNotFound):
        return llm_error(exc)
    return AppError(
        503, "EMBEDDER_UNAVAILABLE", "Search is unavailable because the embedding model is not reachable."
    )


def same_model(installed: str, wanted: str) -> bool:
    return installed == wanted or installed == f"{wanted}:latest"


class OllamaClient:
    def __init__(
        self, base_url: str, timeout_seconds: float, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_seconds, connect=5),
            trust_env=False,  # never route document text through a configured proxy
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def list_models(self) -> list[str]:
        try:
            response = await self._client.get("/api/tags", timeout=3)
            response.raise_for_status()
            return [model["name"] for model in response.json()["models"]]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise OllamaUnavailable from exc

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        try:
            response = await self._client.post("/api/embed", json={"model": model, "input": texts})
        except httpx.HTTPError as exc:
            raise OllamaUnavailable from exc
        _check(response.status_code, model)
        vectors: list[list[float]] = response.json()["embeddings"]
        if len(vectors) != len(texts):
            raise OllamaUnavailable("unexpected number of embeddings")
        return vectors

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        options: dict[str, Any],
        json_format: Any = None,
        outcome: dict[str, Any] | None = None,
    ) -> AsyncGenerator[str, None]:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "options": options,
            "stream": True,
            "keep_alive": "30m",
        }
        if json_format is not None:
            body["format"] = json_format
        try:
            async with self._client.stream("POST", "/api/chat", json=body) as response:
                _check(response.status_code, model)
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    event = json.loads(line)
                    if "error" in event:
                        raise OllamaUnavailable("model error")
                    if text := event.get("message", {}).get("content"):
                        yield text
                    if event.get("done"):
                        if outcome is not None:
                            outcome["done_reason"] = event.get("done_reason")
                        return
                raise OllamaUnavailable("the answer ended early")
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            raise OllamaUnavailable from exc


def _check(status: int, model: str) -> None:
    if status == 404:
        raise ModelNotFound(model)
    if status >= 400:
        raise OllamaUnavailable(f"HTTP {status}")
