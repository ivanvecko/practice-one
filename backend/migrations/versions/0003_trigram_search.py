"""trigram search: the pg_trgm extension for the agent's typo-tolerant name search

pg_trgm compares texts by their trigrams (every run of three letters), so "Coper Falcon"
still finds "Copper Falcon". The `search` tool uses its `similarity()` and
`word_similarity()` functions. No index is needed: the tables have a few hundred rows.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-02 11:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
