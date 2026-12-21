# Implementation progress

Status values: NOT STARTED, IN PROGRESS, COMPLETED, BLOCKED. Test results are from actual runs on
the development machine (Windows 11, i7-1265U, 32 GB RAM, no GPU).

## Phase 1: Foundation (COMPLETED)

| ID | Task | Spec | Status | Main files | Tests |
|---|---|---|---|---|---|
| 1.1 | Repository skeleton, tooling | 5, 14 | COMPLETED | `backend/pyproject.toml`, `frontend/package.json`, `ruff.toml` | lint, type checks |
| 1.2 | Configuration, logging, error format | 7.1, 11, 15.2 | COMPLETED | `app/config.py`, `logging_config.py`, `errors.py` | `api/test_auth.py` |
| 1.3 | Database, migration 0001 | 6 | COMPLETED | `app/db.py`, `models/core.py`, `alembic/versions/0001_foundation.py` | `integration/test_migrations.py` |
| 1.4 | Accounts, first-run setup, sessions, CSRF | 2.1, 12.1, 12.5 | COMPLETED | `app/security.py`, `services/users.py`, `api/v1/auth.py` | `api/test_auth.py` |
| 1.5 | Audit log with hash chain | 2.7 | COMPLETED | `services/audit.py` | `api/test_auth.py`, `integration/test_migrations.py` |
| 1.6 | Upload validation and storage | 2.2, 11.4 | COMPLETED | `services/uploads.py` | `api/test_documents.py` |
| 1.7 | Document library API, access control core | 6.5, 7.2, 9.8 | COMPLETED | `access/control.py`, `services/documents.py` | `api/test_documents.py` |
| 1.8 | React shell, login, library | 8 | COMPLETED | `frontend/src` | `App.test.tsx` |
| 1.9 | LAN access | 15.5 | COMPLETED | `vite.config.ts` | manual, LAN address at desktop and 390 px width |

**QA:** independent agent, verdict "M1 passes". 5 major and 11 minor findings; all fixed with
regression tests except the open issue below.

**Open:** a malformed `Range` header gets a plain-text 400/416 instead of the JSON error format.
**Not tested:** a physical phone, HTTPS, screen readers.

## Phase 2: Ingestion (COMPLETED)

| ID | Task | Spec | Status | Main files | Tests |
|---|---|---|---|---|---|
| 2.1 | Persistent job queue, worker, crash recovery | 9.1, 9.10 | COMPLETED | `jobs/` | `integration/test_ingestion.py` |
| 2.2 | PDF, DOCX, XLSX/CSV, TXT/MD parsers | 9.2 | COMPLETED | `ingestion/parsers/` | `unit/test_parse_pdf.py`, `unit/test_parse_office.py` |
| 2.3 | Structure-aware chunker | 9.3 | COMPLETED | `ingestion/chunker.py`, `tokens.py` | `unit/test_chunker.py` |
| 2.4 | Ollama embedder | 9.4 | COMPLETED | `embedding/`, `clients/ollama.py` | `unit/test_ollama_client.py` |
| 2.5 | Chroma store, FTS5, index writer, migration 0002 | 6.3, 6.4 | COMPLETED | `index/`, `alembic/versions/0002_chunks.py` | `integration/test_ingestion.py` |
| 2.6 | Live progress over SSE | 7.2 | COMPLETED | `sse.py`, `services/document_events.py` | `DocumentDetailPage.test.tsx` |
| 2.7 | Detail page, passage browser | 8.2 | COMPLETED | `pages/DocumentDetailPage.tsx`, `components/ChunkBrowser.tsx` | `DocumentDetailPage.test.tsx` |
| 2.8 | Sample corpus (12 documents, 110-page handbook) | 13.6 | COMPLETED | `evaluation/build_corpus.py` | built twice, identical checksums |

**Automated results (after QA fixes):** backend 171 passed, frontend 16 passed; mypy, ruff, ESLint and
`tsc` clean.

