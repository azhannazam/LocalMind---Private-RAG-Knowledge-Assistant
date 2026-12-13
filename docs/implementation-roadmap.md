# Implementation roadmap

Order follows TSD 16. A phase is closed only when its tests pass **and** an independent QA agent
has tested it and its blocking findings are fixed. Task-level status lives in
[implementation-progress.md](implementation-progress.md).

```
parsers → chunker → embedder → index writer → retriever → generator → citations/grounding
                                   ↑ access control (Phase 1 core, Phase 4 full matrix)
retriever + generator → evaluation → experiments → README results
```

| Phase | Tasks | Depends on | Testing | Milestone |
|---|---|---|---|---|
| **1 Foundation** | 1.1 repo skeleton · 1.2 config/logging/errors · 1.3 DB + migrations · 1.4 auth + setup · 1.5 audit hash chain · 1.6 upload validation + storage · 1.7 document library API · 1.8 React shell, login, library · 1.9 LAN access | – | API auth/role/CSRF, upload validation, migration, audit immutability, component tests | **M1** log in from laptop and LAN address; create admin; upload; see list |
| **2 Ingestion** | 2.1 worker · 2.2 PDF/DOCX/XLSX/text parsers · 2.3 chunker + tokens · 2.4 Ollama embedder · 2.5 Chroma store, FTS5, writer · 2.6 progress SSE · 2.7 detail page + chunk browser · 2.8 sample corpus | 1 | TSD 13.2 parser/chunker cases, 13.4 fixtures, crash recovery | **M2** 100-page PDF + workbook `READY`, every chunk located |
| **3 Retrieval + generation** | 3.1 retriever/RRF/gate · 3.2 context assembly · 3.3 generator + sentinel · 3.4 citations · 3.5 rewrite/history · 3.6 SSE endpoint · 3.7 chat UI + source panel | 2 | RRF, gate with zero LLM calls, sentinel never streamed, disconnect, 409 | **M3** reference question cited; unrelated question abstains |
| **4 Access control + grounding** | 4.1 every path in 9.8 · 4.2 sharing UI · 4.3 citation availability · 4.4 support score, number check · 4.5 spreadsheet notice | 3 | Full matrix 13.3 with canaries | **M4** zero leakage |
| **5 Evaluation + quality** | 5.1 corpus/questions · 5.2 metrics/judge/runner · 5.3 dashboard · 5.4 reconcile/re-index · 5.5 11.1 error pass · 5.6 network-blocked test · 5.7 experiments | 4 | Metric unit tests; real-model runs | **M5** real results stored and shown |
| **6 Deployment + docs** | 6.1 Docker · 6.2 CI · 6.3 scripts · 6.4 E2E desktop + phone · 6.5 docs, README, screenshots, demo | 5 | Compose smoke test, Playwright, offline check | **M6** acceptance criteria of TSD 17 |
