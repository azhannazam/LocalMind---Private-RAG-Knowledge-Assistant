"""Rebuilds the search index from the passages stored in SQLite (TSD 9.9).

    backend/.venv/Scripts/python scripts/reindex.py              (Windows)
    backend/.venv/bin/python scripts/reindex.py                  (Linux, macOS)

Stop LocalMind first: two programs must not write to the same vector store.
While it is running, use Admin > Index instead.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import httpx

from app.config import Settings
from app.container import Container
from app.jobs.worker import RetryableJobError


def _running(port: int) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}/api/v1/health", timeout=5, trust_env=False).is_success
    except httpx.HTTPError:
        return False


async def main() -> int:
    if _running(int(sys.argv[1]) if len(sys.argv) > 1 else 8000):
        print("LocalMind is running. Stop it, or use Admin > Index.")
        return 1
    container = Container(Settings())
    try:
        await container.worker.handlers["REINDEX_ALL"].run(0, {})
        status = await asyncio.to_thread(container.index.status)
    except RetryableJobError as exc:
        print(exc.message)
        return 1
    finally:
        await container.ollama.close()
        container.close()
    print(f"{status.state}: {status.chunks} passages, {status.vectors} vectors ({status.embedding_model})")
    return 0 if status.consistent else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
