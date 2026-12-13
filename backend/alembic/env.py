"""Runs either on a connection handed over by `Database.migrate()` or on the configured database."""

from alembic import context

from app.config import Settings
from app.db import make_engine


def _run(connection) -> None:
    context.configure(connection=connection, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    _run(connection)
else:
    settings = Settings()
    settings.prepare()
    with make_engine(settings.db_path).connect() as conn:
        _run(conn)
