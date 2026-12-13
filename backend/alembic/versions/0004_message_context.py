"""Which documents an answer was built from, directly or through earlier answers (BR-1)."""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE messages ADD COLUMN context_document_ids TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE messages DROP COLUMN context_document_ids")
