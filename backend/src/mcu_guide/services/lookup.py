"""Finding titles, characters and actors by name.

- `search_names` is typo-tolerant. It uses Postgres trigram similarity (pg_trgm, migration
  0003), which compares texts by their runs of three letters.
- An actor named in `played_by` without a `people` record is found through the characters
  they played, both by `search_names` and by `resolve_character_or_actor`.
- `resolve_title` and `resolve_character_or_actor` turn what the agent passes to a tool
  (a ref, or an exact name) into exactly one record. They never guess: an ambiguous name
  raises `QueryError` with the candidates, so the agent can pick one and call again.
"""

import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import (
    ColumnElement,
    Float,
    SQLColumnExpression,
    and_,
    case,
    func,
    or_,
    select,
    type_coerce,
)
from sqlalchemy.orm import Session

from mcu_guide.db.models import Character, Person, Title, TitleKind
from mcu_guide.importer.records import split_played_by
from mcu_guide.services.refs import ActorRef, CharacterRef, TitleRef, format_ref, parse_ref
from mcu_guide.services.summaries import ActorSummary, CharacterSummary, Summary, TitleSummary

SEARCH_LIMIT = 10
# Below this, a match is more likely noise than a typo. Checked on the real data:
# 'robert downey' scores 0.30 against "Rob Delaney", 'scarlet johanson' 0.71 against
# "Scarlett Johansson".
MIN_SCORE = 0.4
# How many closest matches a "not found" message lists. An ambiguous exact name lists
# every match instead: there are only a few (a show's seasons, or one name in several
# continuities), and the right one may be the last.
CANDIDATE_LIMIT = 5

# The end of a label as the tools print it, such as " (1998 movie, Old Falcon Trilogy)".
# The model often copies a whole label back into a tool call.
_LABEL_END = re.compile(r"\s*\((?:\d{4}|undated) (?:movie|show), [^()]+\)$")
# A season in a name, as labels write it: "Quiet Town season 2".
_SEASON = re.compile(r"^(.+?)\s+season\s+(\d+)$", re.IGNORECASE)


class QueryError(Exception):
    """A query couldn't be answered as asked: an unknown or ambiguous name, or a title
    outside a list. The message says why and what to do, for a person or the agent."""


class EntityType(StrEnum):
    TITLE = "title"
    CHARACTER = "character"
    ACTOR = "actor"


@dataclass(frozen=True)
class NameMatch:
    item: Summary
    score: float  # the better of similarity and word similarity, from MIN_SCORE to 1.0
    similarity: float  # whole-text similarity, to rank "Iron Man" before "Iron Man 2"


def search_names(
    session: Session,
    query: str,
    types: Collection[EntityType] = tuple(EntityType),
    limit: int = SEARCH_LIMIT,
) -> list[NameMatch]:
    """Titles, characters (by name or alias) and actors whose name is like `query`.

    Best first. Equal scores go by whole-text similarity, then MCU first, then label.
    """
    matches: list[NameMatch] = []
    if EntityType.TITLE in types:
        matches += _search_titles(session, query)
    if EntityType.CHARACTER in types:
        matches += _search_characters(session, query)
    if EntityType.ACTOR in types:
        matches += _search_people(session, query)
        matches += _search_unlisted_actors(session, query)
    matches.sort(key=lambda m: (-m.score, -m.similarity, not _is_mcu(m.item), m.item.label))
    return matches[:limit]


