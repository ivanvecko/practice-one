"""The whole import, in two phases:

1. **Fetch:** read everything from MCUAPI and parse it into records. No database access.
2. **Write:** one database transaction that runs the loaders in dependency order.

If anything fails in phase 1 (MCUAPI down, too many errors), phase 2 never starts, so
the database stays exactly as it was. If anything fails in phase 2, the transaction is
rolled back, with the same result.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy.orm import Session, sessionmaker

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
) -> ImportReport:
    started_at = time.monotonic()
    data = fetch_all(client, progress)

    progress("Writing to the database (one transaction)...")
    report = ImportReport()
    # `begin()` commits when the block ends normally and rolls back if it raises.
    with session_factory.begin() as session:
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

    report.titles = len(title_ids)
    report.people = len(person_ids)
    report.characters = len(character_ids)
    report.duration_s = time.monotonic() - started_at
    return report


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
