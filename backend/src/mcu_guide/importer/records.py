"""Turns MCUAPI's JSON into typed, read-only records.

These are pure functions: no network and no database, so they are easy to test. A record
is a frozen dataclass, which works like a Swift struct with only `let` properties.

Required fields are read with `raw["key"]` and raise `KeyError` if missing. Optional
fields use `raw.get("key")`, which returns None both for null and for a missing key
(movies have no `season`; shows have no `box_office`).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, NamedTuple

from mcu_guide.db.models import TitleKind

Raw = Mapping[str, Any]


class TitleKey(NamedTuple):
    """How MCUAPI identifies a title. Movie and show ids overlap, so the kind is needed."""

    kind: TitleKind
    source_id: int


@dataclass(frozen=True)
class TitleRecord:
    kind: TitleKind
    source_id: int
    title: str
    release_date: date | None
    last_aired_date: date | None
    season: int | None
    number_episodes: int | None
    duration_minutes: int | None
    box_office_usd: int | None
    phase: int | None
    saga: str | None
    continuity: str
    is_mcu: bool
    multiverse_designation: str | None
    studio: str | None
    directed_by: str | None
    overview: str | None
    cover_url: str | None
    trailer_url: str | None
    imdb_id: str | None
    chronology: int | None
    timeline_order: int | None
    source_updated_at: datetime | None

    @property
    def key(self) -> TitleKey:
        return TitleKey(self.kind, self.source_id)


@dataclass(frozen=True)
class CharacterRecord:
    source_id: int
    name: str
    alias: str | None
    description: str | None
    image_url: str | None
    continuity: str
    is_mcu: bool
    multiverse_designation: str | None
    variant_of_source_id: int | None
    first_appearance: TitleKey | None
    actor_names: tuple[str, ...]
    played_by_raw: str | None


@dataclass(frozen=True)
class PersonRecord:
    source_id: int
    name: str


@dataclass(frozen=True)
class AppearanceRecord:
    character_source_id: int
    title: TitleKey
    role_type: str | None


@dataclass(frozen=True)
class PostCreditSceneRecord:
    source_id: int
    title: TitleKey
    description: str
    is_stinger: bool
    teases: TitleKey | None


@dataclass(frozen=True)
class TimelineEntryRecord:
    continuity: str
    multiverse_designation: str | None
    title: TitleKey
    chronology_order: int


def kind_from_api_type(value: str) -> TitleKind:
    """MCUAPI says "tvshow" where we say "show"."""
    match value:
        case "movie":
            return TitleKind.MOVIE
        case "tvshow":
            return TitleKind.SHOW
        case _:
            raise ValueError(f"Unknown MCUAPI title type: {value!r}")


def split_played_by(value: str | None) -> tuple[str, ...]:
    """Splits a comma-separated actor list and drops empty parts.

    "Edward Norton, Mark Ruffalo" -> ("Edward Norton", "Mark Ruffalo")
    """
    if not value:
        return ()
    return tuple(name.strip() for name in value.split(",") if name.strip())


def parse_box_office(value: str | int | None) -> int | None:
    """MCUAPI sends box office in US dollars as a string of digits, for example "585171547".

    Anything that isn't a whole number (after removing "$" and ",") becomes None, so one
    odd value can't stop the whole import.
    """
    if value is None:
        return None
    if isinstance(value, int):
        return value
    digits = value.replace("$", "").replace(",", "").strip()
    return int(digits) if digits.isdigit() else None


def parse_title(raw: Raw, kind: TitleKind) -> TitleRecord:
    return TitleRecord(
        kind=kind,
        source_id=raw["id"],
        title=raw["title"],
        release_date=_optional_date(raw.get("release_date")),
        last_aired_date=_optional_date(raw.get("last_aired_date")),
        season=raw.get("season"),
        number_episodes=raw.get("number_episodes"),
        duration_minutes=raw.get("duration"),
        box_office_usd=parse_box_office(raw.get("box_office")),
        phase=raw.get("phase"),
        saga=raw.get("saga"),
        continuity=raw["continuity"],
        is_mcu=raw["is_mcu"],
        multiverse_designation=raw.get("multiverse_designation"),
        studio=raw.get("studio"),
        directed_by=raw.get("directed_by"),
        overview=raw.get("overview"),
        cover_url=raw.get("cover_url"),
        trailer_url=raw.get("trailer_url"),
        imdb_id=raw.get("imdb_id"),
        chronology=raw.get("chronology"),
        timeline_order=raw.get("timeline_chronology_order"),
        source_updated_at=_optional_datetime(raw.get("updated_at")),
    )


def parse_character(raw: Raw) -> CharacterRecord:
    # MCUAPI has separate fields for a first appearance in a movie or in a show. One
    # character has both; we keep the movie.
    first_appearance = _optional_title_key(
        TitleKind.MOVIE, raw.get("first_appearance_movie_id")
    ) or _optional_title_key(TitleKind.SHOW, raw.get("first_appearance_tvshow_id"))
    return CharacterRecord(
        source_id=raw["id"],
        name=raw["name"],
        alias=raw.get("alias"),
        description=raw.get("description"),
        image_url=raw.get("image_url"),
        continuity=raw["continuity"],
        # Characters have no is_mcu field in MCUAPI, so we derive it from the continuity.
        is_mcu=raw["continuity"] == "MCU",
        multiverse_designation=raw.get("multiverse_designation"),
        variant_of_source_id=raw.get("variant_of"),
        first_appearance=first_appearance,
        actor_names=split_played_by(raw.get("played_by")),
        played_by_raw=raw.get("played_by"),
    )


def parse_person(raw: Raw) -> PersonRecord:
    return PersonRecord(source_id=raw["id"], name=raw["name"])


def parse_appearance(raw: Raw, title: TitleKey) -> AppearanceRecord:
    """`raw` is one item from /characters/movie/{id} or /characters/tvshow/{id}: a full
    character plus `role_type`. The title comes from the URL we asked, not the item."""
    return AppearanceRecord(
        character_source_id=raw["id"],
        title=title,
        role_type=raw.get("role_type"),
    )


def parse_post_credit_scene(raw: Raw) -> PostCreditSceneRecord:
    title = _optional_title_key(TitleKind.MOVIE, raw.get("movie_id")) or _optional_title_key(
        TitleKind.SHOW, raw.get("tvshow_id")
    )
    if title is None:
        raise ValueError(f"Post-credit scene {raw['id']} has neither movie_id nor tvshow_id")
    teases = _optional_title_key(TitleKind.MOVIE, raw.get("teases_movie_id")) or (
        _optional_title_key(TitleKind.SHOW, raw.get("teases_tvshow_id"))
    )
    return PostCreditSceneRecord(
        source_id=raw["id"],
        title=title,
        description=raw["description"],
        is_stinger=raw["is_stinger"],
        teases=teases,
    )


def parse_timeline(raw: Sequence[Raw]) -> list[TimelineEntryRecord]:
    """/timeline returns branches (one per continuity and universe), each with entries.
    We flatten them into one list, keeping each entry's branch."""
    return [
        TimelineEntryRecord(
            continuity=branch["continuity"],
            multiverse_designation=branch.get("multiverse_designation"),
            title=TitleKey(kind_from_api_type(entry["type"]), entry["id"]),
            chronology_order=entry["chronology_order"],
        )
        for branch in raw
        for entry in branch["entries"]
    ]


def _optional_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _optional_datetime(value: str | None) -> datetime | None:
    # Handles MCUAPI's "2022-06-19T11:11:00.000Z" (the "Z" means UTC).
    return datetime.fromisoformat(value) if value else None


def _optional_title_key(kind: TitleKind, source_id: int | None) -> TitleKey | None:
    return TitleKey(kind, source_id) if source_id is not None else None
