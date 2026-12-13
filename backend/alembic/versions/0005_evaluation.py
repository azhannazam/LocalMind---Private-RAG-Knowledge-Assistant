"""Evaluation runs and their items (TSD 6.3)."""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

STATEMENTS = [
    """CREATE TABLE eval_runs (
      id               INTEGER PRIMARY KEY AUTOINCREMENT,
      dataset_name     TEXT NOT NULL,
      dataset_version  TEXT NOT NULL,
      llm_model        TEXT NOT NULL,
      embedding_model  TEXT NOT NULL,
      judge_model      TEXT,
      chunking_version TEXT NOT NULL,
      prompt_version   TEXT NOT NULL,
      retrieval_config_json TEXT NOT NULL,
      git_commit       TEXT,
      status           TEXT NOT NULL CHECK (status IN ('RUNNING','SUCCEEDED','FAILED')),
      metrics_json     TEXT,
      started_at       TEXT NOT NULL,
      finished_at      TEXT
    )""",
    """CREATE TABLE eval_items (
      id            INTEGER PRIMARY KEY,
      eval_run_id   INTEGER NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
      question_key  TEXT NOT NULL,
      category      TEXT NOT NULL CHECK (category IN ('ANSWERABLE','UNANSWERABLE','ACCESS_PROBE','MULTI_DOC','SPREADSHEET')),
      question      TEXT NOT NULL,
      answer        TEXT,
      abstained     INTEGER NOT NULL CHECK (abstained IN (0,1)),
      retrieved_json TEXT,
      gold_json     TEXT,
      scores_json   TEXT NOT NULL,
      UNIQUE (eval_run_id, question_key)
    )""",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE eval_items")
    op.execute("DROP TABLE eval_runs")
