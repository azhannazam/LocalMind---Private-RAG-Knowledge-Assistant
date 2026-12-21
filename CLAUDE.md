# LocalMind: instructions for Claude

Private RAG assistant that runs completely on one computer: FastAPI + SQLite + ChromaDB (`backend/`), React (`frontend/`),
Ollama for the models. All six phases are built. **Start with "Where to continue".**

## Where to continue

State on 2026-12-13: phases 1 to 6 are done and each passed its QA. Docker was built, used and passed its own QA on
Windows. Details and test results: `docs/implementation-progress.md`, Phase 6.

Still open before the release v1.0.0:

1. **Done on 2026-12-21:** the code is on GitHub (`origin`, private) and GitHub Actions passed at the first run (AC-21, AC-27).
   After every push, check that `.github/workflows/ci.yml` still passes.
2. **Done on 2026-12-21:** the owner used every page on an iPhone 16 Pro Max on the same Wi-Fi (AC-16).
3. **Done on 2026-12-21:** the owner used it with the network really disconnected, from upload to cited answer (AC-14).
4. **A person reviews the 40 labels** of the evaluation judge. From `backend`, with the virtual environment active:
   `python ../evaluation/label_claims.py label --name "Your name" --review` (AC-13).
5. Then update the README ("Not tested yet"), the AC table in the progress document, and tag `v1.0.0`.

Not tested either: Docker on macOS, Docker on Linux with real models (CI starts it without Ollama), browsers other than Chromium, screen readers.

## First start on a new computer

`backend/.venv` and `node_modules` contain paths and programs of the old computer. If they came along, do not use them:
ask the owner, then delete and install again. Downloads need the owner's permission (see below).

1. Install Ollama, then `ollama pull qwen2.5:7b`, `ollama pull nomic-embed-text` (5 GB), and `llama3.2:3b` for a slow computer.
2. Python 3.11+ and Node.js 22.22.2+, 24.15+ or 26+. Create `backend/.venv`, then install as in README section 6.
3. For the E2E tests: `npm ci` and `npx playwright install chromium` in `tests/e2e`.
4. `python scripts/check_env.py` names what is missing. Then run all tests below before changing anything.
5. Start it with README section 7, with or without Docker. `data/` starts empty: create the administrator, then run
   `scripts/seed_demo.py --people` for the demo.

## Which document says what

| File | Content |
|---|---|
| `Project_3_Technical_Specification.md` | Source of truth. **Never edit or reformat it** |
| `docs/implementation-progress.md` | What is done, test results, QA findings |
| `docs/technical-design.md` | Design, and in section 4 every deviation from the specification (D1 to D52) |
| `docs/project-understanding.md`, `docs/implementation-roadmap.md` | Scope and plan |
| `docs/evaluation.md`, `docs/access-control.md`, `docs/architecture.md` | Measured quality, access rules, structure |

## Rules of the owner

- Follow the specification: [C] exactly, [R] unless there is a concrete reason (record it in `technical-design.md`
  section 4), [A] verify, [Q] use the default. Do not silently remove or weaken a confirmed requirement.
- Everything runs locally. No paid or cloud AI service, no LangChain or LlamaIndex, no telemetry. Model names stay configurable.
- Access control is decided in `backend/app/access/control.py` only, before text reaches the model. An administrator has no
  automatic access to private documents. The leakage tests must pass before every release.
- No simulated AI, hardcoded answers or invented citations in the application. No document, question or answer text in logs.
- Never claim that something works or passes without having run it. Never invent evaluation numbers.
- Each phase or larger change is tested by a separate QA agent before the next one starts.
- Ask before deleting data, overwriting the owner's files or downloading anything. Commit, push and tag only when asked.
- Keep the documents above up to date with every change.

## Checks

```bash
cd backend    # virtual environment active
ruff check . ../tests ../evaluation ../scripts
ruff format --check . ../tests ../evaluation ../scripts
mypy app
pytest                                     # without path arguments; choose tests with -k

cd ../frontend && npm run lint && npm run typecheck && npm test && npm run build
cd ../tests/e2e && npm test                # uses ports 8210 and 3210
```

They need neither Ollama nor the internet. Expected on 2026-12-13: backend 551 passed, frontend 60, E2E 9.

## Known traps

- Windows: start Vitest from a path with a **capital** drive letter (`C:\...`). With `c:\...` it reports "failed to find the current suite".
- Ollama answers one request at a time. Other programs that use it make LocalMind look frozen; `curl localhost:11434/api/ps`
  and the processor load show it. Without a graphics card, the first word can take minutes anyway.
- `docker compose restart` does not read `.env` again; `docker compose up -d` does.
- Scripts may write to SQLite and the file folder while the application runs, but never to the ChromaDB folder (D47).
- `*.md` is excluded in `ruff.toml` on purpose: `ruff format .` once rewrote the specification.