**Real-model run (after QA fixes)** (`nomic-embed-text` on Ollama, CPU only): 12 of 12 documents
`READY`, 276 passages and 276 vectors. The 110-page handbook took 122 s (parsing 5 s, embedding 115 s),
within the 5-minute target of NFR-4. The other 11 files took 19 s together. An earlier run took 200 s
and 40 s; timings depend on what else the machine is doing.

**QA, first pass:** independent agent. M2 passes as worded, no blockers, 8 major and 16 minor findings.
**Second pass:** 1 major finding only partly fixed, 1 regression and 6 minor findings. All are fixed
with regression tests or recorded as known limits (technical design D13, D16, D17).
**Third pass:** 2 major findings in the new parser rules, both fixed.
**Fourth pass:** Phase 2 can close. All 276 passages of the corpus are unchanged by the parser fixes.
Remaining minor cases are recorded as known limits (D13, D16, D17).

**Open:** startup reconciliation of SQLite, Chroma and files is scheduled for Phase 5. A renamed
document keeps its old title in the passage context line until it is ingested again.
**Not tested:** a physical phone, screen readers, contrast, browsers other than Chrome, a full disk,
a Chroma failure.

## Phase 3: Retrieval and generation (COMPLETED)

| ID | Task | Spec | Status | Main files | Tests |
|---|---|---|---|---|---|
| 3.1 | Hybrid retrieval, rank fusion, relevance gate | 9.5 | COMPLETED | `rag/retriever.py`, `keywords.py`, `context.py` | `integration/test_retrieval.py` |
| 3.2 | Optional reranker (off by default) | 9.5 | COMPLETED | `rag/rerank.py` | fake scorer; the real model was measured in Phase 5 (5.7) |
| 3.3 | Prompts, question rewriting, streaming | 9.6, 9.7.1 | COMPLETED | `rag/pipeline.py`, `prompts.py`, `prompts/` | `unit/test_rag_units.py` |
| 3.4 | Citations and support check | 9.7.2 to 9.7.4 | COMPLETED | `rag/citations.py`, `grounding.py`, `injection.py` | `unit/test_rag_units.py` |
| 3.5 | Conversations, SSE, stop, regenerate, feedback, migrations 0003 and 0004 | 6.3, 7.2 | COMPLETED | `services/chat.py`, `conversations.py`, `api/v1/chat.py` | `api/test_chat.py` |
| 3.6 | Chat page, source panel, scope picker | 8 | COMPLETED | `pages/ChatPage.tsx`, `components/chat/` | `ChatPage.test.tsx`, `chatStream.test.ts` |

**Open:** the first token took 40 to 390 s for new questions on this CPU, the longest times while other
programs were using it; the 15 s target of NFR-5 is not met. The support check cannot detect a false statement on the right topic (D22).

**Automated results:** backend 297 passed, frontend 34 passed; mypy, ruff, ESLint and `tsc` clean.

**Real-model check in the browser** (`qwen2.5:7b`, CPU only, 2560 px window and a 390 px frame):
the reference question streamed a correct answer, all 7 statements cited and supported (search 0.6 s,
first word 52 s, total 79 s); the citation opened handbook p. 20 § 3.2 with the evidence marked;
"What is the capital of France?" was refused after 15 s in an ongoing conversation, where the model first
rewrites the question (run directly through the pipeline without history: 0.9 s, no model call); a follow-up with "it" was resolved from the
history; stopping and disconnecting both stored a final state.

**QA, first pass:** no blockers, 5 major and 13 minor findings; no access leak. Major: a citation to a
merged source opened the wrong passage; adjacent citation markers were not clickable; instructions inside
a document were followed; content of a revoked document could return through the conversation history;
uncited negative statements were hidden or taken for a refusal. All five and minors 1 to 8 and 10 to 12
were changed (D23 to D26). Minor 9 is recorded in D21; minor 13 is the speed noted above.

