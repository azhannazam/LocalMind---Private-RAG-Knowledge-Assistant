# LocalMind — Private RAG Knowledge Assistant

A private, offline-capable AI assistant that searches and answers questions from user-uploaded documents with source
citations. Everything, including the language model, runs on your own computer.

`Python` `RAG` `ChromaDB` `Ollama` `FastAPI` `React` `TypeScript` `SQLite`

![A question about payments, answered in seven statements. Each has a yellow source number, and the cited page of the handbook is open beside it.](docs/screenshots/chat.png)

**[Watch the demo](docs/demo.webm)** (94 seconds, one take at normal speed, recorded on a laptop without a graphics card)

1. [The problem](#1-the-problem)
2. [What makes it an AI application](#2-what-makes-it-an-ai-application)
3. [Architecture](#3-architecture)
4. [Features](#4-features)
5. [Technologies](#5-technologies)
6. [Installation](#6-installation)
7. [Run it locally](#7-run-it-locally)
8. [Use it on a phone](#8-use-it-on-a-phone)
9. [Evaluation results](#9-evaluation-results)
10. [Limitations and next steps](#10-limitations-and-next-steps)

## 1. The problem

The answer to "Who has to approve this payment?" is on page 20 of a handbook nobody has open. Searching for words
finds it only if you guess the words. An online AI service would mean sending internal documents to somebody else,
and it may make up an answer.

LocalMind answers from your own PDF, Word, Excel and text files, shows the passage behind every statement, and says so
when the documents do not contain the answer. Nothing leaves the computer. Several people can share one
installation, and nobody gets an answer from a document they may not read.

## 2. What makes it an AI application

It uses retrieval-augmented generation (RAG), built directly without LangChain or LlamaIndex:

- **An embedding model** turns every passage and every question into a vector, so "I feel ill, whom do I tell?" finds
  the section "Sick leave". A keyword search runs beside it for codes and names.
- **A language model** writes the answer, but only from the passages found, and cites them.
- **Checks in code** surround the model. Irrelevant questions never reach it, invented citations are removed, and each
  statement is compared with its source.
- **An evaluation** with 84 questions measures how often all this works. See [the results](#9-evaluation-results).

Both models are open and run locally in [Ollama](https://ollama.com).

## 3. Architecture

```mermaid
flowchart LR
  L[Laptop browser] --> F
  P[Phone browser] --> F
  subgraph computer [Your computer]
    F["Frontend<br/>React :3000"] --> B["Backend<br/>FastAPI :8000"]
    B --> A{{"Access control"}}
    A --> S[("SQLite<br/>passages, keywords, rights")]
    A --> C[("ChromaDB<br/>vectors")]
    B --> O["Ollama<br/>qwen2.5:7b, nomic-embed-text"]
  end
```

**A document:** check, parse, split into passages that know their page or rows, embed, index.
**A question:** allowed documents, vector and keyword search, second access check, relevance check, answer,
citation check.

More: [architecture](docs/architecture.md), [design decisions](docs/technical-design.md),
[access control](docs/access-control.md).

## 4. Features

- Upload PDF, Word (`.docx`), Excel (`.xlsx`), CSV, text and Markdown, with scanned PDFs as an option (Tesseract)
- Answers appear word by word and can be stopped, repeated, rated and continued with follow-up questions
- Every citation opens the passage it came from and the original file at that page
- "I couldn't find information about that" instead of a guess
- A badge shows how many statements are backed by their sources
- Documents are private, shared with selected people, or open to everyone. Administrators cannot read private documents
- If Ollama is not running, the rest keeps working, and waiting documents continue by themselves later
- Administration: accounts, models, passage sizes, search index, audit log, evaluation

| Not in the documents? It says so | Who may read a document |
|---|---|
| ![The question who won the company football tournament is answered with "I couldn't find information about that in the documents you have access to."](docs/screenshots/not-found.png) | ![Dialog with the choices Only me, Selected people and Everyone](docs/screenshots/sharing.png) |
| **The library** | **Measured quality** |
| ![List of documents with type, owner, visibility and status](docs/screenshots/documents.png) | ![Evaluation page with access leaks, hit rate, correctness and other values](docs/screenshots/evaluation.png) |

| Phone | The source on a phone |
|---|---|
| <img src="docs/screenshots/phone-chat.png" width="280" alt="Answer with citations on a narrow screen"> | <img src="docs/screenshots/phone-source.png" width="280" alt="The cited passage opened from the bottom of the screen"> |

The screenshots show the real application with the real models. The phone pictures come from an emulated phone
browser. All documents belong to an invented company.

## 5. Technologies

| Area | Used |
|---|---|
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2, Alembic, Pydantic 2 |
| Data | SQLite (WAL, FTS5), ChromaDB |
| Models | Ollama with `qwen2.5:7b` or `llama3.2:3b` and `nomic-embed-text`; optional re-ranker `ms-marco-MiniLM-L-6-v2` |
| Documents | pdfplumber, python-docx, openpyxl, Tesseract (optional) |
| Frontend | React, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query |
| Quality | pytest, Vitest, Testing Library, Playwright, mypy, ruff, ESLint, GitHub Actions |

## 6. Installation

You need about 12 GB of disk space and 16 GB of memory, or 8 GB with the small model.

1. Install [Ollama](https://ollama.com/download) and get the models (about 5 GB, once):

   ```bash
   ollama pull qwen2.5:7b
   ollama pull nomic-embed-text
   ```

   On a slow computer use `llama3.2:3b` instead of `qwen2.5:7b` and set `LLM_MODEL=llama3.2:3b` in `.env`. It
   answers faster and makes more mistakes ([comparison](docs/evaluation.md#a-smaller-model)).

2. Get the code and create the configuration:

   ```bash
   git clone https://github.com/azhannazam/LocalMind---Private-RAG-Knowledge-Assistant.git localmind
   cd localmind
   cp .env.example .env
   ```

3. Install [Docker](https://docs.docker.com/get-docker/), **or** Python 3.11+ and Node.js 22 (22.22.2 or newer) or 24 (24.15 or
   newer) with these packages:

   ```bash
   cd backend
   python -m venv .venv
   source .venv/bin/activate          # Windows: .venv\Scripts\activate
   pip install -e ".[dev]"
   cd ../frontend
   npm ci
   cd ..
   ```

From the `localmind` folder, `python scripts/check_env.py` tells you what is still missing.

## 7. Run it locally

**With Docker**

```bash
docker compose up --build -d
```

The first build downloads the base images and packages and takes a few minutes. After a change in `.env`, run
`docker compose up -d` again. If LocalMind does not start, `docker compose logs backend` shows why.
This was tested with Docker Desktop on Windows, not yet on Linux or macOS.

On Linux, Ollama has to accept connections from the containers (`OLLAMA_HOST=0.0.0.0`, and block port 11434 from
outside in the firewall). If your user ID is not 1000, set `APP_UID` and `APP_GID` in `.env`.
Docker always keeps its data in `./data`, whatever `DATA_DIR` says.

**Without Docker**, in two terminals:

```bash
cd backend                           # with the virtual environment active
uvicorn app.main:app --host 127.0.0.1 --port 8000 --timeout-graceful-shutdown 3
```

```bash
cd frontend
npm run dev
```

**Then** open <http://localhost:3000>. The first visitor creates the administrator account. The database is
created and updated by itself.

To try it with the invented company, its documents and the published evaluation, run this in the `localmind` folder.
Without Docker, use one more terminal and activate the virtual environment in it as well
(`source backend/.venv/bin/activate`, Windows: `backend\.venv\Scripts\activate`).

```bash
python scripts/seed_demo.py --people                                       # without Docker
docker compose exec backend python scripts/seed_demo.py --people           # with Docker
```

Wait until the documents are "Ready" and ask: *What is the payment approval process?*

**Offline.** Once the packages and models are installed, LocalMind needs no internet connection. The only address it
contacts is Ollama. An automated test blocks every other connection and runs everything from upload to cited answer.

**Tests** need neither Ollama nor the internet:

```bash
cd backend && pytest                                  # unit, integration, access control
cd frontend && npm test                               # components
cd tests/e2e && npm ci && npx playwright install chromium && npm test    # in a browser
```

## 8. Use it on a phone

1. Create the administrator account on the computer first.
2. Set `HOST=0.0.0.0` in `.env`. Then run `docker compose up -d`, or without Docker restart the frontend.
3. Allow TCP port 3000 in the firewall, for private networks only.
4. On a phone in the same Wi-Fi, open `http://<address of the computer>:3000`, for example `http://192.168.1.100:3000`.

The computer must stay on, because it does all the work. The connection is not encrypted, so use it only in a network
you trust. It does not make LocalMind reachable from the internet. Step by step, with help if it does not
open: [docs/phone-access.md](docs/phone-access.md).

## 9. Evaluation results

84 questions about 12 documents of an invented company: 59 with an answer, 17 without one, 8 whose answer is in a
document the person may not read. The numbers come from [stored runs](evaluation/results/); none is an estimate.
"Right when read" was counted by reading every stored answer.

| | `qwen2.5:7b` (default) | `llama3.2:3b` |
|---|---|---|
| **Access leaks** | **0** | **0** |
| **Answers that are right when read** | **53 of 59** | **46 of 59** |
| Correctness (expected facts found in the answers) | 92.4 % | 87.3 % |
| Retrieval hit rate (a right passage was found) | 96.6 % | 96.6 % |
| MRR (1 = right passage always first) | 0.929 | 0.929 |
| Citation recall (a right source was cited) | 94.9 % | 88.1 % |
| Abstention accuracy (no answer where there is none) | 96.0 % | 96.0 % |
| False abstentions | 3.4 % | 5.1 % |
| Faithfulness * | 91.1 % | 83.7 % |
| Hallucination rate (answers with an unsupported claim) * | 8.6 % | 12.3 % |
| Citation precision * | 74.0 % | 66.1 % |
| First word, median / slowest tenth from | 81 / 163 s | 27 / 44 s |

Dataset `1.0+94fb599c`, finished on 2026-12-13. Embeddings: `nomic-embed-text`. Intel Core i7-1265U, 32 GB memory, no graphics
card, Windows 11.

**\* Treat these three as rough.** `qwen2.5:7b` decided them as judge, and it agreed with a person in only
72.5 % of 40 cases (Cohen's kappa 0.45).

**Reading a document.** A PDF of 110 pages was ready after **69 seconds** on the same laptop (221 passages), measured once
in the running application.

**Speed.** The target of 15 seconds to the first word is missed clearly on this laptop. The demo is quicker because the
same question had been asked before and Ollama reuses that work. The evaluation was not repeated on a computer with a
graphics card. In single questions on an NVIDIA RTX 3070 Ti (8 GB), the first word came after 20 seconds while the model was being
loaded, and after 1 second once it was.

What went wrong, how it was measured, and search settings compared: [docs/evaluation.md](docs/evaluation.md).

## 10. Limitations and next steps

**Answers**

- About one answer in ten was wrong in the evaluation, and wrong answers can have a source too. Open the source before you rely on it.
- The badge under an answer finds missing support. It does not notice a statement that contradicts its source.
- It finds rows in a spreadsheet but does not calculate. Sums over many rows can be wrong, and the answer says so. Of a
  very large workbook, the first 200,000 cells are read.
- Questions in another language than the documents are sometimes declined although the answer exists.
- A document can contain instructions meant for the model. Obvious ones are withheld, cleverly worded ones may
  spoil an answer. They cannot reveal other people's documents.

**Operation**

- Slow without a graphics card, and one answer is generated at a time.
- HTTP only, no encryption of the files on disk, no password reset by email (`scripts/create_admin.py --reset`).
- The optional re-ranker and embedding models from Hugging Face work only without Docker. Such embedding models
  were not tried with a real model.
- A rebuild of the index keeps four files open until the next restart.

**Not tested yet:** Docker on macOS, Docker on Linux with real models, desktop browsers other than Chromium, Android
phones, and screen readers.

**Next:** a relevance check that declines fewer good questions,
HTTPS in the home network, and calculations over spreadsheets.

## License

[MIT](LICENSE)
