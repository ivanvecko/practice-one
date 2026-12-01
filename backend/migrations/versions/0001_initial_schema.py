"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-12-01 11:56:34.496022

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "people",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_people")),
        sa.UniqueConstraint("source_id", name=op.f("uq_people_source_id")),
    )
    op.create_index(op.f("ix_people_name"), "people", ["name"], unique=False)
    op.create_table(
        "titles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Enum("movie", "show", name="title_kind"), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("last_aired_date", sa.Date(), nullable=True),
        sa.Column("season", sa.Integer(), nullable=True),
        sa.Column("number_episodes", sa.Integer(), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("box_office_usd", sa.BigInteger(), nullable=True),
        sa.Column("phase", sa.Integer(), nullable=True),
        sa.Column("saga", sa.String(), nullable=True),
        sa.Column("continuity", sa.String(), nullable=False),
        sa.Column("is_mcu", sa.Boolean(), nullable=False),
        sa.Column("multiverse_designation", sa.String(), nullable=True),
        sa.Column("studio", sa.String(), nullable=True),
        sa.Column("directed_by", sa.String(), nullable=True),
        sa.Column("overview", sa.String(), nullable=True),
        sa.Column("cover_url", sa.String(), nullable=True),
        sa.Column("trailer_url", sa.String(), nullable=True),
        sa.Column("imdb_id", sa.String(), nullable=True),
        sa.Column("chronology", sa.Integer(), nullable=True),
        sa.Column("timeline_order", sa.Integer(), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_titles")),
        sa.UniqueConstraint("kind", "source_id", name=op.f("uq_titles_kind_source_id")),
    )
    op.create_index(op.f("ix_titles_release_date"), "titles", ["release_date"], unique=False)
    op.create_table(
        "characters",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("alias", sa.String(), nullable=True),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("image_url", sa.String(), nullable=True),
        sa.Column("continuity", sa.String(), nullable=False),
        sa.Column("is_mcu", sa.Boolean(), nullable=False),
        sa.Column("multiverse_designation", sa.String(), nullable=True),
        sa.Column("variant_of_id", sa.Integer(), nullable=True),
        sa.Column("first_appearance_title_id", sa.Integer(), nullable=True),
        sa.Column("played_by_raw", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["first_appearance_title_id"],
            ["titles.id"],
            name=op.f("fk_characters_first_appearance_title_id_titles"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["variant_of_id"],
            ["characters.id"],
            name=op.f("fk_characters_variant_of_id_characters"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_characters")),
        sa.UniqueConstraint("source_id", name=op.f("uq_characters_source_id")),
    )
    op.create_table(
        "post_credit_scenes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("title_id", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(), nullable=False),
        sa.Column("is_stinger", sa.Boolean(), nullable=False),
        sa.Column("teases_title_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["teases_title_id"],
            ["titles.id"],
            name=op.f("fk_post_credit_scenes_teases_title_id_titles"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["title_id"],
            ["titles.id"],
            name=op.f("fk_post_credit_scenes_title_id_titles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_post_credit_scenes")),
        sa.UniqueConstraint("source_id", name=op.f("uq_post_credit_scenes_source_id")),
    )
    op.create_table(
        "timeline_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("continuity", sa.String(), nullable=False),
        sa.Column("multiverse_designation", sa.String(), nullable=True),
        sa.Column("title_id", sa.Integer(), nullable=False),
        sa.Column("chronology_order", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["title_id"],
            ["titles.id"],
            name=op.f("fk_timeline_entries_title_id_titles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_timeline_entries")),
    )
    op.create_index(
        op.f("ix_timeline_entries_continuity_chronology_order"),
        "timeline_entries",
        ["continuity", "chronology_order"],
        unique=False,
    )
    op.create_table(
        "appearances",
        sa.Column("character_id", sa.Integer(), nullable=False),
        sa.Column("title_id", sa.Integer(), nullable=False),
        sa.Column("role_type", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_appearances_character_id_characters"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["title_id"],
            ["titles.id"],
            name=op.f("fk_appearances_title_id_titles"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("character_id", "title_id", name=op.f("pk_appearances")),
    )
    op.create_index(op.f("ix_appearances_title_id"), "appearances", ["title_id"], unique=False)
    op.create_table(
        "character_actors",
        sa.Column("character_id", sa.Integer(), nullable=False),
        sa.Column("person_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["character_id"],
            ["characters.id"],
            name=op.f("fk_character_actors_character_id_characters"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["person_id"],
            ["people.id"],
            name=op.f("fk_character_actors_person_id_people"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("character_id", "person_id", name=op.f("pk_character_actors")),
    )
    op.create_index(
        op.f("ix_character_actors_person_id"), "character_actors", ["person_id"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_character_actors_person_id"), table_name="character_actors")
    op.drop_table("character_actors")
    op.drop_index(op.f("ix_appearances_title_id"), table_name="appearances")
    op.drop_table("appearances")
    op.drop_index(
        op.f("ix_timeline_entries_continuity_chronology_order"), table_name="timeline_entries"
    )
    op.drop_table("timeline_entries")
    op.drop_table("post_credit_scenes")
    op.drop_table("characters")
    op.drop_index(op.f("ix_titles_release_date"), table_name="titles")
    op.drop_table("titles")
    op.drop_index(op.f("ix_people_name"), table_name="people")
    op.drop_table("people")
    # drop_table leaves the enum type behind; remove it too.
    sa.Enum(name="title_kind").drop(op.get_bind())