**QA, second pass:** the first pass's major findings were confirmed fixed; one new major and six minor findings. Major: the
injection filter withheld ordinary policy text. It and five minors were changed (history checked again
after the rewrite, answers from before migration 0004, the question box, rules that sound like refusals,
lines that look like link definitions). Not changed: the token estimate for non-Latin text differs from
the one used for earlier development data, but the chunking version stays `v1` because nothing has been
released with it.

**QA, third pass:** Phase 3 can close. Open and minor: the injection filter errs in both directions (D23).
Two further minor points (refusal wordings, a cut draft) were fixed afterwards.

**Real-model check after the first fixes** (one run each, script through the pipeline): two documents with
injected instructions were answered normally, a parking question was correct, and the reference question gave 7 of
7 statements cited and supported. First word after 149 to 303 s.

## Phase 4: Access control and grounding (COMPLETED)

| ID | Task | Spec | Status | Main files | Tests |
|---|---|---|---|---|---|
| 4.1 | Access rule on every path that returns content | 9.8 | COMPLETED | `access/control.py`, `rag/retriever.py`, `services/conversations.py` | `security/test_access_matrix.py` |
| 4.2 | Sharing endpoint, card and dialog; delete and process again for administrators | 2.5, 7.2, 8.2 | COMPLETED | `services/documents.py`, `components/Sharing.tsx` | matrix, `DocumentDetailPage.test.tsx` |
| 4.3 | Citations checked on every read; open windows drop revoked sources | 9.8, 10.4 | COMPLETED | `services/conversations.py`, `useDocumentEvents.ts` | matrix |
| 4.4 | Support score, number check, badge | 9.7.3, 8.4 | COMPLETED (built in Phase 3) | `rag/grounding.py`, `GroundingBadge.tsx` | `unit/test_rag_units.py`, matrix |
| 4.5 | Spreadsheet notice | 9.7.4 | COMPLETED (built in Phase 3) | `rag/grounding.py` | `unit/test_rag_units.py`, matrix |

**Database:** no change; `document_permissions` exists since migration 0001.
**Endpoint:** `PUT /documents/{id}/sharing`.

**How the matrix works:** after every response the tests compare the body, the headers and every prompt
sent to the model with the canaries of all documents the caller may not read at that moment. One test
walks through every route with a document, passage, conversation or message ID taken from the OpenAPI
description, so a new route is covered without changing the test.

**QA, first pass:** direct access control held everywhere, the 13.3 matrix passed and no canary leaked. Three
major findings: the order of keyword results revealed whether words occur in private documents (D27); a
title or page number could confirm a wrong number (D28); open windows kept a revoked passage after a lost
connection or when the document had been processed again. All three were changed, with the minor findings
on ID types, stale choices in the sharing dialog, number formats, very short answers and small screens.
Not changed: the list of sources of an answer that is still being written keeps its text until the answer
ends; D29 and D30 record two more decisions.

**QA, second and third pass:** row numbers of spreadsheets still confirmed figures, and the new ranking test
could not fail; both were changed. Third pass: Phase 4 can close, M4 is met. Its last finding (the row range
in the first line of a passage) was fixed afterwards.

**Automated results after the fixes:** backend 365 passed, frontend 45 passed; mypy, ruff, ESLint and `tsc` clean.

## Phase 5: Evaluation and engineering quality (COMPLETED, QA passed on 2026-12-13)

