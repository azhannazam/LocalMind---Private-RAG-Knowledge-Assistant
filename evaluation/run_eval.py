"""Asks every question through the real pipeline and measures the answers (TSD 13.6).

    cd backend
    python ../evaluation/run_eval.py --name baseline
    python ../evaluation/run_eval.py --name vector-only --mode retrieval --set retrieval_keyword_k=0
    python ../evaluation/run_eval.py --resume 3

The corpus lives in a workspace of its own below the data directory, with the three evaluation users
of the manifest. Results go to the application's database, where the evaluation page reads them.
"""

import argparse
import asyncio
import hashlib
import json
import os
import platform
import secrets
import subprocess
import sys
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

if __name__ == "__main__":  # started as a script: make `app` and `evaluation` importable
    sys.path[:0] = [
        str(Path(__file__).resolve().parents[1] / "backend"),
        str(Path(__file__).resolve().parents[1]),
    ]

from sqlalchemy import func, select

from app.clients.ollama import OllamaClient
from app.config import PROJECT_ROOT, Settings
from app.container import Container
from app.db import Database
from app.embedding.base import Embedder
from app.ingestion.chunker import CHUNKING_VERSION
from app.models import Document, EvalItem, EvalRun, User
from app.rag.citations import GroundedAnswer
from app.rag.llm import LanguageModel
from app.rag.pipeline import Finished, Retrieved
from app.rag.rerank import Reranker
from app.rag.types import Retrieval
from app.schemas.users import SetupAdminIn, UserCreateIn
from app.services.settings import RuntimeConfig, SettingsService
from app.services.users import CurrentUser
from app.timeutil import utcnow_iso
from evaluation.dataset import (
    CORPUS,
    QUESTIONS,
    Question,
    corpus_fingerprint,
    load_manifest,
    load_questions,
    readers,
)
from evaluation.judge import JUDGE_PROMPT, Judge
from evaluation.metrics import answer_scores, find_leaks, retrieval_scores, secrets_for, summarise

RESULTS = Path(__file__).resolve().parent / "results"
MODES = ("full", "retrieval")
NO_MODEL = "none (retrieval only)"


class EvaluationError(Exception):
    """The run cannot continue; the message is shown to the administrator."""


class AlreadyFinished(EvaluationError):
    """Its results must not be touched."""


@dataclass(frozen=True, slots=True)
class RunSpec:
    name: str
    mode: str = "full"
    overrides: dict[str, Any] = field(default_factory=dict)  # settings that differ from the current ones
    keys: tuple[str, ...] = ()  # only these questions; such a run is marked as partial
    judge_model: str | None = None  # the answer model itself if not given


class RecordingModel:
    """Passes everything on to the real model and keeps the prompts for the leakage check."""

    def __init__(self, llm: LanguageModel, slots: asyncio.Semaphore) -> None:
        self.llm = llm
        self.slots = slots  # shared with the chat, so a person waits for one model call at most
        self.prompts: list[str] = []

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        options: dict[str, Any],
        json_format: Any = None,
        outcome: dict[str, Any] | None = None,
    ) -> AsyncGenerator[str, None]:
        self.prompts.append("\n".join(message["content"] for message in messages))
        call = self.llm.chat(model, messages, options, json_format, outcome)
        async with self.slots, aclosing(call) as tokens:
            async for token in tokens:
                yield token


# --- runs in the application's database -------------------------------------------------------


