"""Conversations, answers, citations, retrieval log and feedback (TSD 6.3)."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

STATEMENTS = [
    """CREATE TABLE conversations (
      id          INTEGER PRIMARY KEY AUTOINCREMENT,
      user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      title       TEXT NOT NULL DEFAULT 'New conversation',
      scope_json  TEXT,
      created_at  TEXT NOT NULL,
      updated_at  TEXT NOT NULL
    )""",
    "CREATE INDEX ix_conversations_user ON conversations(user_id, updated_at)",
    """CREATE TABLE messages (
      id                  INTEGER PRIMARY KEY AUTOINCREMENT,
      conversation_id     INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
      role                TEXT NOT NULL CHECK (role IN ('user','assistant')),
      content             TEXT NOT NULL DEFAULT '',
      status              TEXT NOT NULL CHECK (status IN ('COMPLETE','STREAMING','ABSTAINED','FAILED','CANCELLED')),
      standalone_question TEXT,
      abstain_reason      TEXT CHECK (abstain_reason IN ('NO_DOCUMENTS','NO_RELEVANT_CONTEXT','MODEL_ABSTAINED')),
      model_name          TEXT,
      prompt_version      TEXT,
      retrieval_config_json TEXT,
      grounding_score     REAL CHECK (grounding_score BETWEEN 0 AND 1),
      sentence_count      INTEGER,
      uncited_sentence_count INTEGER,
      weak_support_count  INTEGER,
      retrieval_ms        INTEGER,
      first_token_ms      INTEGER,
      total_ms            INTEGER,
      error_code          TEXT,
      created_at          TEXT NOT NULL
    )""",
    "CREATE INDEX ix_messages_conversation ON messages(conversation_id, id)",
    """CREATE TABLE message_citations (
      id              INTEGER PRIMARY KEY,
      message_id      INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
      marker          INTEGER NOT NULL CHECK (marker >= 1),
      chunk_id        INTEGER REFERENCES chunks(id) ON DELETE SET NULL,
      document_id     INTEGER REFERENCES documents(id) ON DELETE SET NULL,
      document_title  TEXT NOT NULL,
      location_label  TEXT NOT NULL,
      snippet         TEXT NOT NULL,
      support_score   REAL CHECK (support_score BETWEEN 0 AND 1),
      UNIQUE (message_id, marker)
    )""",
    "CREATE INDEX ix_citations_document ON message_citations(document_id)",
    "CREATE INDEX ix_citations_chunk ON message_citations(chunk_id)",
    """CREATE TABLE retrieval_results (
      id            INTEGER PRIMARY KEY,
      message_id    INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
      chunk_id      INTEGER REFERENCES chunks(id) ON DELETE SET NULL,
      document_id   INTEGER REFERENCES documents(id) ON DELETE SET NULL,
      vector_rank   INTEGER,
      vector_distance REAL,
      keyword_rank  INTEGER,
      bm25_score    REAL,
      rrf_score     REAL,
      rerank_score  REAL,
      final_rank    INTEGER,
      used_in_context INTEGER NOT NULL DEFAULT 0 CHECK (used_in_context IN (0,1)),
      source_number INTEGER
    )""",
    "CREATE INDEX ix_retrieval_message ON retrieval_results(message_id, final_rank)",
    "CREATE INDEX ix_retrieval_chunk ON retrieval_results(chunk_id)",
    "CREATE INDEX ix_retrieval_document ON retrieval_results(document_id)",
    """CREATE TABLE feedback (
      id          INTEGER PRIMARY KEY,
      message_id  INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
      user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      rating      INTEGER NOT NULL CHECK (rating IN (-1, 1)),
      comment     TEXT,
      created_at  TEXT NOT NULL,
      UNIQUE (message_id, user_id)
    )""",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    for table in ("feedback", "retrieval_results", "message_citations", "messages", "conversations"):
        op.execute(f"DROP TABLE {table}")
