"""What keyword ranking needs, without reading the text of the passages.

Covering index: which passages belong to a set of documents and how long they are.

Both are needed for every passage a user may read. Without this index SQLite reads the whole
rows, text included. The old index repeated the one behind UNIQUE (document_id, chunk_index).

`chunks_terms` is a view of the FTS5 index: every word with its passages and positions. It stores nothing.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX ix_chunks_document")
    op.execute("CREATE INDEX ix_chunks_lengths ON chunks(document_id, token_count)")
    op.execute("CREATE VIRTUAL TABLE chunks_terms USING fts5vocab(chunks_fts, instance)")


def downgrade() -> None:
    op.execute("DROP TABLE chunks_terms")
    op.execute("DROP INDEX ix_chunks_lengths")
    op.execute("CREATE INDEX ix_chunks_document ON chunks(document_id, chunk_index)")
