"""The command line helpers of `scripts/`."""

import importlib.util
import os
import shutil
import subprocess
import sys
from types import ModuleType, SimpleNamespace

import pytest
from sqlalchemy import delete, func, select, update

from app.config import PROJECT_ROOT, Settings
from app.models import Document, EvalRun, User


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def run(monkeypatch, settings):
    monkeypatch.setattr(sys, "path", list(sys.path))

    def execute(name: str, *arguments: str, password: str = "a long test passphrase"):
        module = load(name)
        monkeypatch.setattr(module, "Settings", lambda: settings)
        monkeypatch.setattr("getpass.getpass", lambda _: password)
        if name == "create_admin":
            monkeypatch.setattr(module, "_has_terminal", lambda: True)
        monkeypatch.setattr(sys, "argv", [name, *arguments])
        return module.main()

    return execute


def login(h, username: str, password: str) -> int:
    body = {"username": username, "password": password}
    return h.anonymous().post("/api/v1/auth/login", json=body).status_code


def test_create_admin_and_reset_a_password(run, h, capsys):
    assert run("create_admin", "root", "--name", "Root") == 0
    assert run("create_admin", "second", password="another long passphrase") == 0
    with h.container.db.read() as session:
        assert session.execute(select(User.username, User.role).order_by(User.id)).all() == [
            ("root", "admin"),
            ("second", "admin"),
        ]
    assert run("create_admin", "ROOT", "--reset", password="a replaced passphrase") == 0
    assert login(h, "root", "a long test passphrase") == 401
    assert login(h, "root", "a replaced passphrase") == 200
    assert "passphrase" not in capsys.readouterr().out
    with pytest.raises(SystemExit, match="already exists"):
        run("create_admin", "root")
    with pytest.raises(SystemExit, match="no account"):
        run("create_admin", "nobody", "--reset")
    with pytest.raises(SystemExit) as refused:
        run("create_admin", "third", password="tooshort1")
    assert "password" in str(refused.value) and "tooshort1" not in str(refused.value)


def test_demo_documents_keep_their_access_rights(run, h, capsys):
    assert run("seed_demo") == 1
    h.user("admin")
    assert run("seed_demo", "--people") == 0
    shown = capsys.readouterr().out
    assert "12 documents added" in shown
    h.drain()

    def titles(username: str) -> set[str]:
        password = next(line.split()[3] for line in shown.splitlines() if f"Account {username}," in line)
        client = h.anonymous()
        signed_in = client.post("/api/v1/auth/login", json={"username": username, "password": password})
        assert signed_in.status_code == 200
        return {d["title"] for d in client.get("/api/v1/documents?page_size=50").json()["items"]}

    bob, carol = titles("bob"), titles("carol")
    assert "Executive Compensation Guidelines" in bob and "Project Falcon Brief" not in bob
    assert bob - carol == {
        "Executive Compensation Guidelines",
        "Incident Response Plan",
        "Vendor List 2026",
    }
    with h.container.db.read() as session:
        assert set(session.scalars(select(Document.status))) == {"READY"}
        runs = session.scalar(select(func.count(EvalRun.id)))
    assert runs and runs > 1
    assert run("seed_demo", "--people") == 0
    again = capsys.readouterr().out
    assert "0 documents added" in again and "0 evaluation results" in again
    assert "password" not in again


def test_reset_says_that_it_activates_the_account(run, h, capsys):
    h.user("admin")
    bob = h.user("bob").get("/api/v1/auth/me").json()["id"]
    assert h.user("admin").patch(f"/api/v1/users/{bob}", json={"is_active": False}).status_code == 200
    assert run("create_admin", "bob", "--reset") == 0
    assert "active again" in capsys.readouterr().out
    assert login(h, "bob", "a long test passphrase") == 200


def test_demo_is_not_mixed_from_both_versions(run, h, capsys):
    h.user("admin")

    def state():
        with h.container.db.read() as session:
            return (
                session.execute(select(Document.title, Document.owner_id, Document.visibility)).all(),
                session.scalar(select(func.count(User.id))),
            )

    assert run("seed_demo") == 0
    alone = state()
    assert run("seed_demo", "--people") == 1
    assert "Nothing was changed" in capsys.readouterr().out
    assert state() == alone


def test_create_admin_without_a_terminal_ends_at_once(tmp_path):
    script = PROJECT_ROOT / "scripts" / "create_admin.py"
    done = subprocess.run(
        [sys.executable, str(script), "root"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "DATA_DIR": str(tmp_path)},
    )
    assert done.returncode == 1 and "Run this in a terminal" in done.stderr


def _owners(h) -> dict[str, str]:
    with h.container.db.read() as session:
        rows = session.execute(select(Document.title, User.username).join(User, User.id == Document.owner_id))
        return {title: owner for title, owner in rows}


def test_demo_is_not_mixed_after_the_administrators_changed(run, h):
    h.user("zoe")
    with h.container.db.write() as session:
        session.execute(update(User).values(role="admin"))
    assert run("seed_demo") == 0
    assert run("create_admin", "aaron") == 0  # now the first one by name
    with h.container.db.write() as session:
        session.execute(update(User).where(User.username == "zoe").values(is_active=False))
        session.execute(delete(Document).where(Document.title.like("Remote Work%")))
    before = _owners(h)
    assert run("seed_demo", "--people") == 1
    assert _owners(h) == before


