"""Table models. One class per table; one typed attribute per column.

`Mapped[int]` is a NOT NULL column and `Mapped[int | None]` a nullable one, much like
`Int` and `Int?` in Swift. `source_id` is always the record's id in MCUAPI; `id` is ours.

There are no `relationship()` attributes yet: every join is an explicit query. Later
stages add relationships with `lazy="raise"` when queries need them.

The last two classes (`WikiArticle`, `WikiChunk`) hold Wikipedia text for the agent's plot
search. They are filled by `mcu-guide wiki`, not by the MCUAPI import.
"""

from datetime import date, datetime
from enum import StrEnum

from pgvector.sqlalchemy import Vector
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


class WikiMatch(StrEnum):
    """How a title was matched to its Wikipedia article (see `wiki/matching.py`)."""

    OVERRIDE = "override"  # our own choice, from backend/data/wikipedia_overrides.yaml
    WIKIDATA = "wikidata"  # found through the title's IMDb id
    SEARCH = "search"  # an unambiguous Wikipedia search result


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

    # Wikipedia, set by `mcu-guide wiki`. The MCUAPI import never writes these two columns,
    # so re-importing keeps the link. Seasons of one show may share one article.
    wiki_article_id: Mapped[int | None] = mapped_column(
        ForeignKey("wiki_articles.id", ondelete="SET NULL"), index=True
    )
    wiki_match: Mapped[WikiMatch | None] = mapped_column(
        Enum(WikiMatch, name="wiki_match", values_callable=lambda kinds: [k.value for k in kinds])
    )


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


class WikiArticle(Base):
    """One English Wikipedia article, as fetched by the last `mcu-guide wiki` run.

    Titles point here (`Title.wiki_article_id`). Deleting a title never deletes its article,
    because another season may still use it; the next wiki run removes articles that no
    title points to.
    """

    __tablename__ = "wiki_articles"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Wikipedia's own page id. It stays the same when an article is renamed.
    page_id: Mapped[int] = mapped_column(unique=True)
    title: Mapped[str]  # for example "Iron Man (2008 film)"
    url: Mapped[str]
    # The exact article version the text came from. Revision ids are already above 1.3
    # billion, close to a plain integer's limit of 2.1 billion, hence BigInteger.
    revision_id: Mapped[int] = mapped_column(BigInteger)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # A small copy of the article's lead image on Wikimedia's image server, usually the
    # poster. The Movies & shows page uses it for a title that has no MCUAPI cover.
    lead_image_url: Mapped[str | None]


class WikiChunk(Base):
    """A piece of an article's story text, small enough to embed and to show the agent.

    A row lives as long as its text: re-running the wiki step keeps rows whose
    `content_hash` is unchanged, with their id and embedding. Changed text becomes a new
    row without an embedding.
    """

    __tablename__ = "wiki_chunks"
    __table_args__ = (UniqueConstraint("article_id", "content_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("wiki_articles.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]  # order within the article, from 0
    section: Mapped[str]  # "Introduction", "Plot", "Premise", "Synopsis" or "Episodes"
    text: Mapped[str]
    # SHA-256 of exactly the text that was (or will be) embedded; see `wiki/chunks.py`.
    content_hash: Mapped[str]
    # pgvector column without a fixed size, so another embedding model with a different
    # vector length needs no migration. The cost: a similarity search must only compare
    # rows with the same `embedding_model`.
    embedding: Mapped[list[float] | None] = mapped_column(Vector())
    embedding_model: Mapped[str | None]