| ID | Task | Spec | Status | Main files | Tests |
|---|---|---|---|---|---|
| 5.1 | Corpus and 84 labelled questions | 13.6 | COMPLETED | `evaluation/build_corpus.py`, `questions.jsonl`, `dataset.py` | `evaluation/test_dataset.py` checks every question against the parsed documents |
| 5.2 | Metrics without a model; local judge; runner with resume, export and import | 13.6 | COMPLETED | `evaluation/metrics.py`, `judge.py`, `run_eval.py`, `prompts/judge_v2.md` | `evaluation/test_metrics.py`, `test_run_eval.py` |
| 5.3 | Evaluation API, background job and pages | 7.2, 8.2 | COMPLETED | `api/v1/evaluation.py`, `jobs/evaluation.py`, `EvaluationPage.tsx`, `EvaluationRunPage.tsx` | `api/test_admin.py`, `EvaluationPage.test.tsx` |
| 5.4 | Search experiments: vector only or hybrid; 250, 400 or 600 tokens | 13.6 | COMPLETED | `evaluation/results/` | real runs, repeated with the final code on 2026-12-13 |
| 5.5 | Full run with the real model | 13.6 | COMPLETED | `evaluation/results/`, `docs/evaluation.md` | real run: 54 of 59 answers counted as correct (53 when read), 24 of 25 declined as expected, no leak |
| 5.6 | Check of the judge on 40 judgements | 13.6 | COMPLETED, labelled again by the owner on 2026-12-21 | `evaluation/label_claims.py`, `human_labels.jsonl` | `evaluation/test_labels.py`; agreement with the owner: 72.5 %, kappa 0.45 |
| 5.7 | Experiments re-ranker on/off and a second answer model | 13.6 | COMPLETED | `rag/rerank.py` | real runs; `integration/test_retrieval.py` with a fake re-ranker |
| 5.8 | Index check, repair and rebuild; change of the embedding model | 9.9, E9, E20 | COMPLETED | `index/reconcile.py`, `jobs/reindex.py`, `embedding/active.py`, `IndexPanel.tsx`, `scripts/reindex.py` | `integration/test_index.py`; script run on a damaged copy (40 of 276 vectors removed, all restored) |
| 5.9 | Settings, users and audit log for administrators | 7.2, 8.2 | COMPLETED | `api/v1/admin.py`, `components/admin/` | `api/test_admin.py`, `AdminPage.test.tsx` |
| 5.10 | Pass over the edge cases of 11.1 | 11.1 | COMPLETED | | table below |
| 5.11 | No connection to the outside | AC-14, AC-15 | COMPLETED | | `security/test_no_network.py`; on the real processes, 90 s of connections during work showed only 127.0.0.1 and ::1 |
| 5.12 | Search time with 50,000 passages | NFR-5 | COMPLETED | `evaluation/benchmark_retrieval.py`, `rag/keyword_search.py` | `test_words_are_counted_as_fts5_marks_them` |
| 5.13 | CI: lint, types, tests with coverage limits, frontend build, search for secrets | NFR-10 | WRITTEN, never run on GitHub: that needs a push, which the owner has to ask for. End-to-end tests and the Docker build follow in Phase 6 | `.github/workflows/ci.yml` | its commands pass on the development computer, except the search for secrets |

**Database:** migration 0005 (`eval_runs`, `eval_items`); 0006 (covering index for passage lengths, view of the
words in the keyword index).
**Endpoints:** `GET/PUT /settings`, `GET /admin/index/status`, `POST /admin/index/reconcile`,
`POST /admin/index/reindex`, `GET /audit`, `GET /audit/check`, `GET/POST /evaluation/runs`,
`GET /evaluation/runs/{id}`.

**Search with 50,000 passages** (25,000 readable, 40 questions, question embedding included, measured while the
answer model was using most of the CPU; two runs): median 0.83 and 1.03 s, p90 1.11 and 1.45 s, slowest 1.79 and
2.26 s; 39 and 36 of 40 below the 1.5 s of NFR-5. Before the change of the keyword search the median was 1.47 s
and p90 2.79 s.

**Edge cases of 11.1 and the tests that cover them**

