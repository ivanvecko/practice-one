"""Table models. One class per table; one typed attribute per column.

`Mapped[int]` is a NOT NULL column and `Mapped[int | None]` a nullable one, much like
`Int` and `Int?` in Swift. `source_id` is always the record's id in MCUAPI; `id` is ours.

There are no `relationship()` attributes yet: every join is an explicit query. Later
stages add relationships with `lazy="raise"` when queries need them.
"""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from mcu_guide.db.base import Base


class TitleKind(StrEnum):
    MOVIE = "movie"
    SHOW = "show"


class Title(Base):
    """A movie, or one season of a TV show. MCUAPI lists each season as its own show."""

    __tablename__ = "titles"
    # MCUAPI numbers movies and shows separately, so source_id 1 exists for both kinds.
    __table_args__ = (UniqueConstraint("kind", "source_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)

    # Identity
    kind: Mapped[TitleKind] = mapped_column(
        # A native Postgres enum that stores "movie"/"show" (the values, not the names).
        Enum(TitleKind, name="title_kind", values_callable=lambda kinds: [k.value for k in kinds])
    )
    source_id: Mapped[int]
    title: Mapped[str]

    # Dates and size
    release_date: Mapped[date | None] = mapped_column(index=True)
    last_aired_date: Mapped[date | None]
    season: Mapped[int | None]
    number_episodes: Mapped[int | None]
    duration_minutes: Mapped[int | None]
    box_office_usd: Mapped[int | None] = mapped_column(BigInteger)  # can exceed 2^31

    # Grouping
    phase: Mapped[int | None]
    saga: Mapped[str | None]
    continuity: Mapped[str]
    is_mcu: Mapped[bool]
    multiverse_designation: Mapped[str | None]

    # Details
    studio: Mapped[str | None]
    directed_by: Mapped[str | None]
    overview: Mapped[str | None]
    cover_url: Mapped[str | None]
    trailer_url: Mapped[str | None]
    imdb_id: Mapped[str | None]

    # Ordering
    chronology: Mapped[int | None]
    timeline_order: Mapped[int | None]

    # Bookkeeping: MCUAPI's own `updated_at` for the record.
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Character(Base):
    __tablename__ = "characters"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(unique=True)
    name: Mapped[str]
    alias: Mapped[str | None]
    description: Mapped[str | None]
    image_url: Mapped[str | None]
    continuity: Mapped[str]
    is_mcu: Mapped[bool]
    multiverse_designation: Mapped[str | None]
    # Another character this one is a variant of (for example a different universe's version).
    variant_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("characters.id", ondelete="SET NULL")
    )
    first_appearance_title_id: Mapped[int | None] = mapped_column(
        ForeignKey("titles.id", ondelete="SET NULL")
    )
    # MCUAPI's `played_by` exactly as received, for example "Edward Norton, Mark Ruffalo".
    played_by_raw: Mapped[str | None]


class Person(Base):
    __tablename__ = "people"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(unique=True)
    name: Mapped[str] = mapped_column(index=True)


class CharacterActor(Base):
    """Which people played a character. Several rows mean the role was recast; MCUAPI
    doesn't say which actor played it in which title."""

    __tablename__ = "character_actors"

    character_id: Mapped[int] = mapped_column(
        ForeignKey("characters.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[int] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Appearance(Base):
    """A character appearing in a title."""

    __tablename__ = "appearances"

    character_id: Mapped[int] = mapped_column(
        ForeignKey("characters.id", ondelete="CASCADE"), primary_key=True
    )
    title_id: Mapped[int] = mapped_column(
        ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role_type: Mapped[str | None]  # "main", "supporting" or "cameo"


class PostCreditScene(Base):
    __tablename__ = "post_credit_scenes"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(unique=True)
    title_id: Mapped[int] = mapped_column(ForeignKey("titles.id", ondelete="CASCADE"))
    description: Mapped[str]
    is_stinger: Mapped[bool]
    teases_title_id: Mapped[int | None] = mapped_column(
        ForeignKey("titles.id", ondelete="SET NULL")
    )


class TimelineEntry(Base):
    """A title's place in the in-story order of one continuity branch."""

    __tablename__ = "timeline_entries"
    __table_args__ = (Index(None, "continuity", "chronology_order"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    continuity: Mapped[str]
    multiverse_designation: Mapped[str | None]
    title_id: Mapped[int] = mapped_column(ForeignKey("titles.id", ondelete="CASCADE"))
    chronology_order: Mapped[int]
