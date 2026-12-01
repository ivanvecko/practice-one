"""The loader writes parsed records into Postgres. Each test loads the shared invented
sample dataset (tests/fakes/mcuapi.py) through the real parsers."""

from dataclasses import dataclass, replace

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.models import (
    Appearance,
    Character,
    CharacterActor,
    Person,
    PostCreditScene,
    TimelineEntry,
    Title,
    TitleKind,
)
from mcu_guide.importer.loader import (
    replace_appearances,
    replace_character_actors,
    replace_post_credit_scenes,
    replace_timeline,
    upsert_characters,
    upsert_people,
    upsert_titles,
)
from mcu_guide.importer.records import (
    AppearanceRecord,
    CharacterRecord,
    PersonRecord,
    PostCreditSceneRecord,
    TimelineEntryRecord,
    TitleKey,
    TitleRecord,
    kind_from_api_type,
    parse_appearance,
    parse_character,
    parse_person,
    parse_post_credit_scene,
    parse_timeline,
    parse_title,
)
from tests.fakes.mcuapi import sample_dataset

MOVIE_1 = TitleKey(TitleKind.MOVIE, 1)
MOVIE_2 = TitleKey(TitleKind.MOVIE, 2)
SHOW_1 = TitleKey(TitleKind.SHOW, 1)


@dataclass
class Sample:
    titles: list[TitleRecord]
    people: list[PersonRecord]
    characters: list[CharacterRecord]
    appearances: list[AppearanceRecord]
    scenes: list[PostCreditSceneRecord]
    timeline: list[TimelineEntryRecord]


def parsed_sample() -> Sample:
    fake = sample_dataset()
    return Sample(
        titles=[parse_title(m, TitleKind.MOVIE) for m in fake.movies]
        + [parse_title(s, TitleKind.SHOW) for s in fake.tvshows],
        people=[parse_person(p) for p in fake.people],
        characters=[parse_character(c) for c in fake.characters],
        appearances=[
            parse_appearance(item, TitleKey(kind_from_api_type(api_type), source_id))
            for (api_type, source_id), items in fake.characters_by_title.items()
            for item in items
        ],
        scenes=[parse_post_credit_scene(s) for s in fake.post_credit_scenes],
        timeline=parse_timeline(fake.timeline),
    )


def count(session: Session, model: type[object]) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_upsert_titles_twice_does_not_duplicate_and_updates_fields(
    session_factory: sessionmaker[Session],
) -> None:
    sample = parsed_sample()
    with session_factory.begin() as s:
        first_ids = upsert_titles(s, sample.titles)

    renamed = [replace(t, title="Renamed") if t.key == MOVIE_1 else t for t in sample.titles]
    with session_factory.begin() as s:
        second_ids = upsert_titles(s, renamed)

    with session_factory() as s:
        assert count(s, Title) == 3
        assert s.scalar(select(Title.title).where(Title.id == second_ids[MOVIE_1])) == "Renamed"
    # Existing rows keep their id, so links to them stay valid.
    assert second_ids == first_ids


def test_movie_and_show_with_same_source_id_are_separate(
    session_factory: sessionmaker[Session],
) -> None:  # Review Focus 5
    sample = parsed_sample()
    with session_factory.begin() as s:
        title_ids = upsert_titles(s, sample.titles)
        character_ids, _ = upsert_characters(s, sample.characters, title_ids)
        replace_appearances(s, sample.appearances, character_ids, title_ids)

    assert title_ids[MOVIE_1] != title_ids[SHOW_1]
    with session_factory() as s:

        def characters_in(key: TitleKey) -> set[int]:
            query = (
                select(Character.source_id)
                .join(Appearance, Appearance.character_id == Character.id)
                .where(Appearance.title_id == title_ids[key])
            )
            return set(s.scalars(query))

        assert characters_in(MOVIE_1) == {1, 3}
        assert characters_in(SHOW_1) == {2, 4}


def test_titles_missing_from_records_are_deleted(session_factory: sessionmaker[Session]) -> None:
    sample = parsed_sample()
    with session_factory.begin() as s:
        title_ids = upsert_titles(s, sample.titles)
        character_ids, _ = upsert_characters(s, sample.characters, title_ids)
        replace_appearances(s, sample.appearances, character_ids, title_ids)

    without_show = [t for t in sample.titles if t.key != SHOW_1]
    with session_factory.begin() as s:
        new_ids = upsert_titles(s, without_show)

    assert set(new_ids) == {MOVIE_1, MOVIE_2}
    with session_factory() as s:
        assert count(s, Title) == 2
        show_appearances = select(func.count()).where(Appearance.title_id == title_ids[SHOW_1])
        assert s.scalar(show_appearances) == 0
        assert count(s, Appearance) == 4  # the movies' appearances are untouched


def test_variant_of_resolves_in_second_pass(session_factory: sessionmaker[Session]) -> None:
    sample = parsed_sample()
    # The variant (source id 2) comes before its original (source id 1), so a single pass
    # could not know the original's database id yet.
    variant_first = list(reversed(sample.characters))
    with session_factory.begin() as s:
        title_ids = upsert_titles(s, sample.titles)
        character_ids, warnings = upsert_characters(s, variant_first, title_ids)

    assert warnings == []
    with session_factory() as s:
        variant = s.execute(select(Character).where(Character.source_id == 2)).scalar_one()
        assert variant.variant_of_id == character_ids[1]
        assert variant.first_appearance_title_id == title_ids[SHOW_1]
        original = s.execute(select(Character).where(Character.source_id == 1)).scalar_one()
        assert original.variant_of_id is None
        assert original.first_appearance_title_id == title_ids[MOVIE_1]


