"""Parsing MCUAPI JSON into records. The input dicts copy MCUAPI's field layout, but the
titles, names and text are invented."""

from datetime import UTC, date, datetime
from typing import Any

import pytest

from mcu_guide.db.models import TitleKind
from mcu_guide.importer.records import (
    TitleKey,
    kind_from_api_type,
    parse_appearance,
    parse_box_office,
    parse_character,
    parse_person,
    parse_post_credit_scene,
    parse_timeline,
    parse_title,
    split_played_by,
)

MOVIE_RAW: dict[str, Any] = {
    "id": 1,
    "title": "Copper Falcon",
    "release_date": "2008-05-02",
    "box_office": "585171547",
    "duration": 126,
    "overview": "An inventor builds a flying suit and learns to share the sky.",
    "cover_url": "https://images.test/copper-falcon.jpg",
    "trailer_url": "https://videos.test/copper-falcon",
    "directed_by": "Dana Example",
    "phase": 1,
    "saga": "Infinity Saga",
    "chronology": 3,
    "post_credit_scenes": 1,
    "imdb_id": "tt0000001",
    "studio": "Example Studios",
    "continuity": "MCU",
    "multiverse_designation": "Earth-616",
    "is_mcu": True,
    "type": "movie",
    "timeline_chronology_order": 6,
    "updated_at": "2022-06-19T11:11:00.000Z",
}

SHOW_RAW: dict[str, Any] = {
    "id": 1,
    "title": "Quiet Town",
    "release_date": "2021-01-15",
    "last_aired_date": "2021-03-05",
    "season": 2,
    "number_episodes": 6,
    "overview": "A small town where every episode is a different decade.",
    "cover_url": None,
    "trailer_url": None,
    "directed_by": None,
    "phase": 4,
    "saga": "Multiverse Saga",
    "chronology": None,
    "post_credit_scenes": 0,
    "imdb_id": None,
    "updated_at": "2026-04-10T20:56:23.769Z",
    "studio": "Example Studios",
    "continuity": "MCU",
    "multiverse_designation": "Earth-616",
    "is_mcu": True,
    "type": "tvshow",
    "timeline_chronology_order": 60,
}

CHARACTER_RAW: dict[str, Any] = {
    "id": 7,
    "name": "Mira Vale",
    "alias": "Copper Falcon",
    "description": "Inventor and pilot.",
    "image_url": "https://images.test/mira.jpg",
    "played_by": "Actor A, Actor B",
    "continuity": "MCU",
    "multiverse_designation": "Earth-616",
    "variant_of": 13,
    "first_appearance_movie_id": None,
    "first_appearance_tvshow_id": 4,
    "created_at": "2026-07-21T18:12:05.971Z",
    "updated_at": "2026-07-21T18:28:07.943Z",
}


def test_parse_title_maps_movie_fields() -> None:
    r = parse_title(MOVIE_RAW, TitleKind.MOVIE)
    assert r.kind is TitleKind.MOVIE
    assert r.source_id == 1
    assert r.title == "Copper Falcon"
    assert r.box_office_usd == 585171547
    assert r.duration_minutes == 126
    assert r.release_date == date(2008, 5, 2)
    assert r.timeline_order == 6
    assert r.chronology == 3
    assert r.is_mcu is True
    assert r.source_updated_at == datetime(2022, 6, 19, 11, 11, tzinfo=UTC)
    # Movies have no season fields.
    assert (r.season, r.number_episodes, r.last_aired_date) == (None, None, None)


def test_parse_title_maps_show_fields() -> None:
    r = parse_title(SHOW_RAW, TitleKind.SHOW)
    assert r.kind is TitleKind.SHOW
    assert r.season == 2
    assert r.number_episodes == 6
    assert r.last_aired_date == date(2021, 3, 5)
    assert r.timeline_order == 60
    # Shows have no box office or duration in MCUAPI: the keys are absent, not null.
    assert (r.box_office_usd, r.duration_minutes) == (None, None)


