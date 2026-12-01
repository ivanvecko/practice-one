"""The whole import, in two phases:

1. **Fetch:** read everything from MCUAPI and parse it into records. No database access.
2. **Write:** one database transaction that runs the loaders in dependency order.

If anything fails in phase 1 (MCUAPI down, too many errors), phase 2 never starts, so
the database stays exactly as it was. If anything fails in phase 2, the transaction is
rolled back, with the same result.

Phase 2 also refuses to delete a large part of any table (the "mass-delete guard"). An
empty or cut-short answer from MCUAPI can still add up to its own `total`, and would
otherwise look exactly like "everything was removed upstream".
"""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.base import Base
from mcu_guide.db.models import TitleKind
from mcu_guide.importer.loader import (
    replace_appearances,
    replace_character_actors,
    replace_post_credit_scenes,
    replace_timeline,
    upsert_characters,
    upsert_people,
    upsert_titles,
)
from mcu_guide.importer.mcuapi_client import McuApiClient
from mcu_guide.importer.records import (
    AppearanceRecord,
    CharacterRecord,
    PersonRecord,
    PostCreditSceneRecord,
    TimelineEntryRecord,
    TitleRecord,
    parse_appearance,
    parse_character,
    parse_person,
    parse_post_credit_scene,
    parse_timeline,
    parse_title,
)

PROGRESS_EVERY_N_TITLES = 25

# The mass-delete guard stops the import when a table would lose more than
# MASS_DELETE_MIN_ROWS rows *and* more than MASS_DELETE_PERCENT of its rows. Normal
# upstream changes (a few records removed or merged) stay well under both.
MASS_DELETE_MIN_ROWS = 10
MASS_DELETE_PERCENT = 20


class MassDeleteError(Exception):
    """The import would delete too much at once, so nothing was written."""


@dataclass
class ImportReport:
    titles: int = 0
    characters: int = 0
    people: int = 0
    appearances: int = 0
    character_actors: int = 0
    post_credit_scenes: int = 0
    timeline_entries: int = 0
    warnings: list[str] = field(default_factory=list)
    duration_s: float = 0.0

    def summary(self) -> str:
        lines = [
            f"Titles: {self.titles}",
            f"Characters: {self.characters}",
            f"People: {self.people}",
            f"Appearances: {self.appearances}",
            f"Character actors: {self.character_actors}",
            f"Post-credit scenes: {self.post_credit_scenes}",
            f"Timeline entries: {self.timeline_entries}",
            f"Duration: {self.duration_s:.1f}s",
            f"Warnings ({len(self.warnings)}):",
        ]
        lines += [f"  - {warning}" for warning in self.warnings]
        return "\n".join(lines)


@dataclass(frozen=True)
class FetchedData:
    """Everything phase 1 read from MCUAPI, already parsed."""

    titles: list[TitleRecord]
    people: list[PersonRecord]
    characters: list[CharacterRecord]
    appearances: list[AppearanceRecord]
    post_credit_scenes: list[PostCreditSceneRecord]
    timeline: list[TimelineEntryRecord]


def run_import(
    session_factory: sessionmaker[Session],
    client: McuApiClient,
    progress: Callable[[str], None] = print,
    allow_mass_delete: bool = False,
) -> ImportReport:
    """Raises McuApiError if the fetch fails, and MassDeleteError if the import would
    delete too much (unless `allow_mass_delete`). Either way, nothing is written."""
    started_at = time.monotonic()
    data = fetch_all(client, progress)

    progress("Writing to the database (one transaction)...")
    report = ImportReport()
    # `begin()` commits when the block ends normally and rolls back if it raises.
    with session_factory.begin() as session:
        rows_before = count_rows(session)

        title_ids = upsert_titles(session, data.titles)
        person_ids = upsert_people(session, data.people)
        character_ids, warnings = upsert_characters(session, data.characters, title_ids)
        report.warnings += warnings
        report.character_actors, warnings = replace_character_actors(
            session, data.characters, character_ids, data.people, person_ids
        )
        report.warnings += warnings
        report.appearances, warnings = replace_appearances(
            session, data.appearances, character_ids, title_ids
        )
        report.warnings += warnings
        report.post_credit_scenes, warnings = replace_post_credit_scenes(
            session, data.post_credit_scenes, title_ids
        )
        report.warnings += warnings
        report.timeline_entries, warnings = replace_timeline(session, data.timeline, title_ids)
        report.warnings += warnings

        # The writes above are not committed yet, so raising here undoes all of them.
        rows_after = count_rows(session)
        too_much = tables_with_mass_deletes(rows_before, rows_after)
        if too_much and not allow_mass_delete:
            changes = ", ".join(
                f"{table}: {rows_before[table]} -> {rows_after[table]} rows" for table in too_much
            )
            raise MassDeleteError(f"The import would delete too much ({changes})")

    report.titles = len(title_ids)
    report.people = len(person_ids)
    report.characters = len(character_ids)
    report.duration_s = time.monotonic() - started_at
    return report


def count_rows(session: Session) -> dict[str, int]:
    """The number of rows in every table, by table name. Covers every table on
    `Base.metadata`, so tables added in later stages are guarded too."""
    return {
        table.name: session.scalar(select(func.count()).select_from(table)) or 0
        for table in Base.metadata.sorted_tables
    }


def tables_with_mass_deletes(
    rows_before: Mapping[str, int], rows_after: Mapping[str, int]
) -> list[str]:
    """The tables that lost more than MASS_DELETE_MIN_ROWS rows and more than
    MASS_DELETE_PERCENT of their rows. A table that grew or kept its size is never listed.
    """
    flagged: list[str] = []
    for table, before in rows_before.items():
        lost = before - rows_after[table]
        # `lost * 100 > before * percent` is "lost / before > percent / 100" in whole
        # numbers, so there is no rounding and no division by zero for empty tables.
        if lost > MASS_DELETE_MIN_ROWS and lost * 100 > before * MASS_DELETE_PERCENT:
            flagged.append(table)
    return flagged


def fetch_all(client: McuApiClient, progress: Callable[[str], None]) -> FetchedData:
    """Phase 1: read and parse everything. Raises McuApiError if MCUAPI keeps failing."""
    progress("Fetching lists from MCUAPI...")
    titles = [parse_title(raw, TitleKind.MOVIE) for raw in client.list_all("/movies")]
    titles += [parse_title(raw, TitleKind.SHOW) for raw in client.list_all("/tvshows")]
    characters = [parse_character(raw) for raw in client.list_all("/characters")]
    people = [parse_person(raw) for raw in client.list_all("/people")]
    scenes = [parse_post_credit_scene(raw) for raw in client.list_all("/post-credit-scenes")]
    timeline = parse_timeline(client.timeline())

    # Which characters appear in which title is only available one title at a time.
    progress(f"Fetching the characters of {len(titles)} titles...")
    appearances: list[AppearanceRecord] = []
    for number, title in enumerate(titles, start=1):
        appearances += [
            parse_appearance(raw, title.key) for raw in client.characters_in_title(title.key)
        ]
        if number % PROGRESS_EVERY_N_TITLES == 0:
            progress(f"  {number}/{len(titles)} titles")

    return FetchedData(
        titles=titles,
        people=people,
        characters=characters,
        appearances=appearances,
        post_credit_scenes=scenes,
        timeline=timeline,
    )
