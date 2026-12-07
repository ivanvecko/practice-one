"""Queries for the list pages: one page of titles, characters or actors, and the total.

The endpoints behind the Movies & shows, Characters and Actors pages call these. They
return the same summaries the agent's tools get (`TitleSummary`, `CharacterSummary`), plus
the few fields only a page shows, such as a poster.

- **Titles** don't come from `titles.watch_order`. That serves one continuity and pages by
  "after this title"; a list page needs every continuity or only the MCU, a kind filter,
  and numbered pages with a total. The order is `watch_order`'s release order, and a test
  checks that the two agree.
- **Actors** are the names in the characters' `played_by`, not the rows of the `people`
  table. On the real data 77 `people` rows have no role at all (they are directors), and
  58 actors named in `played_by` have no `people` row. The names in `played_by` are
  exactly the people who played someone.
- **Variants.** MCUAPI keeps a character's variants from other universes as characters of
  their own, with the same name (two Yelena Belovas, four Stephen Stranges). A row says
  which universe a variant comes from, so the two don't look like one listed twice.
- **Covers.** MCUAPI has no cover for some titles (on the real data 36, among them every
  Netflix show). A row also has the lead image of the title's Wikipedia article, usually
  the same poster: the page shows it when there's no cover, or the cover doesn't load.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, Subquery, func, or_, select
from sqlalchemy.orm import Session

from mcu_guide.db.models import Appearance, Character, Title, TitleKind, WikiArticle
from mcu_guide.services.summaries import CharacterSummary, TitleSummary


@dataclass(frozen=True)
class ListPage[T]:
    """One page of a list. Generic over its item type, like a Swift `struct Page<Item>`."""

    items: list[T]
    total: int  # how many match the filters, over all pages


@dataclass(frozen=True)
class TitleRow:
    summary: TitleSummary
    phase: int | None
    cover_url: str | None  # a poster on MCUAPI's image hosts
    # The lead image of the title's Wikipedia article (usually its poster) on Wikimedia's
    # image server: the page's second choice, when there's no cover or it doesn't load.
    lead_image_url: str | None


@dataclass(frozen=True)
class CharacterRow:
    summary: CharacterSummary
    image_url: str | None
    # For a variant of another character, the universe it comes from ("Earth-838"), or
    # "Unknown" when MCUAPI doesn't say; None for a character that isn't a variant.
    variant: str | None

    @classmethod
    def from_row(cls, character: Character) -> CharacterRow:
        variant = None
        if character.variant_of_id is not None:
            variant = character.multiverse_designation or "Unknown"
        return cls(CharacterSummary.from_row(character), character.image_url, variant)


@dataclass(frozen=True)
class ActorRow:
    name: str  # as `played_by` writes it
    characters: list[CharacterRow]  # MCU first, then by name
    # How many different titles any of these characters appear in. For a recast character
    # that is every title of the role: MCUAPI doesn't say which actor played it where.
    title_count: int


def list_titles(
    session: Session, *, mcu_only: bool, kind: TitleKind | None, offset: int, limit: int
) -> ListPage[TitleRow]:
    """Titles by release date, undated last, then kind and season, as `watch_order`'s
    release order has them."""
    # LEFT OUTER JOIN: a title without an article is still listed, with no lead image.
    statement = select(Title, WikiArticle.lead_image_url).outerjoin(
        WikiArticle, Title.wiki_article_id == WikiArticle.id
    )
    if mcu_only:
        statement = statement.where(Title.is_mcu.is_(True))
    if kind is not None:
        statement = statement.where(Title.kind == kind)
    rows = session.execute(
        statement.order_by(Title.release_date.nulls_last(), Title.kind, Title.season, Title.id)
        .offset(offset)
        .limit(limit)
    )
    return ListPage(
        items=[
            TitleRow(TitleSummary.from_row(title), title.phase, title.cover_url, lead_image_url)
            for title, lead_image_url in rows
        ],
        total=_count(session, statement),
    )


def list_characters(
    session: Session, *, search: str, mcu_only: bool, offset: int, limit: int
) -> ListPage[CharacterRow]:
    """Characters by name, ignoring case; the MCU's first when two share a name.

    `search` keeps the characters whose name or alias contains it, in any case. `%` and `_`
    are plain characters here (`autoescape`), and spaces around the text don't count.
    """
    statement = select(Character)
    if mcu_only:
        statement = statement.where(Character.is_mcu.is_(True))
    if text := search.strip():
        statement = statement.where(
            or_(
                Character.name.icontains(text, autoescape=True),
                Character.alias.icontains(text, autoescape=True),
            )
        )
    characters = session.scalars(
        statement.order_by(
            func.lower(Character.name),
            Character.is_mcu.desc(),
            Character.continuity,
            Character.id,
        )
        .offset(offset)
        .limit(limit)
    )
    return ListPage(
        items=[CharacterRow.from_row(character) for character in characters],
        total=_count(session, statement),
    )


def list_actors(session: Session, *, search: str, offset: int, limit: int) -> ListPage[ActorRow]:
    """Everyone named in a character's `played_by`, by name, ignoring case. `search` works
    as in `list_characters`.

    Four queries, whatever the page size: the page of names, the total, the names'
    characters, and their title counts.
    """
    played = _played_by()
    names = select(played.c.actor).group_by(played.c.actor)
    if text := search.strip():
        names = names.where(played.c.actor.icontains(text, autoescape=True))
    page_names = list(
        session.scalars(
            names.order_by(func.lower(played.c.actor), played.c.actor).offset(offset).limit(limit)
        )
    )
    characters = _characters_of(session, played, page_names)
    title_counts = _title_counts(session, played, page_names)
    return ListPage(
        items=[
            ActorRow(name, characters.get(name, []), title_counts.get(name, 0))
            for name in page_names
        ],
        total=_count(session, names),
    )


def _played_by() -> Subquery:
    """One row per character and actor name in its `played_by` (`character_id`, `actor`),
    split the way `split_played_by` splits it: at commas, trimmed, empty parts dropped."""
    actor = func.trim(func.string_to_table(Character.played_by_raw, ","))
    split = select(Character.id.label("character_id"), actor.label("actor")).subquery()
    return select(split).where(split.c.actor != "").distinct().subquery("played")


def _characters_of(
    session: Session, played: Subquery, names: Sequence[str]
) -> dict[str, list[CharacterRow]]:
    rows = session.execute(
        select(played.c.actor, Character)
        .join(Character, Character.id == played.c.character_id)
        .where(played.c.actor.in_(names))
        .order_by(Character.is_mcu.desc(), func.lower(Character.name), Character.id)
    )
    by_actor: defaultdict[str, list[CharacterRow]] = defaultdict(list)
    for row in rows:
        by_actor[row.actor].append(CharacterRow.from_row(row.Character))
    return by_actor


def _title_counts(session: Session, played: Subquery, names: Sequence[str]) -> dict[str, int]:
    rows = session.execute(
        select(played.c.actor, func.count(Appearance.title_id.distinct()).label("titles"))
        .join(Appearance, Appearance.character_id == played.c.character_id)
        .where(played.c.actor.in_(names))
        .group_by(played.c.actor)
    )
    return {row.actor: row.titles for row in rows}


def _count(session: Session, statement: Select[*tuple[Any, ...]]) -> int:
    """How many rows `statement` gives, before paging."""
    return session.scalar(select(func.count()).select_from(statement.subquery())) or 0