def test_demo_restores_a_deleted_document_to_its_owner(run, h):
    h.user("admin")
    assert run("seed_demo", "--people") == 0
    before = _owners(h)
    with h.container.db.write() as session:
        session.execute(delete(Document).where(Document.title == "Executive Compensation Guidelines"))
    assert run("seed_demo") == 0
    assert _owners(h) == before and before["Executive Compensation Guidelines"] == "bob"


def test_demo_leaves_a_real_bob_alone(run, h, capsys):
    h.user("admin")
    assert run("create_admin", "Bob") == 0
    assert run("seed_demo", "--people") == 1
    assert "already an account called bob" in capsys.readouterr().out
    assert _owners(h) == {}
    with h.container.db.read() as session:
        assert session.scalar(select(func.count(User.id))) == 2


def test_demo_does_not_depend_on_private_copies_of_others(run, h, capsys):
    h.user("admin")
    handbook = PROJECT_ROOT / "sample-data" / "Visitor Parking Notice.docx"
    h.upload("dave", handbook.name, handbook.read_bytes())
    assert run("seed_demo") == 0
    shown = capsys.readouterr().out
    assert "12 documents added" in shown and "already there" not in shown


def test_demo_with_people_is_not_loaded_again_for_the_administrator(run, h):
    h.user("admin")
    assert run("seed_demo", "--people") == 0
    assert run("seed_demo") == 0
    with h.container.db.read() as session:
        assert session.scalar(select(func.count(Document.id))) == 12


def test_demo_without_other_people_shares_with_nobody_by_name(run, h):
    h.user("admin")
    assert run("seed_demo") == 0
    with h.container.db.read() as session:
        assert session.scalar(select(func.count(User.id))) == 1
        found = dict(session.execute(select(Document.title, Document.visibility)).all())
    assert found["Incident Response Plan"] == found["Project Falcon Brief"] == "PRIVATE"
    assert found["Employee Handbook 2026"] == "ALL"


def test_check_env_reports_problems(monkeypatch, tmp_path, capsys):
    module = load("check_env")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    for key in module.DEFAULTS:
        monkeypatch.delenv(key, raising=False)
    (tmp_path / ".env").write_text(
        "# comment\nOLLAMA_BASE_URL=http://127.0.0.1:9\nHOST=0.0.0.0\nOCR_ENABLED=true\n", encoding="utf-8"
    )
    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert module.main() == 1
    shown = capsys.readouterr().out
    assert "Ollama does not answer" in shown and "Tesseract was not found" in shown
    assert "everyone in the same network" in shown and "2 problems found" in shown


@pytest.mark.parametrize(
    ("version", "good"),
    [("v20.19.0", False), ("v22.12.0", False), ("v22.22.2", True), ("v23.1.0", False), ("v24.18.0", True),
     ("v25.0.0", False), ("v26.0.0", True), ("", False)],
)  # fmt: skip
def test_check_env_node_version(monkeypatch, version, good):
    module = load("check_env")
    monkeypatch.setattr(module.shutil, "which", lambda _: "node")
    monkeypatch.setattr(module.subprocess, "run", lambda *_, **__: SimpleNamespace(stdout=version))
    assert module.check_node()[0] == (module.OK if good else module.PROBLEM)


@pytest.mark.parametrize("port", ["abc", "99999", "0", "-1"])
def test_check_env_bad_port(port):
    module = load("check_env")
    assert module.check_port("Port", port)[0] == module.PROBLEM


def test_check_env_wants_an_address_as_host():
    module = load("check_env")
    states = [
        module.check_network({"HOST": host})[0] for host in ("127.0.0.1", "0.0.0.0", "localhost", "1.1")
    ]
    assert states == [module.OK, module.NOTE, module.PROBLEM, module.PROBLEM]


def test_check_env_names_the_missing_model(monkeypatch):
    module = load("check_env")

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self, *_):
            return b'{"models": [{"name": "nomic-embed-text:latest"}]}'

    class Opener:
        def open(self, *_, **__):
            return Reply()

    monkeypatch.setattr(module.urllib.request, "build_opener", lambda *_: Opener())
    states = dict((text, state) for state, text in module.check_ollama(dict(module.DEFAULTS)))
    assert states["Model missing. Run: ollama pull qwen2.5:7b"] == module.PROBLEM
    assert states["Model nomic-embed-text"] == module.OK


def test_check_env_inside_a_container(monkeypatch, capsys):
    """There, `localhost` is the container itself, and the ports and Node.js of the computer are unknown."""
    module = load("check_env")
    asked = []

    class Opener:
        def open(self, url, **_):
            asked.append(url)
            raise OSError

    monkeypatch.setattr(module.urllib.request, "build_opener", lambda *_: Opener())
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://host.docker.internal:11434")
    monkeypatch.setattr(module, "IN_CONTAINER", True)
    assert module.main() == 1
    shown = capsys.readouterr().out
    assert "Docker Compose" in shown and "Port" not in shown and "Node.js" not in shown
    monkeypatch.setattr(module, "IN_CONTAINER", False)
    module.main()
    assert asked == ["http://host.docker.internal:11434/api/tags", "http://localhost:11434/api/tags"]


def test_settings_example_has_every_documented_key():
    """`.env.example` and the settings of the application must not drift apart."""
    lines = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    keys = {line.split("=")[0].lower() for line in lines if line and not line.startswith("#")}
    outside = {"host", "frontend_port", "backend_port", "anonymized_telemetry"}
    assert keys - outside <= set(Settings.model_fields)
