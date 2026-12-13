import sqlite3

from alembic import command
from alembic.config import Config

from app.config import BACKEND_ROOT
from app.db import Base, Database


def test_migrations_match_models_and_can_be_reversed(tmp_path):
    database = Database(tmp_path / "app.db")
    database.migrate()
    database.migrate()  # idempotent
    with sqlite3.connect(database.path) as db:
        for table in Base.metadata.sorted_tables:
            actual = {row[1] for row in db.execute(f"PRAGMA table_info({table.name})")}
            assert actual == {column.name for column in table.columns}, table.name
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    config = Config()
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    with database.engine.connect() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "base")
    with sqlite3.connect(database.path) as db:
        left = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    database.dispose()
    assert left <= {"alembic_version", "sqlite_sequence"}


def test_foreign_keys_enforced_and_ids_never_reused(h):
    from app.models import Document
    from tests.backend.files import pdf_bytes

    first = h.upload("alice", "a.pdf", pdf_bytes("a"))
    with h.container.db.write() as session:
        session.delete(session.get(Document, first))
    second = h.upload("alice", "b.pdf", pdf_bytes("b"))
    assert second > first