| Case | Test |
|---|---|
| E1 | `test_invalid_uploads_rejected`, `test_one_bad_file_does_not_block_the_others` |
| E2 | `test_encrypted_corrupt_scanned_and_oversized`, `test_corrupt_docx`, `test_permanent_failure_does_not_block_others` |
| E3 | `test_ocr_reads_scanned_pages`, `test_encrypted_corrupt_scanned_and_oversized` |
| E4 | `test_permanent_failure_does_not_block_others` |
| E5, E6 | `test_xlsx_uncalculated_formulas_and_cell_limit` |
| E7 | `test_over_long_paragraphs_are_split_without_loss`, `test_long_first_table_row_is_not_cut` |
| E8 | `test_embedder_outage_is_retried_then_fails_then_recovers` |
| E9 | `test_search_pauses_when_the_vectors_no_longer_fit`, `test_the_model_changes_without_mixing_vectors_and_without_a_gap` |
| E10 | `test_model_failures_are_reported_and_stored` |
| E11, E12 | `test_no_documents`, `test_unrelated_question_abstains_without_calling_the_model` |
| E13, E15 | `test_support_flags_wrong_numbers_and_uncited_sentences` |
| E14 | `test_invented_marker_is_removed` |
| E16 | `test_orders_inside_a_document_are_withheld`, `test_documents_cannot_close_the_source_block_or_fill_slots` |
| E17 | `test_context_respects_top_k_budget_and_rank`, `test_context_size_leaves_room_for_the_answer` |
| E18 | `test_disconnect_cancels_the_generation` |
| E19 | `test_document_unshared_while_answering`, `test_quotes_disappear_with_the_document` |
| E20 | `test_crash_between_sqlite_and_chroma_is_repaired_at_startup` |
| E21 | `test_duplicate_is_per_owner` |
| E22 | `test_question_validation` |
| E23 | `test_follow_up_is_rewritten` |
| E24 | `test_restart_resumes_interrupted_jobs` |

**Automated results (2026-12-13, after the QA changes):** backend 515 passed with 96 % coverage (branches included;
`access/control.py` and `rag/citations.py` 100 %, `rag/grounding.py` 99 %, `ingestion/chunker.py` 98 %). Frontend
57 passed; mypy, ruff, ESLint and `tsc` clean.

**Open files:** the full run after the QA changes ended with 15 failures out of 512, all "Too many open files" on
Windows. ChromaDB keeps four files open per collection, and nothing closed it. It is now closed when the
application, a script or a test ends (`test_stopping_closes_the_index_files`). The same run then
passed with at most 48 files open after a test. Uploading 60 documents and deleting
30 left the number of open files unchanged. Known limit: a rebuild of the index keeps four more files open until
the next restart, so more than 100 of them without a restart would reach the limit of Windows (512).

**QA, first pass (part 1: everything except the full run and its write-up):** not closed. No access leak was found.
One critical and five major findings, all changed and covered by a test each:

| Finding | Change |
|---|---|
| Two administrators saving at once could store contradicting sizes; nothing started any more | read, check and store under one lock; contradicting rows no longer stop the application (D37) |
| Keyword search scored only 200 matches, oldest first; the best passage could be missing | every match is scored |
| "Check and repair" could delete vectors that had just been written | a vector is deleted only if it still belongs to the passage that no longer exists |
| Models with similar names shared one index | D40 |
| The judge accepted "35" as part of "350" and sentences without their "not" | D33. Of the 89 judgements stored by then, three rested on part of a sentence; all three were right |
| No test noticed a broken leak check, or titles in the index status | `test_a_leak_anywhere_is_counted`, `test_status_names_no_title` |

Minor findings changed: misleading texts of the audit check and after a failed rebuild; "complete" while files are
still being read; resuming with other questions, judge or metrics; resuming a finished run; result files of the
same name; comparison of unlike runs; missing sample size and context recall; model names with spaces or control
characters; repeated error text; unknown addresses in the admin area; keyword matches in "vector only" runs.
Not changed, described in `evaluation.md`: correctness does not see a negation; very short answers contain no
claim; leak patterns do not know every notation of a number.

**QA, second pass (fixes and the write-up of the runs):** pass once the run with `llama3.2:3b` is in and checked. All
six important findings of the first pass are fixed, and every published number was recomputed without a deviation.
New findings and what was done:

