# Architecture

LocalMind is a web application that runs on one computer. A browser on that computer, or on a phone in the same
Wi-Fi, talks to a FastAPI backend. The backend keeps its data in SQLite and ChromaDB and asks a local Ollama server
for embeddings and answers. There is no cloud service and no RAG framework.

Why things are the way they are, and where this differs from the specification:
[technical-design.md](technical-design.md). Who may read what: [access-control.md](access-control.md).

```mermaid
flowchart LR
  subgraph clients [Browsers]
    L[Laptop]
    P[Phone, same Wi-Fi]
  end
  subgraph computer [Your computer]
    F["Frontend :3000<br/>React, served by nginx or Vite"]
    B["Backend :8000<br/>FastAPI"]
    W["Job worker<br/>inside the backend process"]
    S[("SQLite<br/>accounts, rights, passages,<br/>keyword index, chats, jobs")]
    C[("ChromaDB<br/>vectors")]
    D[["data/files<br/>original files"]]
    O["Ollama :11434<br/>qwen2.5:7b, nomic-embed-text"]
  end
  L --> F
  P --> F
  F -- "/api, answers as a stream" --> B
  B --- W
  B --> S
  B --> C
  B --> D
  B --> O
```

## Parts

| Part | Where | What it does |
|---|---|---|
| Frontend | `frontend/src` | Chat, library, source panel, sharing, evaluation, administration |
| API | `app/api/v1` | Checks input and session, calls a service |
| Access control | `app/access/control.py` | The only place that decides who may read or change a document |
| Parsers | `app/ingestion/parsers` | PDF, Word, Excel, CSV, text and Markdown become blocks that know their page, section or rows |
| Chunker | `app/ingestion/chunker.py` | Blocks become passages of about 400 tokens, at most 512 |
| Embedder | `app/embedding` | Text becomes a vector, through Ollama or sentence-transformers |
| Index | `app/index` | Writes SQLite and ChromaDB and repairs differences between them |
| Retriever | `app/rag/retriever.py` | Vector and keyword search, fusion, optional re-ranker, relevance gate |
| Pipeline | `app/rag/pipeline.py` | From question to checked answer. Chat and evaluation run this same code |
| Jobs | `app/jobs` | A queue in SQLite: ingestion, deletion, new index, evaluation |
| Evaluation | `evaluation/` | Invented company, 84 questions, metrics, judge |

## A document comes in

```mermaid
flowchart LR
  U[Upload] --> V["Check<br/>type, content, size"] --> Q["Store file,<br/>status QUEUED"] --> P[Parse] --> K[Chunk] --> E["Embed<br/>batches of 32"] --> I["Write SQLite,<br/>then ChromaDB"] --> R[READY]
```

1. The upload is checked by extension **and** content. Macro files, ZIP bombs, wrong types and files above the
   limit are refused with a reason.
2. The worker parses the file. Repeated headers and footers are removed, and spreadsheet rows keep their column names.
3. Every passage keeps its location: pages and section, or sheet and rows. Citations are built from this.
4. Each embedding batch is stored as it finishes, so a restart continues instead of starting again.
5. The document is searchable only as `READY`, which is set after both stores were written.

If Ollama is not running, the document waits and continues by itself once Ollama is back. Other errors are shown on
the document, with a button to try again. At startup both stores are compared: vectors without a passage are
deleted, and passages without a vector are embedded again.

## A question is answered

```mermaid
flowchart TD
  Q[Question] --> H{Follow-up?}
  H -- yes --> RW[Model rewrites it into a standalone question] --> A
  H -- no --> A["Which documents may this person read?"]
  A --> VS["Vector search<br/>only these documents"]
  A --> KS["Keyword search<br/>only these documents"]
  VS --> FU[Rank fusion, optional re-ranker]
  KS --> FU
  FU --> RC["Check access again<br/>for every passage"]
  RC --> G{"Relevant enough?"}
  G -- no --> N["'I couldn't find information about that'<br/>the model is not asked"]
  G -- yes --> PR["Prompt: rules, up to 6 numbered passages, question"]
  PR --> M[Model answers, streamed] --> CK["Remove invented citations,<br/>compare each statement with its source"] --> ST[Store answer, citations and search details]
```

- **Two searches.** Vectors find the same meaning in other words; keywords find codes such as `POL-PAY-101`.
  Reciprocal rank fusion combines the two lists.
- **Two ways to say no.** A question without a relevant passage never reaches the model. The model itself is also
  told to decline when the passages do not contain the answer.
- **After the answer.** A citation to a source that was not in the prompt is removed. Each statement is compared
  with its source by embedding similarity, and its numbers must occur there. The badge under the answer shows the
  result. This check finds missing support, not contradictions.
- **Streaming.** Answers arrive as server-sent events. Stopping, or closing the browser, ends the generation, and
  what was written so far is stored.

## Data

| Store | Content |
|---|---|
| `data/app.db` | SQLite in WAL mode: accounts, documents, rights, passages, FTS5 keyword index, conversations, citations, jobs, evaluation runs, audit log |
| `data/chroma/` | One vector collection per embedding model and passage setting |
| `data/files/` | Original files under random names, outside the web root |
| `data/secret.key` | Signs the sessions |

SQLite is the source of truth. The vector index can be rebuilt from it at any time (Admin, Index, or
`scripts/reindex.py`). A new index is built next to the old one and takes over when it is complete, so the
search keeps working meanwhile. To make a backup, stop LocalMind and copy `data/`.

## Trust boundaries

- The browser is not trusted. Every rule is enforced in the backend; the frontend only hides what would fail anyway.
- Documents are not trusted. Their text goes into the prompt as data, open instructions to an assistant are
  withheld, and nothing in a document can call a tool or reach another person's data.
- The model is not trusted. It only sees passages this person may read, so it cannot give away others.
- Outside connections: none except the configured Ollama address. A test blocks all others and runs the whole way from
  upload to cited answer (`tests/backend/security/test_no_network.py`).
- Traffic between a phone and the computer is plain HTTP, see [phone-access.md](phone-access.md).