def resolve_title(session: Session, text: str) -> TitleSummary:
    """The one title that `text` names: a title ref, or a title's exact name (any case).

    The name may also be written the way the tools' labels write it: with a season
    ("Quiet Town season 2"), or as a whole label ("Copper Falcon (1998 movie, Old Falcon
    Trilogy)"), which then also tells two same-named titles apart.

    Raises QueryError for a missing record, a ref of another kind, or a name that fits
    several titles or none.
    """
    ref = parse_ref(text)
    if ref is not None:
        if not isinstance(ref, TitleRef):
            raise QueryError(f"'{format_ref(ref)}' is not a title ref.")
        title = session.scalar(
            select(Title).where(Title.kind == ref.kind, Title.source_id == ref.source_id)
        )
        if title is None:
            raise QueryError(f"Nothing has the ref '{format_ref(ref)}'.")
        return TitleSummary.from_row(title)

    text = text.strip()
    without_label_end = _LABEL_END.sub("", text)
    name, season = without_label_end, None
    if found := _SEASON.match(without_label_end):
        name, season = found[1], int(found[2])

    statement = select(Title).where(func.lower(Title.title) == name.lower())
    if season is not None:
        statement = statement.where(Title.season == season)
    # MCU titles first, like characters below: when the agent has to pick one, the first
    # candidate is the one the prompt tells it to prefer.
    exact = [
        TitleSummary.from_row(title)
        for title in session.scalars(
            statement.order_by(
                Title.is_mcu.desc(), Title.release_date.nulls_last(), Title.season, Title.id
            )
        )
    ]
    # A whole label also gives the year and continuity: keep the title it describes.
    same_label = [title for title in exact if title.label.casefold() == text.casefold()]
    return _exactly_one(
        text,
        "titles",
        same_label or exact,
        lambda: search_names(session, without_label_end, [EntityType.TITLE]),
    )


def resolve_character_or_actor(session: Session, text: str) -> CharacterSummary | ActorSummary:
    """The one character or actor that `text` names: a character or actor ref, or an exact
    character name, alias or actor name (any case). Raises QueryError like `resolve_title`.
    """
    ref = parse_ref(text)
    if ref is not None:
        match ref:
            case CharacterRef(source_id):
                character = session.scalar(
                    select(Character).where(Character.source_id == source_id)
                )
                if character is not None:
                    return CharacterSummary.from_row(character)
            case ActorRef(source_id):
                person = session.scalar(select(Person).where(Person.source_id == source_id))
                if person is not None:
                    return ActorSummary.from_row(person)
            case _:
                raise QueryError(f"'{format_ref(ref)}' is not a character or actor ref.")
        raise QueryError(f"Nothing has the ref '{format_ref(ref)}'.")

    name = text.strip()
    lowered = name.lower()
    characters = session.scalars(
        select(Character)
        .where(or_(func.lower(Character.name) == lowered, func.lower(Character.alias) == lowered))
        .order_by(Character.is_mcu.desc(), Character.id)
    )
    people = session.scalars(select(Person).where(func.lower(Person.name) == lowered))
    exact: list[CharacterSummary | ActorSummary] = [
        *(CharacterSummary.from_row(character) for character in characters),
        *(ActorSummary.from_row(person) for person in people),
    ]
    if not exact and (played := _characters_played_by(session, name)):
        # An actor without a record of their own: their characters are the way in.
        raise QueryError(
            f"'{name}' has no actor record, but is named as an actor of: "
            f"{_candidates(played)}. Call again with one of these character refs."
        )
    return _exactly_one(
        name,
        "characters or actors",
        exact,
        lambda: search_names(session, name, [EntityType.CHARACTER, EntityType.ACTOR]),
    )


def _exactly_one[T: (TitleSummary, CharacterSummary | ActorSummary)](
    name: str, what: str, exact: Sequence[T], closest: Callable[[], list[NameMatch]]
) -> T:
    """The single exact match, or a QueryError that lists candidates to choose from."""
    if len(exact) == 1:
        return exact[0]
    if exact:
        raise QueryError(
            f"'{name}' matches several {what}. Call again with one of these refs: "
            f"{_candidates(exact)}"
        )
    matches = closest()
    if not matches:
        raise QueryError(f"Nothing matches '{name}'. Try the search tool with another spelling.")
    closest_items = [match.item for match in matches[:CANDIDATE_LIMIT]]
    raise QueryError(
        f"Nothing is named exactly '{name}'. Closest matches: "
        f"{_candidates(closest_items)}. Call again with one of these refs."
    )


def _candidates(items: Sequence[Summary]) -> str:
    """'title:show:1 Quiet Town season 1 (2021 show, MCU); title:show:2 ...'"""
    return "; ".join(f"{format_ref(item.ref)} {item.label}" for item in items)


def _score(column: SQLColumnExpression[str | None], query: str) -> ColumnElement[float]:
    """The better of whole-text similarity and word similarity (how well `query` matches
    some part of the text, so "Endgame" finds "Avengers: Endgame")."""
    return type_coerce(
        func.greatest(func.similarity(column, query), func.word_similarity(query, column)), Float
    )