def test_characters_missing_from_records_are_deleted(
    session_factory: sessionmaker[Session],
) -> None:
    sample = parsed_sample()
    with session_factory.begin() as s:
        title_ids = upsert_titles(s, sample.titles)
        upsert_characters(s, sample.characters, title_ids)

    # Character 1 disappears upstream; character 2 was its variant.
    remaining = [c for c in sample.characters if c.source_id != 1]
    with session_factory.begin() as s:
        character_ids, warnings = upsert_characters(s, remaining, title_ids)

    assert set(character_ids) == {2, 3, 4}
    assert any("variant" in w and "1" in w for w in warnings)
    with session_factory() as s:
        assert count(s, Character) == 3
        variant = s.execute(select(Character).where(Character.source_id == 2)).scalar_one()
        assert variant.variant_of_id is None


def test_recast_character_links_both_actors(session_factory: sessionmaker[Session]) -> None:
    sample = parsed_sample()
    with session_factory.begin() as s:
        title_ids = upsert_titles(s, sample.titles)
        person_ids = upsert_people(s, sample.people)
        character_ids, _ = upsert_characters(s, sample.characters, title_ids)
        rows, _ = replace_character_actors(
            s, sample.characters, character_ids, sample.people, person_ids
        )

    # Character 1: Actor A and Actor B. Characters 2 and 4: Actor C. Character 3: no match.
    assert rows == 4
    with session_factory() as s:
        actors_of_mira = (
            select(Person.name)
            .join(CharacterActor, CharacterActor.person_id == Person.id)
            .where(CharacterActor.character_id == character_ids[1])
        )
        assert set(s.scalars(actors_of_mira)) == {"Actor A", "Actor B"}


def test_unmatched_actor_names_become_warnings(
    session_factory: sessionmaker[Session],
) -> None:  # Review Focus 4
    sample = parsed_sample()
    with session_factory.begin() as s:
        title_ids = upsert_titles(s, sample.titles)
        person_ids = upsert_people(s, sample.people)
        character_ids, _ = upsert_characters(s, sample.characters, title_ids)
        _, warnings = replace_character_actors(
            s, sample.characters, character_ids, sample.people, person_ids
        )

    assert len(warnings) == 1
    assert "Actor Z" in warnings[0] and "Old Rival" in warnings[0]


def test_post_credit_scene_links_teased_title(session_factory: sessionmaker[Session]) -> None:
    sample = parsed_sample()
    with session_factory.begin() as s:
        title_ids = upsert_titles(s, sample.titles)
        rows, warnings = replace_post_credit_scenes(s, sample.scenes, title_ids)

    assert (rows, warnings) == (1, [])
    with session_factory() as s:
        scene = s.execute(select(PostCreditScene)).scalar_one()
        assert scene.title_id == title_ids[MOVIE_1]
        assert scene.teases_title_id == title_ids[MOVIE_2]


def test_timeline_entries_point_at_titles_in_order(
    session_factory: sessionmaker[Session],
) -> None:
    sample = parsed_sample()
    with session_factory.begin() as s:
        title_ids = upsert_titles(s, sample.titles)
        rows, warnings = replace_timeline(s, sample.timeline, title_ids)

    assert (rows, warnings) == (3, [])
    with session_factory() as s:
        in_order = select(TimelineEntry.title_id).order_by(TimelineEntry.chronology_order)
        assert list(s.scalars(in_order)) == [
            title_ids[MOVIE_1],
            title_ids[SHOW_1],
            title_ids[MOVIE_2],
        ]


def test_links_to_unknown_records_become_warnings(
    session_factory: sessionmaker[Session],
) -> None:
    sample = parsed_sample()
    unknown_title = TitleKey(TitleKind.MOVIE, 99)
    appearances = [
        *sample.appearances,
        sample.appearances[0],  # listed twice upstream: stored once
        AppearanceRecord(character_source_id=42, title=MOVIE_1, role_type="cameo"),
        AppearanceRecord(character_source_id=1, title=unknown_title, role_type="main"),
    ]
    scenes = [replace(sample.scenes[0], source_id=2, title=unknown_title)]
    timeline = [replace(sample.timeline[0], title=unknown_title)]
    with session_factory.begin() as s:
        title_ids = upsert_titles(s, sample.titles)
        character_ids, _ = upsert_characters(s, sample.characters, title_ids)
        appearance_rows, appearance_warnings = replace_appearances(
            s, appearances, character_ids, title_ids
        )
        scene_rows, scene_warnings = replace_post_credit_scenes(s, scenes, title_ids)
        timeline_rows, timeline_warnings = replace_timeline(s, timeline, title_ids)

    assert appearance_rows == len(sample.appearances)
    assert len(appearance_warnings) == 2
    assert (scene_rows, len(scene_warnings)) == (0, 1)
    assert (timeline_rows, len(timeline_warnings)) == (0, 1)
