"""Queries about where a character, or an actor's characters, appear."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from mcu_guide.db.models import Appearance, Character, CharacterActor, Person, Title
from mcu_guide.services.summaries import ActorSummary, CharacterSummary, TitleSummary


@dataclass(frozen=True)
class TitleAppearance:
    title: TitleSummary
    role_type: str | None  # "main", "supporting", "cameo", or unknown


@dataclass(frozen=True)
class CharacterAppearances:
    character: CharacterSummary
    titles: list[TitleAppearance]  # by release date (undated last), then season


@dataclass(frozen=True)
class ActorAppearances:
    actor: ActorSummary
    characters: list[CharacterAppearances]  # by character name, then continuity


def character_appearances(session: Session, character_id: int) -> CharacterAppearances:
    character = session.get_one(Character, character_id)
    rows = session.execute(
        select(Title, Appearance.role_type)
        .join(Appearance, Appearance.title_id == Title.id)
        .where(Appearance.character_id == character_id)
        .order_by(Title.release_date.nulls_last(), Title.season, Title.id)
    )
    return CharacterAppearances(
        character=CharacterSummary.from_row(character),
        titles=[TitleAppearance(TitleSummary.from_row(row.Title), row.role_type) for row in rows],
    )


def actor_appearances(session: Session, person_id: int) -> ActorAppearances:
    """Every character the actor played, each with all of its titles.

    For a recast character that means titles the actor may not be in: MCUAPI doesn't say
    which of the actors played the role in which title. The character's `recast` flag
    says when that is the case.
    """
    person = session.get_one(Person, person_id)
    character_ids = session.scalars(
        select(Character.id)
        .join(CharacterActor, CharacterActor.character_id == Character.id)
        .where(CharacterActor.person_id == person_id)
        .order_by(Character.name, Character.continuity, Character.id)
    )
    return ActorAppearances(
        actor=ActorSummary.from_row(person),
        characters=[character_appearances(session, character_id) for character_id in character_ids],
    )