def test_parse_title_allows_missing_optional_fields() -> None:  # Review Focus 3
    raw = {
        **MOVIE_RAW,
        "release_date": None,
        "imdb_id": None,
        "box_office": None,
        "directed_by": None,
        "phase": None,
        "duration": None,
        "updated_at": None,
    }
    r = parse_title(raw, TitleKind.MOVIE)
    assert (r.release_date, r.imdb_id, r.box_office_usd, r.phase) == (None, None, None, None)
    assert (r.directed_by, r.duration_minutes, r.source_updated_at) == (None, None, None)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("Robert Downey Jr.", ("Robert Downey Jr.",)),
        ("Edward Norton, Mark Ruffalo", ("Edward Norton", "Mark Ruffalo")),
        ("  A ,B  ,", ("A", "B")),
        (None, ()),
        ("", ()),
    ],
)
def test_split_played_by(value: str | None, expected: tuple[str, ...]) -> None:
    assert split_played_by(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [
        ("585171547", 585171547),
        (123, 123),
        ("$1,234", 1234),
        (None, None),
        ("", None),
        ("unknown", None),
    ],
)
def test_parse_box_office(value: str | int | None, expected: int | None) -> None:
    assert parse_box_office(value) == expected


def test_parse_character_mcu_flag_variant_and_first_appearance() -> None:
    r = parse_character(CHARACTER_RAW)
    assert r.source_id == 7
    assert r.is_mcu is True
    assert r.variant_of_source_id == 13
    assert r.first_appearance == TitleKey(TitleKind.SHOW, 4)
    assert r.actor_names == ("Actor A", "Actor B")
    assert r.played_by_raw == "Actor A, Actor B"


def test_parse_character_outside_mcu_without_first_appearance() -> None:
    raw = {
        **CHARACTER_RAW,
        "continuity": "X-Men Universe",
        "variant_of": None,
        "first_appearance_tvshow_id": None,
        "played_by": None,
    }
    r = parse_character(raw)
    assert r.is_mcu is False
    assert r.variant_of_source_id is None
    assert r.first_appearance is None
    assert r.actor_names == ()


def test_parse_character_with_both_first_appearances_prefers_movie() -> None:
    # One real MCUAPI character has both ids set.
    r = parse_character({**CHARACTER_RAW, "first_appearance_movie_id": 2})
    assert r.first_appearance == TitleKey(TitleKind.MOVIE, 2)


def test_parse_person() -> None:
    r = parse_person({"id": 3, "name": "Actor C", "created_at": "2026-08-13T00:15:02.453Z"})
    assert (r.source_id, r.name) == (3, "Actor C")


def test_parse_appearance_reads_character_id_and_role() -> None:
    raw = {**CHARACTER_RAW, "role_type": "cameo", "appeared_in": "movie"}
    r = parse_appearance(raw, TitleKey(TitleKind.MOVIE, 2))
    assert r.character_source_id == 7
    assert r.title == TitleKey(TitleKind.MOVIE, 2)
    assert r.role_type == "cameo"


def test_parse_post_credit_scene_uses_movie_or_show_id() -> None:
    raw = {
        "id": 5,
        "movie_id": 1,
        "tvshow_id": None,
        "description": "Someone knocks on a door.",
        "teases_movie_id": None,
        "teases_tvshow_id": 2,
        "is_stinger": True,
    }
    r = parse_post_credit_scene(raw)
    assert r.source_id == 5
    assert r.title == TitleKey(TitleKind.MOVIE, 1)
    assert r.teases == TitleKey(TitleKind.SHOW, 2)
    assert r.is_stinger is True

    in_show = parse_post_credit_scene(
        {**raw, "movie_id": None, "tvshow_id": 3, "teases_tvshow_id": None}
    )
    assert in_show.title == TitleKey(TitleKind.SHOW, 3)
    assert in_show.teases is None


def test_parse_timeline_flattens_branches() -> None:
    raw = [
        {
            "continuity": "MCU",
            "multiverse_designation": "Earth-616",
            "entries": [
                {"id": 1, "title": "Copper Falcon", "chronology_order": 1, "type": "movie"},
                {"id": 1, "title": "Quiet Town", "chronology_order": 2, "type": "tvshow"},
            ],
        },
        {
            "continuity": "Other",
            "multiverse_designation": "Unknown",
            "entries": [{"id": 9, "title": "Elsewhere", "chronology_order": 0, "type": "movie"}],
        },
    ]
    records = parse_timeline(raw)
    assert [(r.continuity, r.title, r.chronology_order) for r in records] == [
        ("MCU", TitleKey(TitleKind.MOVIE, 1), 1),
        ("MCU", TitleKey(TitleKind.SHOW, 1), 2),
        ("Other", TitleKey(TitleKind.MOVIE, 9), 0),
    ]
    assert records[2].multiverse_designation == "Unknown"


def test_kind_from_api_type_rejects_unknown() -> None:
    assert kind_from_api_type("movie") is TitleKind.MOVIE
    assert kind_from_api_type("tvshow") is TitleKind.SHOW
    with pytest.raises(ValueError):
        kind_from_api_type("comic")