def _similarity(column: SQLColumnExpression[str | None], query: str) -> ColumnElement[float]:
    return type_coerce(func.similarity(column, query), Float)


def _search_titles(session: Session, query: str) -> list[NameMatch]:
    # A show's season is also scored by its full name, as labels write it, so a query
    # such as "Quiet Town season 2" finds that season first.
    full_name = case(
        (
            and_(Title.kind == TitleKind.SHOW, Title.season.is_not(None)),
            func.concat(Title.title, " season ", Title.season),
        ),
        else_=Title.title,
    )
    score = type_coerce(func.greatest(_score(Title.title, query), _score(full_name, query)), Float)
    similarity = type_coerce(
        func.greatest(_similarity(Title.title, query), _similarity(full_name, query)), Float
    )
    rows = session.execute(
        select(Title, score.label("score"), similarity.label("similarity")).where(
            score >= MIN_SCORE
        )
    )
    return [NameMatch(TitleSummary.from_row(row.Title), row.score, row.similarity) for row in rows]


def _search_characters(session: Session, query: str) -> list[NameMatch]:
    # A NULL alias scores NULL, and Postgres's greatest() ignores NULLs.
    score = type_coerce(
        func.greatest(_score(Character.name, query), _score(Character.alias, query)), Float
    )
    similarity = type_coerce(
        func.greatest(_similarity(Character.name, query), _similarity(Character.alias, query)),
        Float,
    )
    rows = session.execute(
        select(Character, score.label("score"), similarity.label("similarity")).where(
            score >= MIN_SCORE
        )
    )
    return [
        NameMatch(CharacterSummary.from_row(row.Character), row.score, row.similarity)
        for row in rows
    ]


def _search_people(session: Session, query: str) -> list[NameMatch]:
    score = _score(Person.name, query)
    rows = session.execute(
        select(
            Person, score.label("score"), _similarity(Person.name, query).label("similarity")
        ).where(score >= MIN_SCORE)
    )
    return [NameMatch(ActorSummary.from_row(row.Person), row.score, row.similarity) for row in rows]


# Some actors named in a character's `played_by` have no `people` record (58 on the real
# data, Idris Elba and Michael Rooker among them). The characters they played are the
# only records that know them, so those characters stand in for them.


def _search_unlisted_actors(session: Session, query: str) -> list[NameMatch]:
    """Characters whose `played_by` names an actor like `query` who has no `people`
    record. One match per character, scored by its best-matching actor."""
    # One row per character and actor name, as `split_played_by` splits them.
    actor_name = func.trim(func.string_to_table(Character.played_by_raw, ","))
    named = select(Character.id.label("character_id"), actor_name.label("actor")).subquery()
    has_record = select(Person.id).where(func.lower(Person.name) == func.lower(named.c.actor))
    unlisted = select(named).where(named.c.actor != "", ~has_record.exists()).subquery()

    score = _score(unlisted.c.actor, query)
    rows = session.execute(
        select(
            Character,
            score.label("score"),
            _similarity(unlisted.c.actor, query).label("similarity"),
        )
        .join(unlisted, unlisted.c.character_id == Character.id)
        .where(score >= MIN_SCORE)
    )
    best: dict[int, NameMatch] = {}
    for row in rows:
        match = NameMatch(CharacterSummary.from_row(row.Character), row.score, row.similarity)
        kept = best.get(row.Character.id)
        if kept is None or (match.score, match.similarity) > (kept.score, kept.similarity):
            best[row.Character.id] = match
    return list(best.values())


def _characters_played_by(session: Session, name: str) -> list[CharacterSummary]:
    """The characters whose `played_by` names exactly `name` (any case), MCU first."""
    characters = session.scalars(
        select(Character)
        .where(Character.played_by_raw.icontains(name, autoescape=True))
        .order_by(Character.is_mcu.desc(), Character.name, Character.id)
    )
    wanted = name.casefold()
    return [
        CharacterSummary.from_row(character)
        for character in characters
        if any(actor.casefold() == wanted for actor in split_played_by(character.played_by_raw))
    ]


def _is_mcu(item: Summary) -> bool:
    """Actors belong to no continuity, so they count as MCU here (no penalty)."""
    return item.is_mcu if not isinstance(item, ActorSummary) else True