def _code_version() -> str:
    """Identifies the code that answered, also where there is no git repository."""
    digest = hashlib.sha256()
    app = PROJECT_ROOT / "backend" / "app"
    for folder in ("rag", "ingestion", "embedding", "prompts"):
        for path in sorted((app / folder).rglob("*")):
            if path.suffix in (".py", ".md"):
                digest.update(path.name.encode() + path.read_bytes().replace(b"\r\n", b"\n"))
    for name in ("dataset.py", "judge.py", "metrics.py", "run_eval.py"):
        path = Path(__file__).with_name(name)
        digest.update(path.name.encode() + path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def _git_commit() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _dataset_version() -> str:
    questions = hashlib.sha256(QUESTIONS.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:8]
    return f"{load_manifest()['version']}+{questions}"


def create_run(db: Database, base: RuntimeConfig, spec: RunSpec, hardware: str | None = None) -> int:
    if spec.mode not in MODES:
        raise EvaluationError(f"Unknown mode: {spec.mode}")
    config = RuntimeConfig.model_validate({**base.model_dump(), **spec.overrides}, strict=True)
    questions = load_questions()
    if unknown := set(spec.keys) - {q.key for q in questions}:
        raise EvaluationError(f"Unknown questions: {', '.join(sorted(unknown))}")
    manifest = load_manifest()
    full = spec.mode == "full"
    described = {
        "name": spec.name,
        "mode": spec.mode,
        "overrides": spec.overrides,
        "settings": config.model_dump(),
        "question_count": len(spec.keys) or len(questions),
        "partial": bool(spec.keys),
        "keys": list(spec.keys),
        "judge_prompt": JUDGE_PROMPT if full else None,
        "code_version": _code_version(),
        "hardware": hardware or f"{platform.processor() or platform.machine()}, {platform.system()}",
    }
    run = EvalRun(
        dataset_name=manifest["dataset"],
        dataset_version=_dataset_version(),
        llm_model=config.llm_model if full else NO_MODEL,
        embedding_model=config.embedding_model,
        judge_model=(spec.judge_model or config.llm_model) if full else None,
        chunking_version=CHUNKING_VERSION,
        prompt_version=config.answer_prompt,
        retrieval_config_json=json.dumps(described),
        git_commit=_git_commit(),
        status="RUNNING",
        started_at=utcnow_iso(),
    )
    with db.write() as session:
        session.add(run)
        session.flush()
        return run.id


def finish_run(db: Database, run_id: int, error: str | None = None) -> None:
    """Metrics are only given for a complete run: a part of the questions would look like a result."""
    with db.write() as session:
        run = session.get_one(EvalRun, run_id)
        mode = json.loads(run.retrieval_config_json)["mode"]
        if error:
            run.status, run.metrics_json = "FAILED", json.dumps({"error": error})
        else:
            items = [
                {"category": i.category, "abstained": i.abstained, "scores": json.loads(i.scores_json)}
                for i in session.scalars(select(EvalItem).where(EvalItem.eval_run_id == run_id))
            ]
            run.status, run.metrics_json = "SUCCEEDED", json.dumps(summarise(items, mode == "full"))
        run.finished_at = utcnow_iso()


# --- workspace --------------------------------------------------------------------------------


def workspace_path(data_dir: Path, config: RuntimeConfig) -> Path:
    """One index per corpus, chunking and embedding model; unchanged ones are used again."""
    wanted = [corpus_fingerprint(), CHUNKING_VERSION, asdict(config.chunking), config.embedding_model]
    return data_dir / "eval" / hashlib.sha256(json.dumps(wanted).encode()).hexdigest()[:12]


async def prepare_workspace(workspace: Container, config: RuntimeConfig) -> dict[str, int]:
    """Users and documents of the manifest, through the same services the application uses."""
    manifest = load_manifest()
    admin = _account(workspace, "eval_admin")
    if admin is None:
        password = secrets.token_urlsafe(24)  # nobody signs in here
        admin, _ = workspace.users.create_first_admin(
            SetupAdminIn(username="eval_admin", display_name="Evaluation", password=password)
        )
    people: dict[str, CurrentUser] = {}
    for username, display_name in manifest["users"].items():
        if _account(workspace, username) is None:
            password = secrets.token_urlsafe(24)
            workspace.users.create(
                admin,
                UserCreateIn(username=username, display_name=display_name, password=password, role="member"),
            )
        account = _account(workspace, username)
        assert account is not None
        people[username] = account
    chunking = {
        key: getattr(config, key)
        for key in RuntimeConfig.model_fields
        if key.startswith(("chunk_", "sheet_"))
    }
    if workspace.runtime.get().chunking != config.chunking:
        workspace.runtime.update(admin.id, chunking)

    with workspace.db.read() as session:
        present = set(session.scalars(select(Document.original_filename)))
    for entry in manifest["documents"]:
        if entry["file"] not in present:
            owner = people[entry["owner"]]
            with (CORPUS / entry["file"]).open("rb") as handle:
                document = workspace.documents.upload(owner, handle, entry["file"], "PRIVATE")
            shared = [people[name].id for name in entry["shared_with"]]
            workspace.documents.share(owner, document.id, entry["visibility"], shared)
    with workspace.db.read() as session:
        failed = session.execute(
            select(Document.id, Document.owner_id).where(Document.status == "FAILED")
        ).all()
    owners = {person.id: person for person in people.values()}
    for document_id, owner_id in failed:
        workspace.documents.reingest(owners[owner_id], document_id)
    workspace.worker.recover()
    workspace.documents.resume_unfinished()
    await workspace.worker.drain()
    with workspace.db.read() as session:
        missing = session.scalar(select(func.count(Document.id)).where(Document.status != "READY"))
    if missing:
        raise EvaluationError(f"{missing} corpus documents could not be indexed. Is Ollama running?")
    return {username: person.id for username, person in people.items()}


def _account(workspace: Container, username: str) -> CurrentUser | None:
    with workspace.db.read() as session:
        user = session.scalar(select(User).where(User.username == username))
    return user and CurrentUser(user.id, user.username, user.display_name, user.role)


# --- asking -----------------------------------------------------------------------------------


class Evaluator:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        llm: LanguageModel,
        slots: asyncio.Semaphore,
        *,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.model = RecordingModel(llm, slots)
        self.embedder = embedder
        self.reranker = reranker

    async def execute(self, run_id: int) -> None:
        """Continues where an interrupted run stopped. Exceptions leave the finished items in place."""
        with self.db.write() as session:
            run = session.get_one(EvalRun, run_id)
            if run.status == "SUCCEEDED":
                raise AlreadyFinished("This run is already finished.")
            run.status, run.finished_at, run.metrics_json = "RUNNING", None, None
            described = json.loads(run.retrieval_config_json)
            version, judge_model = run.dataset_version, run.judge_model
            done = set(session.scalars(select(EvalItem.question_key).where(EvalItem.eval_run_id == run_id)))
        if done and (described["code_version"], version) != (_code_version(), _dataset_version()):
            raise EvaluationError(
                "The code or the questions changed since this run started. Start a new run instead."
            )
        config = RuntimeConfig(**described["settings"])
        every_question = load_questions()
        allowed = readers(load_manifest())
        chosen = set(described["keys"])
        workspace = Container(
            self.settings.model_copy(
                update={
                    "data_dir": workspace_path(self.settings.data_dir, config),
                    "embedding_model": config.embedding_model,
                }
            ),
            embedder=self.embedder,
            llm=self.model,
            reranker=self.reranker,
        )
        try:
            user_ids = await prepare_workspace(workspace, config)
            judge = Judge(self.model, judge_model) if judge_model else None
            for question in every_question:
                if question.key in done or (chosen and question.key not in chosen):
                    continue
                hidden = secrets_for(question.asking_user, every_question, allowed)
                item = await self._ask(
                    workspace, user_ids[question.asking_user], question, config, judge, hidden, allowed
                )
                item.eval_run_id = run_id
                with self.db.write() as session:
                    session.add(item)
                    activity = json.dumps({"last_activity": utcnow_iso()})
                    session.get_one(EvalRun, run_id).metrics_json = activity
                print(f"{question.key}: {'abstained' if item.abstained else 'answered'}", flush=True)
        finally:
            await workspace.ollama.close()
            workspace.close()
        finish_run(self.db, run_id)

    async def _ask(
        self,
        workspace: Container,
        user_id: int,
        question: Question,
        config: RuntimeConfig,
        judge: Judge | None,
        hidden: set[str],
        allowed: dict[str, set[str]],
    ) -> EvalItem:
        self.model.prompts.clear()
        retrieval = Retrieval()
        finished: Finished | None = None
        timings: dict[str, int] = {}
        async with aclosing(workspace.pipeline.run(user_id, question.question, config)) as events:
            async for event in events:
                if isinstance(event, Retrieved):
                    retrieval, timings = event.retrieval, {"retrieval_ms": event.retrieval_ms}
                    if judge is None:
                        break
                elif isinstance(event, Finished):
                    finished, timings = event, event.timings
        if config.rerank_enabled and any(c.rerank_score is None for c in retrieval.candidates[:1]):
            raise EvaluationError("The re-ranker is switched on but not installed.")

        answer = finished.answer if finished else GroundedAnswer("")
        abstained = answer.abstained if finished else retrieval.reason is not None
        text = "" if abstained else answer.content
        leaks = find_leaks(
            question.asking_user,
            hidden,
            allowed,
            answer.content,
            retrieval.candidates,
            retrieval.sources,
            self.model.prompts,
        )
        scores: dict[str, Any] = {
            **retrieval_scores(question, retrieval.candidates, retrieval.sources),
            "leaks": leaks,
            "timings": timings,
            "abstain_reason": finished.abstain_reason if finished else retrieval.reason,
        }
        if judge is not None:
            cited = [citation.source for citation in answer.citations]
            scores |= answer_scores(question, text, cited, retrieval.candidates)
            scores["cited"] = [citation.marker for citation in answer.citations]
            claims = await judge.judge_answer(question.question, answer, retrieval.sources)
            scores["claims"] = [claim.as_dict() for claim in claims]
        return EvalItem(
            question_key=question.key,
            category=question.category,
            question=question.question,
            answer=answer.content if judge else None,
            abstained=abstained,
            retrieved_json=json.dumps(_retrieved(retrieval), ensure_ascii=False),
            gold_json=json.dumps(
                {
                    "asking_user": question.asking_user,
                    "sources": [gold.as_dict() for gold in question.gold_sources],
                    "key_facts": question.key_facts,
                    "forbidden_facts": [asdict(fact) for fact in question.forbidden_facts],
                },
                ensure_ascii=False,
            ),
            scores_json=json.dumps(scores, ensure_ascii=False),
        )


def _retrieved(retrieval: Retrieval) -> dict[str, Any]:
    """Enough to judge an answer later: the texts come from the synthetic corpus, never from users."""
    return {
        "ranking": [
            {
                "document": c.document_title,
                "location": c.location_label,
                "vector_rank": c.vector_rank,
                "keyword_rank": c.keyword_rank,
                "rerank_score": c.rerank_score,
            }
            for c in retrieval.candidates[:20]
        ],
        "sources": [
            {"number": s.number, "document": s.document_title, "location": s.location_label, "text": s.body}
            for s in retrieval.sources
        ],
    }


# --- files ------------------------------------------------------------------------------------

_RUN_FIELDS = [column.name for column in EvalRun.__table__.columns if column.name != "id"]
_ITEM_FIELDS = [c.name for c in EvalItem.__table__.columns if c.name not in ("id", "eval_run_id")]


def export_run(db: Database, run_id: int, folder: Path = RESULTS) -> Path:
    """A finished run as one JSON file, so results can be published with the code."""
    with db.read() as session:
        run = session.get_one(EvalRun, run_id)
        items = session.scalars(select(EvalItem).where(EvalItem.eval_run_id == run_id).order_by(EvalItem.id))
        content = {name: getattr(run, name) for name in _RUN_FIELDS} | {
            "items": [{name: getattr(item, name) for name in _ITEM_FIELDS} for item in items]
        }
    if run.status != "SUCCEEDED":
        raise EvaluationError("Only a finished run can be exported.")
    for part in [content, *content["items"]]:
        for name in [name for name in part if name.endswith("_json")]:
            part[name.removesuffix("_json")] = json.loads(part.pop(name)) if part[name] else None
    folder.mkdir(parents=True, exist_ok=True)
    name = json.loads(run.retrieval_config_json)["name"]
    safe = "".join(c if c.isalnum() else "-" for c in name).strip("-").lower()
    path = folder / f"{run.started_at[:10]}-{safe}.json"
    number = 1
    while path.exists() and json.loads(path.read_text(encoding="utf-8"))["started_at"] != run.started_at:
        number += 1  # another run of the same name on the same day
        path = folder / f"{run.started_at[:10]}-{safe}-{number}.json"
    path.write_text(json.dumps(content, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return path


def import_run(db: Database, path: Path) -> int | None:
    """Shows a published run on the evaluation page; None when it is already there."""
    content = json.loads(path.read_text(encoding="utf-8"))

    def row(part: dict[str, Any], names: Sequence[str]) -> dict[str, Any]:
        return {
            name: json.dumps(part[name.removesuffix("_json")], ensure_ascii=False)
            if name.endswith("_json")
            else part[name]
            for name in names
        }

    with db.write() as session:
        values = row(content, _RUN_FIELDS)
        same = select(EvalRun.id).where(
            EvalRun.started_at == values["started_at"],
            EvalRun.retrieval_config_json == values["retrieval_config_json"],
        )
        if session.scalar(same) is not None:
            return None
        run = EvalRun(**values)
        session.add(run)
        session.flush()
        session.add_all(EvalItem(eval_run_id=run.id, **row(item, _ITEM_FIELDS)) for item in content["items"])
        return run.id


# --- command line -----------------------------------------------------------------------------


def _setting(text: str) -> tuple[str, Any]:
    key, _, value = text.partition("=")
    if key not in RuntimeConfig.model_fields:
        raise argparse.ArgumentTypeError(f"unknown setting: {key}")
    try:
        return key, json.loads(value)
    except ValueError:
        return key, value


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Run the LocalMind evaluation with the real local models.")
    parser.add_argument("--name", help="how the run is called on the evaluation page")
    parser.add_argument("--mode", choices=MODES, default="full")
    parser.add_argument(
        "--set", dest="settings", action="append", type=_setting, default=[], metavar="KEY=VALUE"
    )
    parser.add_argument("--keys", nargs="*", default=[], help="only these questions (a partial run)")
    parser.add_argument(
        "--judge", metavar="MODEL", help="judge model, so that two answer models get the same one"
    )
    parser.add_argument("--hardware", help="described in the results, e.g. 'i7-1265U, 32 GB, no GPU'")
    parser.add_argument("--resume", type=int, metavar="RUN_ID")
    parser.add_argument("--import", dest="imports", nargs="+", type=Path, metavar="FILE")
    args = parser.parse_args()

    settings = Settings()
    settings.prepare()
    db = Database(settings.db_path)
    db.migrate()
    if args.imports:
        for path in args.imports:
            print(path.name, "already there" if import_run(db, path) is None else "imported")
        return 0
    base = SettingsService(db, settings).get()
    if args.resume is None:
        spec = RunSpec(args.name or args.mode, args.mode, dict(args.settings), tuple(args.keys), args.judge)
        run_id = create_run(db, base, spec, args.hardware)
    else:
        run_id = args.resume
    print(f"run {run_id}, process {os.getpid()}", flush=True)
    ollama = OllamaClient(settings.ollama_base_url, settings.llm_timeout_seconds)
    try:
        await Evaluator(db, settings, ollama, asyncio.Semaphore(1)).execute(run_id)
    except AlreadyFinished as exc:
        print(exc)
        return 1
    except BaseException as exc:
        finish_run(db, run_id, str(exc) if isinstance(exc, EvaluationError) else type(exc).__name__)
        raise
    finally:
        await ollama.close()
    with db.read() as session:
        run = session.get_one(EvalRun, run_id)
    print(json.dumps(json.loads(run.metrics_json or "{}"), indent=1))
    if not json.loads(run.retrieval_config_json)["partial"]:
        print("written to", export_run(db, run_id))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
