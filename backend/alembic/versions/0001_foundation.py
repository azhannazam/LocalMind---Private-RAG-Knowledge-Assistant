"""Users, documents, permissions, jobs, audit log, settings (TSD 6.3)."""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

STATEMENTS = [
    """CREATE TABLE users (
      id            INTEGER PRIMARY KEY,
      username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
      display_name  TEXT NOT NULL,
      password_hash TEXT NOT NULL,
      role          TEXT NOT NULL CHECK (role IN ('admin','member')),
      is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
      created_at    TEXT NOT NULL,
      last_login_at TEXT
    )""",
    # Addition (D2): signed cookies need a deny-list to make logout effective.
    """CREATE TABLE revoked_sessions (
      session_id TEXT PRIMARY KEY,
      expires_at TEXT NOT NULL
    )""",
    # AUTOINCREMENT (D1): a document ID is never reused after deletion.
    """CREATE TABLE documents (
      id                 INTEGER PRIMARY KEY AUTOINCREMENT,
      owner_id           INTEGER NOT NULL REFERENCES users(id),
      title              TEXT NOT NULL,
      original_filename  TEXT NOT NULL,
      stored_path        TEXT NOT NULL,
      file_type          TEXT NOT NULL CHECK (file_type IN ('PDF','DOCX','XLSX','TXT','MD','CSV')),
      mime_type          TEXT NOT NULL,
      file_size_bytes    INTEGER NOT NULL CHECK (file_size_bytes > 0),
      sha256             TEXT NOT NULL CHECK (length(sha256) = 64),
      visibility         TEXT NOT NULL DEFAULT 'PRIVATE' CHECK (visibility IN ('PRIVATE','SHARED','ALL')),
      status             TEXT NOT NULL DEFAULT 'UPLOADED' CHECK (status IN
                           ('UPLOADED','QUEUED','PARSING','CHUNKING','EMBEDDING','READY','FAILED','DELETING')),
      progress           REAL NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 1),
      page_count         INTEGER,
      sheet_count        INTEGER,
      chunk_count        INTEGER NOT NULL DEFAULT 0,
      token_count        INTEGER NOT NULL DEFAULT 0,
      used_ocr           INTEGER NOT NULL DEFAULT 0 CHECK (used_ocr IN (0,1)),
      embedding_model    TEXT,
      chunking_version   TEXT,
      error_code         TEXT,
      error_message      TEXT,
      timings_json       TEXT,
      created_at         TEXT NOT NULL,
      updated_at         TEXT NOT NULL,
      ready_at           TEXT,
      UNIQUE (owner_id, sha256)
    )""",
    "CREATE INDEX ix_documents_owner      ON documents(owner_id, status)",
    "CREATE INDEX ix_documents_visibility ON documents(visibility, status)",
    """CREATE TABLE document_permissions (
      id           INTEGER PRIMARY KEY,
      document_id  INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
      user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      granted_by   INTEGER NOT NULL REFERENCES users(id),
      granted_at   TEXT NOT NULL,
      UNIQUE (document_id, user_id)
    )""",
    "CREATE INDEX ix_docperm_user ON document_permissions(user_id)",
    """CREATE TABLE jobs (
      id           INTEGER PRIMARY KEY,
      job_type     TEXT NOT NULL CHECK (job_type IN
                     ('INGEST_DOCUMENT','DELETE_DOCUMENT','REINDEX_DOCUMENT','REINDEX_ALL','RUN_EVALUATION')),
      payload_json TEXT NOT NULL,
      status       TEXT NOT NULL DEFAULT 'QUEUED'
                   CHECK (status IN ('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED')),
      attempts     INTEGER NOT NULL DEFAULT 0,
      max_attempts INTEGER NOT NULL DEFAULT 3,
      run_after    TEXT NOT NULL,
      locked_at    TEXT,
      progress     REAL NOT NULL DEFAULT 0,
      last_error   TEXT,
      created_at   TEXT NOT NULL,
      finished_at  TEXT
    )""",
    "CREATE INDEX ix_jobs_pick ON jobs(status, run_after)",
    """CREATE TABLE audit_log (
      id            INTEGER PRIMARY KEY,
      occurred_at   TEXT NOT NULL,
      actor_type    TEXT NOT NULL CHECK (actor_type IN ('USER','SYSTEM')),
      actor_user_id INTEGER REFERENCES users(id),
      action        TEXT NOT NULL,
      entity_type   TEXT NOT NULL,
      entity_id     INTEGER,
      detail_json   TEXT,
      prev_hash     TEXT NOT NULL,
      entry_hash    TEXT NOT NULL UNIQUE
    )""",
    "CREATE INDEX ix_audit_time   ON audit_log(occurred_at)",
    "CREATE INDEX ix_audit_entity ON audit_log(entity_type, entity_id)",
    """CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END""",
    """CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END""",
    """CREATE TABLE settings (
      key        TEXT PRIMARY KEY,
      value_json TEXT NOT NULL,
      updated_by INTEGER REFERENCES users(id),
      updated_at TEXT NOT NULL
    )""",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for table in ("settings", "audit_log", "jobs", "document_permissions", "documents", "revoked_sessions", "users"):
        op.execute(f"DROP TABLE {table}")
