"""The whole import against the fake MCUAPI: fetch everything, then write in one go."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.base import Base
from mcu_guide.db.models import Character, Title, TitleKind
from mcu_guide.importer.mcuapi_client import McuApiError
from mcu_guide.importer.run import ImportReport, run_import
from tests.fakes.mcuapi import client_for, movie, sample_dataset


def noop(_: str) -> None:
    pass


def table_counts(session_factory: sessionmaker[Session]) -> dict[str, int]:
    """Row count per table."""
    with session_factory() as s:
        return {
            table.name: s.scalar(select(func.count()).select_from(table)) or 0
            for table in Base.metadata.sorted_tables
        }


def test_import_loads_sample_dataset(session_factory: sessionmaker[Session]) -> None:
    report = run_import(session_factory, client_for(sample_dataset()), progress=noop)
    assert (report.titles, report.characters, report.people) == (3, 4, 3)
    assert (report.appearances, report.character_actors) == (6, 4)
    assert report.post_credit_scenes == 1 and report.timeline_entries == 3
    assert any("Actor Z" in w for w in report.warnings)
    assert table_counts(session_factory) == {
        "titles": 3,
        "characters": 4,
        "people": 3,
        "character_actors": 4,
        "appearances": 6,
        "post_credit_scenes": 1,
        "timeline_entries": 3,
    }


def test_second_import_is_idempotent(session_factory: sessionmaker[Session]) -> None:
    run_import(session_factory, client_for(sample_dataset()), progress=noop)
    first = table_counts(session_factory)
    run_import(session_factory, client_for(sample_dataset()), progress=noop)
    assert table_counts(session_factory) == first


def test_failed_fetch_leaves_database_unchanged(
    session_factory: sessionmaker[Session],
) -> None:  # Review Focus 1
    run_import(session_factory, client_for(sample_dataset()), progress=noop)
    before = table_counts(session_factory)
    # The next import would add a movie, but MCUAPI fails late: the 5 lists, the timeline
    # and the first title's characters load (7 requests), then every request fails.
    broken = sample_dataset()
    broken.movies.append(movie(3))
    broken.fail_after_requests = 7
    with pytest.raises(McuApiError):
        run_import(session_factory, client_for(broken), progress=noop)
    assert table_counts(session_factory) == before
    with session_factory() as s:
        assert s.scalar(select(Title.id).where(Title.source_id == 3)) is None


def test_records_removed_upstream_are_deleted(
    session_factory: sessionmaker[Session],
) -> None:  # Review Focus 2
    run_import(session_factory, client_for(sample_dataset()), progress=noop)

    # Upstream, movie 2 and character 3 ("Old Rival") are removed everywhere they appeared.
    fake = sample_dataset()
    fake.movies = [m for m in fake.movies if m["id"] != 2]
    fake.characters = [c for c in fake.characters if c["id"] != 3]
    del fake.characters_by_title[("movie", 2)]
    fake.characters_by_title[("movie", 1)] = [
        c for c in fake.characters_by_title[("movie", 1)] if c["id"] != 3
    ]
    branch = fake.timeline[0]
    branch["entries"] = [e for e in branch["entries"] if (e["type"], e["id"]) != ("movie", 2)]
    report = run_import(session_factory, client_for(fake), progress=noop)

    with session_factory() as s:
        assert {tuple(row) for row in s.execute(select(Title.kind, Title.source_id))} == {
            (TitleKind.MOVIE, 1),
            (TitleKind.SHOW, 1),
        }
        assert set(s.scalars(select(Character.source_id))) == {1, 2, 4}
    counts = table_counts(session_factory)
    # Left: Mira in movie 1; the variant and the mayor in show 1.
    assert counts["appearances"] == 3
    assert counts["timeline_entries"] == 2
    # The scene in movie 1 stays, but the movie it teased is gone.
    assert counts["post_credit_scenes"] == 1
    assert any("teases unknown title" in w for w in report.warnings)


def test_summary_lists_counts_duration_and_warnings() -> None:
    report = ImportReport(
        titles=3,
        characters=4,
        people=3,
        appearances=6,
        character_actors=4,
        post_credit_scenes=1,
        timeline_entries=3,
        warnings=["first problem", "second problem"],
        duration_s=12.34,
    )
    lines = report.summary().splitlines()
    assert lines[:7] == [
        "Titles: 3",
        "Characters: 4",
        "People: 3",
        "Appearances: 6",
        "Character actors: 4",
        "Post-credit scenes: 1",
        "Timeline entries: 3",
    ]
    assert lines[7] == "Duration: 12.3s"
    assert lines[8] == "Warnings (2):"
    assert "first problem" in lines[9] and "second problem" in lines[10]