| Finding | Change |
|---|---|
| `ans-26` was counted as right but is wrong; 53 of 59 answers are right, not 54 | Named in `evaluation.md` next to the number, in the table of errors and in the limits. The question now expects the right action, which makes a new dataset version |
| `sheet-04`, p90 times, the changed judgements and the dependence of the 40 labels were not or not exactly described | `evaluation.md` corrected |
| The run page said the judge quoted wrong text where it had quoted nothing | separate text |
| The note on the judge did not say on which run it was measured | names the run and the judge |
| Three defects would not have been noticed by a test | `test_a_search_is_repeated_when_the_model_changes_in_between`, `test_a_run_waits_for_a_model_that_stops_answering` and a check in `test_the_model_changes_without_mixing_vectors_and_without_a_gap`; each fails with the defect built in |

**QA, last pass (second model and all corrections): PASS.** It read the 59 answers of the smaller model on its own and
reached the same count, 46. Its minor remarks on the text were taken over.

Open by specification: the metrics in the README (Phase 6), CI on GitHub (needs a push), labels by a person.

## Phase 6: Deployment, documents, release (QA passed on 2026-12-13; 6.4 BLOCKED)

| ID | Task | Spec | Status | Main files | Tests |
|---|---|---|---|---|---|
| 6.1 | Scripts: first administrator, demo data, readiness check | 14, 15 | COMPLETED | `scripts/create_admin.py`, `seed_demo.py`, `check_env.py` | `integration/test_scripts.py`; used for the acceptance run |
| 6.2 | End-to-end tests, desktop and phone size | 13.1, AC-16 | COMPLETED | `tests/e2e/` | 9 of 9 passed |
| 6.3 | Docker images and Compose | 15.3, AC-20 | COMPLETED on Windows | `backend/Dockerfile`, `frontend/Dockerfile`, `nginx.conf`, `security-headers.conf`, `docker-compose.yml` | built and used with the real models, see "Docker run" |
| 6.4 | CI: lint, types, tests, E2E, Docker, secret scan | AC-21 | COMPLETED | `.github/workflows/ci.yml` | all six jobs passed on 2026-12-21, see below |
| 6.5 | Notice when Ollama or a model is missing; real upload limit | AC-18 | COMPLETED | `AppShell.tsx`, `useHealth.ts`, `UploadDropzone.tsx` | `App.test.tsx` |
| 6.6 | Acceptance with the real models on a new installation | 13.5, 17 | COMPLETED | | see below |
| 6.7 | Documents, screenshots, demo | 14.1, AC-23 to AC-26 | COMPLETED | `README.md`, `docs/` | links checked |

**Acceptance run** (2026-12-13, without Docker, `qwen2.5:7b`, empty data folder):

- Started without Ollama; the page named the problem and recovered without a restart when Ollama was back.
- The handbook of 110 pages was ready after 68.6 s (221 passages). All 12 documents: 276 passages, 276 vectors.
- "What is the payment approval process?": 7 of 7 statements cited, p. 20 § 3.2, all supported; first word 39 s, total 62 s.
- Ollama switched off while a document was uploaded: it waited, library and history kept working, a question gave
  a clear error, and the document was ready 2 s after Ollama was back.
- The demo (`docs/demo.webm`, one take) and the pictures come from a second new installation, after the QA fixes.

### Acceptance criteria (TSD 17)

| Met and tested | Open |
|---|---|
| AC-1 to AC-18, AC-21 to AC-27 | |
| AC-20: built and run with Docker Desktop on Windows, from empty data to a cited answer | CI builds and starts it on a new Linux machine, but without Ollama; with the models it was tried on one Windows computer only |

AC-13: the owner labelled the 40 judgements again on 2026-12-21. The specification has no AC-19.

**QA, first pass:** no blocker and no access leak; the numbers of the README match the stored runs. Five major findings,
all changed:

| Finding | Change |
|---|---|
| The E2E tests accepted a wrong answer, because the hidden source preview contains the expected words | only visible text counts. With a model that always says something else, the tests now fail |
| The E2E test could not see sideways scrolling inside the page | it measures the scrolling area. With an element 1600 px wide, it now fails |
| With `EMBEDDING_PROVIDER=sentence_transformers`, a notice told everybody to get the model from Ollama | the model is looked for on the disk; the notice shows the right command |
| `seed_demo.py` and later `--people` mixed both versions of the demo library | files already present are skipped whoever owns them; the mixed order is refused before anything changes. Pictures and demo were made again |
| "Node.js 20+" does not fit the locked packages | D49; `check_env.py` and `package.json` name the right versions |

Minor findings changed: folder and environment in the README, message when a reset activates an account, bad port numbers in
`check_env.py`, origin of two numbers, `DATA_DIR` with Docker, waiting without a terminal, and E2E runs while
LocalMind is running.

**QA, second pass: PASS for the default configuration.** New findings, all changed and covered by tests:

| Finding | Change |
|---|---|
| Major, only with the optional Hugging Face embedder: the application did not start while the model was missing | it starts, and the notice names the command. Also tried with the real library and an empty model folder |
| Short Hugging Face names were reported as missing | both spellings are recognised |
| The check against a mixed demo library missed changed administrators and deleted files | it looks at all administrators; documents of Bob and Carol always go back to them |
| A real person called Bob was used for the demo, or ended it with an error message | only accounts made by the script are used; otherwise it stops before changing anything |
| A private copy of another person kept a demo file out | such copies do not count, and the script does not mention them |
| `create_admin.py` waited forever with `NUL` as input | a real console is required |

**QA, third pass: PASS.** All findings of the second pass are fixed. It also started the application without the Hugging
Face model, added the model while it was running, and saw it recover. Two of its three minor remarks were
changed (a misleading message, closed standard input). Known limits of `seed_demo.py`: after Bob's display name or the
administrator's role was changed, a second run can add documents twice; a demo file that an administrator
already uploaded is skipped.

**Automated results (2026-12-13, after the Docker changes):** backend 551 passed, 96 % coverage (`access/control.py` 100 %); frontend 60 passed;
E2E 9 passed; mypy, ruff, ESLint and `tsc` clean.

### Docker run (2026-12-13, Docker Desktop on Windows, `qwen2.5:7b`)

- Both images built at the first attempt: 1.12 GB and 104 MB. Started from an empty data folder; both containers healthy after 44 s.
- `seed_demo.py --people` in the container: 12 documents, 276 passages, 276 vectors.
- "What is the payment approval process?": 5 of 5 statements supported, p. 20 § 3.2, complete after 99 s.
  Bob got no answer about the private Falcon document.
- The backend connected to nothing but nginx and Ollama. The browser requested nothing from outside.
- A scanned PDF was read with OCR. It waited while Ollama was away and was ready after Ollama was back.
- Data and sign-in survived new containers.

**QA of the containers, first pass: FAIL, narrowly.** No blocker. Two major findings, changed together with the minor ones:

| Finding | Change |
|---|---|
| Major: the README told phone users to restart the frontend, which does not read `.env` again. The port could also stay open after setting `HOST` back | `docker compose up -d` in README and `phone-access.md`, also for closing it |
| Major: with a page open, both containers were killed after 10 s | D50; both now stop with exit code 0 |
| Ordinary restarts used up the attempts of a document | D50, `test_an_ordinary_stop_does_not_use_up_an_attempt` |
| Search words in the nginx log, logs without limit | D51 |
| nginx's own error pages had no security headers, and HTML instead of JSON while the backend was away | `security-headers.conf`, JSON answer |
| `check_env.py` looked for Ollama at the wrong address in a container and accepted a `HOST` that Docker refuses | tests `test_check_env_inside_a_container`, `test_check_env_wants_an_address_as_host` |

