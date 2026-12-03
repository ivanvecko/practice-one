"""Short descriptions of titles, characters and actors, shared by every service.

Each has a `label` that already says enough to tell look-alikes apart, for example
"Copper Falcon (2008 movie, MCU)" versus "Copper Falcon (1998 movie, Old Falcon Trilogy)".
The agent sees these labels, and the chat shows them as sources.
"""

from dataclasses import dataclass
from datetime import date
from typing import Self

from mcu_guide.db.models import Character, Person, Title, TitleKind
from mcu_guide.importer.records import split_played_by
from mcu_guide.services.refs import ActorRef, CharacterRef, TitleRef


@dataclass(frozen=True)
class TitleSummary:
    id: int  # our database id
    ref: TitleRef
    name: str
    season: int | None
    release_date: date | None
    continuity: str
    is_mcu: bool

    @classmethod
    def from_row(cls, title: Title) -> Self:
        return cls(
            id=title.id,
            ref=TitleRef(title.kind, title.source_id),
            name=title.title,
            season=title.season,
            release_date=title.release_date,
            continuity=title.continuity,
            is_mcu=title.is_mcu,
        )

    @property
    def label(self) -> str:
        """For example "Copper Falcon (2008 movie, MCU)" or
        "Quiet Town season 1 (2021 show, MCU)"."""
        name = self.name
        if self.ref.kind == TitleKind.SHOW and self.season is not None:
            name = f"{name} season {self.season}"
        when = str(self.release_date.year) if self.release_date is not None else "undated"
        return f"{name} ({when} {self.ref.kind.value}, {self.continuity})"


@dataclass(frozen=True)
class CharacterSummary:
    id: int
    ref: CharacterRef
    name: str
    alias: str | None
    continuity: str
    is_mcu: bool
    # Every actor MCUAPI names for the role, from `played_by`. Some of them have no
    # `people` record, so this list is more complete than the `character_actors` table.
    actors: tuple[str, ...]

    @classmethod
    def from_row(cls, character: Character) -> Self:
        return cls(
            id=character.id,
            ref=CharacterRef(character.source_id),
            name=character.name,
            alias=character.alias,
            continuity=character.continuity,
            is_mcu=character.is_mcu,
            actors=split_played_by(character.played_by_raw),
        )

    @property
    def label(self) -> str:
        """For example "Mira Vale, alias Copper Falcon (MCU character)"."""
        alias = f", alias {self.alias}" if self.alias else ""
        return f"{self.name}{alias} ({self.continuity} character)"

    @property
    def recast(self) -> bool:
        """Several actors played the role. MCUAPI doesn't say who played it where."""
        return len(self.actors) > 1


@dataclass(frozen=True)
class ActorSummary:
    id: int
    ref: ActorRef
    name: str

    @classmethod
    def from_row(cls, person: Person) -> Self:
        return cls(id=person.id, ref=ActorRef(person.source_id), name=person.name)

    @property
    def label(self) -> str:
        return f"{self.name} (actor)"


Summary = TitleSummary | CharacterSummary | ActorSummary
