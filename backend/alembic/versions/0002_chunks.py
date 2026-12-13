"""Chunks and their FTS5 keyword index (TSD 6.3)."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

STATEMENTS = [
    """CREATE TABLE chunks (
      id            INTEGER PRIMARY KEY AUTOINCREMENT,
      document_id   INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
      chunk_index   INTEGER NOT NULL CHECK (chunk_index >= 0),
      content_type  TEXT NOT NULL CHECK (content_type IN ('TEXT','TABLE','SHEET_ROWS','SHEET_SUMMARY')),
      text          TEXT NOT NULL,
      token_count   INTEGER NOT NULL CHECK (token_count > 0),
      page_start    INTEGER,
      page_end      INTEGER,
      section_path  TEXT,
      sheet_name    TEXT,
      row_start     INTEGER,
      row_end       INTEGER,
      vector_id     TEXT NOT NULL UNIQUE,
      embedding_model TEXT NOT NULL,
      created_at    TEXT NOT NULL,
      UNIQUE (document_id, chunk_index),
      CHECK (page_start IS NULL OR page_end IS NULL OR page_start <= page_end),
      CHECK (row_start  IS NULL OR row_end  IS NULL OR row_start  <= row_end)
    )""",
    "CREATE INDEX ix_chunks_document ON chunks(document_id, chunk_index)",
    """CREATE VIRTUAL TABLE chunks_fts USING fts5(
      text, content='chunks', content_rowid='id', tokenize='porter unicode61'
    )""",
    """CREATE TRIGGER chunks_ai AFTER INSERT ON chunks BEGIN
      INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
    END""",
    """CREATE TRIGGER chunks_ad AFTER DELETE ON chunks BEGIN
      INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
    END""",
    """CREATE TRIGGER chunks_au AFTER UPDATE ON chunks BEGIN
      INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
      INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
    END""",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE chunks_fts")
    op.execute("DROP TABLE chunks")
