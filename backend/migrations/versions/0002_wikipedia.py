"""wikipedia: pgvector, wiki_articles, wiki_chunks, and each title's article link

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01 13:49:58.354001

"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Created and dropped explicitly: `op.add_column` doesn't create a Postgres enum type the
# way `op.create_table` does.
wiki_match = sa.Enum("override", "wikidata", "search", name="wiki_match")


def upgrade() -> None:
    """Upgrade schema."""
    # pgvector adds the `vector` column type and the distance operators (<=> and others).
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "wiki_articles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("page_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("revision_id", sa.BigInteger(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wiki_articles")),
        sa.UniqueConstraint("page_id", name=op.f("uq_wiki_articles_page_id")),
    )
    op.create_table(
        "wiki_chunks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("article_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("section", sa.String(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
        sa.Column("content_hash", sa.String(), nullable=False),
        sa.Column("embedding", pgvector.sqlalchemy.VECTOR(), nullable=True),
        sa.Column("embedding_model", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["article_id"],
            ["wiki_articles.id"],
            name=op.f("fk_wiki_chunks_article_id_wiki_articles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wiki_chunks")),
        sa.UniqueConstraint(
            "article_id", "content_hash", name=op.f("uq_wiki_chunks_article_id_content_hash")
        ),
    )
    op.create_index(op.f("ix_wiki_chunks_article_id"), "wiki_chunks", ["article_id"], unique=False)

    wiki_match.create(op.get_bind(), checkfirst=True)
    op.add_column("titles", sa.Column("wiki_article_id", sa.Integer(), nullable=True))
    op.add_column("titles", sa.Column("wiki_match", wiki_match, nullable=True))
    op.create_index(op.f("ix_titles_wiki_article_id"), "titles", ["wiki_article_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_titles_wiki_article_id_wiki_articles"),
        "titles",
        "wiki_articles",
        ["wiki_article_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("fk_titles_wiki_article_id_wiki_articles"), "titles", type_="foreignkey"
    )
    op.drop_index(op.f("ix_titles_wiki_article_id"), table_name="titles")
    op.drop_column("titles", "wiki_match")
    op.drop_column("titles", "wiki_article_id")
    wiki_match.drop(op.get_bind(), checkfirst=True)

    op.drop_index(op.f("ix_wiki_chunks_article_id"), table_name="wiki_chunks")
    op.drop_table("wiki_chunks")
    op.drop_table("wiki_articles")
    op.execute("DROP EXTENSION IF EXISTS vector")