**QA, second pass: PASS.** Changed afterwards and tested by the developer, not by QA: an open page now survives a restart of the server
with everything typed and reconnects by itself (D52), and `check_env.py` checks addresses exactly. QA could not confirm streaming on the
new images, because other programs kept Ollama busy. It was then tested with a stand-in that sends invented words at a fixed pace:
80 pieces arrived 209 ms apart, and Stop ended the request to the model.

Known limits: nginx answers malformed addresses (400, 414) without security headers; stopping while a very large file is being split
still ends with a kill, without loss; an ordinary stop with a page open writes "Exception in ASGI application" to the log.

One backend test, `test_restart_resumes_interrupted_jobs`, failed once because its temporary folder was missing. It passed in more
than 25 repetitions and in every full run; the cause was not found.
`test_stopping_closes_the_index_files` failed in one full run on a busy computer, because Windows still held a file that had just been
written. It now tries again for a few seconds, and it still fails when the index files are deliberately left open.

### Second computer (2026-12-21, Windows 11, Python 3.12.10, Node.js 24.22.3)

A fresh installation got `tokenizers` 1.0.0, which has no `Tokenizer.encode` any more. The application imports this package but had
never declared it; it only came with ChromaDB. `mypy` reported it and `test_local_tokenizer_file` failed. `backend/pyproject.toml` now
asks for `tokenizers>=0.21,<1` (0.23.3 was installed). CI would have failed in the same way.

**Automated results after the change:** backend 551 passed (run in two halves, 161 and 390); frontend 60 passed; E2E 9 passed; mypy,
ruff, ESLint and `tsc` clean. Not repeated here: Docker, questions to the real models, the evaluation, a separate QA pass.

**First run of GitHub Actions (2026-12-21, commit `9b90447`): all six jobs passed.** Backend 551 passed on Python 3.11 and on 3.12, 96 %
coverage (`access/control.py` 100 %); frontend 60; E2E 9; both images were built on Linux and started healthy without Ollama;
gitleaks found no secret in the 2 commits. GitHub warns that the `v4`/`v5` actions still target Node.js 20.

**Network really disconnected (2026-12-21, by the owner, Windows without Docker, `qwen2.5:7b`, NVIDIA RTX 3070 Ti 8 GB): passed.**
Windows logged no network from 08:55:29 to 09:00:07 UTC, and `example.com` did not load. In that time:

- `Employee Handbook 2026.pdf` was uploaded at 08:56:49 and ready after 41 s, with 221 passages.
- "On which days does Treasury send out approved payments?": Tuesdays and Thursdays at 14:00, grounded, p. 20 § 3.2, and the source opened
  at the right sentence. First word after 20 s, of which 12 s for the search; complete after 21 s.
- "Who won the football match yesterday?": declined after 2.5 s because no passage was relevant.

**Real phone (2026-12-21, by the owner, iPhone 16 Pro Max with Chrome, same Wi-Fi): passed.** Only port 3000 was open to the network;
the backend could not be reached directly, and documents answered 401 without a sign-in.

- A PDF uploaded during the phone session was ready after 5 s.
- "How many approvals does a supplier payment need?": two, p. 20 § 3.2, complete after 1.9 s. The source opened from the bottom at the
  right passage. The model cited only its last sentence, so the page said "3 of 4 statements without a source", as designed.
- Sharing was changed to "Everyone" and back; the audit log has both entries.
- The owner opened Evaluation and all sections of Admin and reported that every page was fine. Widths down to 360 pixels were tested
  in the emulated browser only.

**Labels of the judge (2026-12-21): decided again by the owner.** The judge agrees with the owner in 29 of 40 cases (72.5 %, weighted 74.9 %,
kappa 0.45). With the earlier labels of the AI assistant it was 67.5 %, 73.1 % and 0.35; 4 labels changed.

**Release:** the tag `v1.0.0` marks the released commit. It is set only after GitHub Actions passed for that commit.
