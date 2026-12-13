"""Measures search over a large index (NFR-5: below 1.5 s for 50,000 passages).

    cd backend
    ./.venv/Scripts/python ../evaluation/benchmark_retrieval.py --source <DATA_DIR> [--chunks 50000]

`--source` is a data folder with ingested documents; it is only read. Its passages are multiplied: every copy
gets the words of two passages and a slightly moved vector. So sizes, common words and vector groups
are like those of real documents, but the content is not. This measures time only, never quality.
Half of the documents belong to somebody else, so the access filter has work to do.
"""

import argparse
import asyncio
import json
import random
import sqlite3
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

if __name__ == "__main__":  # started as a script: make `app` importable
    sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "backend")]

import chromadb
import numpy as np
from sqlalchemy import insert

from app.config import Settings
from app.container import Container
from app.ingestion.chunker import ChunkDraft
from app.models import Document, User
from app.timeutil import utcnow_iso

ROOT = Path(__file__).resolve().parents[1]
PER_DOCUMENT = 100


def read_source(folder: Path, model: str) -> tuple[list[sqlite3.Row], np.ndarray]:
    connection = sqlite3.connect(f"{(folder / 'app.db').as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    rows = connection.execute(
        "SELECT vector_id, text, token_count, content_type FROM chunks WHERE embedding_model = ?", (model,)
    ).fetchall()
    connection.close()
    client = chromadb.PersistentClient(
        path=str(folder / "chroma"), settings=chromadb.config.Settings(anonymized_telemetry=False)
    )
    vectors: dict[str, np.ndarray] = {}
    for collection in client.list_collections():
        page = collection.get(include=["embeddings"])
        vectors.update(zip(page["ids"], page["embeddings"], strict=True))
    rows = [row for row in rows if row["vector_id"] in vectors]
    return rows, np.array([vectors[row["vector_id"]] for row in rows])


async def fill(container: Container, rows: list[sqlite3.Row], vectors: np.ndarray, total: int) -> None:
    rng, noise = random.Random(7), np.random.default_rng(7)
    model, now = container.embedder.model_name, utcnow_iso()
    documents = total // PER_DOCUMENT
    with container.db.write() as session:
        for name in ("reader", "other"):
            user = User(username=name, display_name=name, role="member", created_at=now)
            user.password_hash = "-"  # noqa: S105 - nobody signs in here
            session.add(user)
        session.flush()
        session.execute(
            insert(Document),
            [
                {
                    "owner_id": 1 + number % 2,
                    "title": f"Document {number}",
                    "original_filename": f"{number}.txt",
                    "stored_path": f"uploads/{number}.txt",
                    "file_type": "TXT",
                    "mime_type": "text/plain",
                    "file_size_bytes": 1,
                    "sha256": f"{number:064d}",
                    "status": "READY",
                    "chunk_count": PER_DOCUMENT,
                    "embedding_model": model,
                    "created_at": now,
                    "updated_at": now,
                }
                for number in range(documents)
            ],
        )
    for document_id in range(1, documents + 1):
        picks = [rng.randrange(len(rows)) for _ in range(PER_DOCUMENT)]
        drafts = []
        for pick in picks:
            words = (rows[pick]["text"] + " " + rng.choice(rows)["text"]).split()
            rng.shuffle(words)
            text = " ".join(words[: len(rows[pick]["text"].split())])
            drafts.append(ChunkDraft(rows[pick]["content_type"], text, rows[pick]["token_count"]))
        moved = vectors[picks]
        moved = moved + noise.normal(0, 0.3 * moved.std(), moved.shape)
        with container.db.write() as session:
            container.writer.write_chunks(session, document_id, drafts, model, "bench")
        await container.writer.write_vectors(document_id, moved.tolist())
        if document_id % 50 == 0:
            print(f"{document_id * PER_DOCUMENT} of {total} passages written", flush=True)


def summary(values: list[float]) -> dict[str, int]:
    ordered = sorted(values)
    return {
        "median_ms": round(statistics.median(ordered)),
        "p90_ms": round(ordered[int(0.9 * (len(ordered) - 1))]),
        "max_ms": round(ordered[-1]),
    }


async def measure(container: Container, questions: list[str]) -> dict[str, object]:
    config, retriever = container.runtime.get(), container.retriever
    times: dict[str, list[float]] = {}

    def note(name: str, start: float) -> None:
        times.setdefault(name, []).append((time.perf_counter() - start) * 1000)

    def clocked(name: str, call: Callable[..., Any]) -> Callable[..., Any]:
        def run(*args: Any) -> Any:
            start = time.perf_counter()
            try:
                return call(*args)
            finally:
                note(name, start)

        return run

    embed = container.embedder.embed_query

    async def clocked_embed(text: str) -> list[float]:
        start = time.perf_counter()
        try:
            return await embed(text)
        finally:
            note("embed_question", start)

    container.embedder.embed_query = clocked_embed  # type: ignore[method-assign]
    for name in ("_allowed", "_vector_hits", "_keyword_hits", "_strong_match", "_load"):
        setattr(retriever, name, clocked(name.strip("_"), getattr(retriever, name)))
    await retriever.retrieve(1, "warm up", None, config)
    times.clear()
    for question in questions:
        start = time.perf_counter()
        found = await retriever.retrieve(1, question, None, config)
        note("whole_search", start)
        assert found.candidates, question
    return {
        "questions": len(questions),
        "below_1500_ms": sum(value < 1500 for value in times["whole_search"]),
        "steps": {name: summary(values) for name, values in times.items()},
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--index", type=Path, help="keep the large index in this folder and use it again")
    parser.add_argument("--chunks", type=int, default=50_000)
    parser.add_argument("--questions", type=int, default=40)
    args = parser.parse_args()
    lines = (ROOT / "evaluation" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line)["question"] for line in lines][:: max(1, len(lines) // args.questions)]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        container = Container(Settings(data_dir=args.index or Path(temporary)))
        if not container.store.count():
            rows, vectors = read_source(args.source, container.embedder.model_name)
            if not rows:
                sys.exit("The source holds no passages.")
            await fill(container, rows, vectors, args.chunks)
        report = {"passages": container.store.count(), "readable": container.store.count() // 2}
        report |= await measure(container, questions[: args.questions])
        print(json.dumps(report, indent=1))
        await container.ollama.close()
        container.close()


if __name__ == "__main__":
    asyncio.run(main())
