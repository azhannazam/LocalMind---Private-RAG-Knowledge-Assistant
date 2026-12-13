# LocalMind — Project understanding

Source of truth: [`Project_3_Technical_Specification.md`](../Project_3_Technical_Specification.md) (TSD).

## Objective

A locally hosted, multi-user assistant. Users upload PDF, Word and Excel files and ask
questions; the system retrieves passages they are *allowed* to read, generates an answer with
a local LLM, and cites document + location for every claim. Nothing leaves the machine.

Five principles drive every design choice (TSD 1.5):

1. Answers come from the documents or not at all (abstention).
2. Every answer is verifiable (document + page / section / sheet-rows + snippet).
3. Access control is enforced **before** retrieval, never after generation.
4. Private by construction: no outbound calls except the local Ollama server.
5. Measured, not assumed: quality numbers only ever come from evaluation runs.

## Features

| Area | Must-have behaviour | TSD |
|---|---|---|
| Auth | First-run admin setup, `admin` / `member`, Argon2id, signed cookie, login rate limit | 2.1, 12.1 |
| Library | Multi-upload, background ingestion with progress, search/filter, detail, delete, replace, re-ingest, duplicate rejection | 2.2 |
| Processing | PDF pages + tables, DOCX sections, XLSX sheets/columns/rows, structural chunking, local embeddings | 2.3, 9.2–9.4 |
| Chat | Hybrid retrieval, gate, streaming, citations, follow-ups, scope, grounding badge, feedback, retrieval log | 2.4, 9.5–9.7 |
| Access control | PRIVATE / SHARED / ALL; 404 semantics; admins cannot read private content | 2.5, 9.8 |
| Evaluation | ≥ 80-question labelled set, deterministic metrics, local judge + validation | 2.6, 13.6 |
| Audit | Append-only hash chain without document, question or answer text | 2.7 |

Out of scope: spreadsheet arithmetic, `.doc`/`.xls`, web search, groups/SSO, public hosting.

## Architecture in one paragraph

A React SPA (port 3000) proxies `/api` to a FastAPI backend that embeds ChromaDB in-process and
talks to Ollama over localhost. SQLite (WAL + FTS5) is the source of truth for users, documents,
permissions, chunk text, conversations, jobs and audit; ChromaDB holds only vectors and is
rebuildable. An asyncio worker drains a SQLite job queue for ingestion, deletion, re-indexing
and evaluation.

## Core workflows

- **Ingest:** validate → hash → store → `PARSING` → `CHUNKING` → `EMBEDDING` → SQLite txn → Chroma upsert → `READY`.
- **Ask:** rewrite follow-up → allowed document IDs (∩ scope) → vector + FTS5 search → RRF → ACL re-check → relevance gate → numbered sources → stream → verify citations → grounding → store.
- **Revoke:** visibility change takes effect on the next request; old citations are withheld on read.

## Requirement classes

- **[C] confirmed** – implemented exactly: formats, RAG steps, citations, abstention, pre-retrieval ACL, hallucination evaluation, local inference, no paid APIs, laptop + phone, Docker, CI, required repository files, README sections.
- **[R] recommended** – followed unless listed under *Deviations* in [technical-design.md](technical-design.md).
- **[A] / [Q]** – TSD defaults adopted (multi-user, admins cannot read, OCR off, `.docx` only, English, MIT).

## Dependencies and implementation risks found at kickoff (2026-12-12)

| Finding | Consequence |
|---|---|
| Workspace contained only the TSD; not a Git repository | Structure of TSD 14 created from scratch; commits are left to the owner |
| Default Python is 3.14 | Backend uses a Python 3.12 virtual environment |
| `nomic-embed-text` not installed | Pulled (274 MB) |
| CPU-only i7-1265U (15 W); measured ≈ 12 tok/s prompt, ≈ 2.7 tok/s generation with `qwen2.5:7b` | TSD latency target (first token < 15 s) is not reachable with a 3 000-token context here; measured values are published and the LLM timeout default raised |
| Ports 3000 / 8000 used by unrelated processes | Development runs on 3100 / 8100; defaults unchanged |
| Docker Desktop daemon not running | Needed only for Phase 6 |
