"""Writes parsed records into the database.

Every function works inside a Session the caller owns and never commits: the import
runs them all in one transaction, so a failure leaves the database as it was.

Two kinds of write:
- **Upsert** (titles, people, characters): insert new rows, update existing ones in
  place, delete rows that MCUAPI no longer has. Existing rows keep their database id.
- **Replace** (all the link tables): delete every row, then insert the new set. Simpler,
  and nothing points at these rows.

Links that point at something we don't have (an unknown character or title, an actor
name with no `people` record) are skipped and returned as warnings, never raised.
"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from mcu_guide.db.models import (
    Appearance,
    Character,
    CharacterActor,
    Person,
    PostCreditScene,
    TimelineEntry,
    Title,
)
from mcu_guide.importer.records import (
    AppearanceRecord,
    CharacterRecord,
    PersonRecord,
    PostCreditSceneRecord,
    TimelineEntryRecord,
    TitleKey,
    TitleRecord,
)


def upsert_titles(session: Session, records: Sequence[TitleRecord]) -> dict[TitleKey, int]:
    """Returns a map from each title's MCUAPI key to its database id."""
    if records:
        # TitleRecord has exactly the MCUAPI columns of Title, so asdict() gives a row. The
        # Wikipedia link columns aren't in it, so this upsert never changes them.
        rows = [asdict(record) for record in records]
        statement = pg_insert(Title).values(rows)
        # INSERT ... ON CONFLICT (kind, source_id) DO UPDATE SET <every other column>
        statement = statement.on_conflict_do_update(
            index_elements=[Title.kind, Title.source_id],
            set_={
                name: statement.excluded[name]
                for name in rows[0]
                if name not in ("kind", "source_id")
            },
        )
        session.execute(statement)

    wanted = {record.key for record in records}
    ids: dict[TitleKey, int] = {}
    stale_ids: list[int] = []
    for row in session.execute(select(Title.id, Title.kind, Title.source_id)):
        key = TitleKey(row.kind, row.source_id)
        if key in wanted:
            ids[key] = row.id
        else:
            stale_ids.append(row.id)
    if stale_ids:
        # Their appearances, scenes and timeline entries go too (ON DELETE CASCADE).
        session.execute(delete(Title).where(Title.id.in_(stale_ids)))
    return ids


def upsert_people(session: Session, records: Sequence[PersonRecord]) -> dict[int, int]:
    """Returns a map from MCUAPI person id to database id."""
    if records:
        statement = pg_insert(Person).values([asdict(record) for record in records])
        statement = statement.on_conflict_do_update(
            index_elements=[Person.source_id], set_={"name": statement.excluded.name}
        )
        session.execute(statement)

    wanted = {record.source_id for record in records}
    session.execute(delete(Person).where(Person.source_id.not_in(wanted)))
    return dict(session.execute(select(Person.source_id, Person.id)).all())


def upsert_characters(
    session: Session,
    records: Sequence[CharacterRecord],
    title_ids: Mapping[TitleKey, int],
) -> tuple[dict[int, int], list[str]]:
    """Returns a map from MCUAPI character id to database id, and warnings.

    Two passes, because `variant_of` points at another character, which may come later
    in the list and so may not have a database id yet:
    1. upsert every character without its references;
    2. set `variant_of_id` and `first_appearance_title_id` now that all ids exist.
    """
    # Pass 1
    if records:
        rows = [
            {
                "source_id": r.source_id,
                "name": r.name,
                "alias": r.alias,
                "description": r.description,
                "image_url": r.image_url,
                "continuity": r.continuity,
                "is_mcu": r.is_mcu,
                "multiverse_designation": r.multiverse_designation,
                "played_by_raw": r.played_by_raw,
            }
            for r in records
        ]
        statement = pg_insert(Character).values(rows)
        statement = statement.on_conflict_do_update(
            index_elements=[Character.source_id],
            set_={name: statement.excluded[name] for name in rows[0] if name != "source_id"},
        )
        session.execute(statement)

    wanted = {record.source_id for record in records}
    session.execute(delete(Character).where(Character.source_id.not_in(wanted)))
    character_ids = dict(session.execute(select(Character.source_id, Character.id)).all())

    # Pass 2
    warnings: list[str] = []
    references: list[dict[str, Any]] = []
    for record in records:
        variant_of_id = None
        if record.variant_of_source_id is not None:
            variant_of_id = character_ids.get(record.variant_of_source_id)
            if variant_of_id is None:
                warnings.append(
                    f"Character '{record.name}' (source id {record.source_id}) is a variant of "
                    f"unknown character {record.variant_of_source_id}"
                )
        first_appearance_title_id = None
        if record.first_appearance is not None:
            first_appearance_title_id = title_ids.get(record.first_appearance)
            if first_appearance_title_id is None:
                warnings.append(
                    f"Character '{record.name}' (source id {record.source_id}) first appears "
                    f"in unknown title {_describe(record.first_appearance)}"
                )
        references.append(
            {
                "id": character_ids[record.source_id],
                "variant_of_id": variant_of_id,
                "first_appearance_title_id": first_appearance_title_id,
            }
        )
    if references:
        # A list of dicts that each include the primary key runs one UPDATE per row.
        session.execute(update(Character), references)
    return character_ids, warnings


def replace_character_actors(
    session: Session,
    records: Sequence[CharacterRecord],
    character_ids: Mapping[int, int],
    people: Sequence[PersonRecord],
    person_ids: Mapping[int, int],
) -> tuple[int, list[str]]:
    """Links characters to people by matching the names in `played_by` to people's names
    exactly (after trimming spaces). Returns the number of links and warnings."""
    session.execute(delete(CharacterActor))

    person_source_id_by_name = {person.name.strip(): person.source_id for person in people}
    links: set[tuple[int, int]] = set()
    warnings: list[str] = []
    for record in records:
        for name in record.actor_names:
            person_source_id = person_source_id_by_name.get(name)
            if person_source_id is None:
                warnings.append(
                    f"Unmatched actor '{name}' for character '{record.name}' "
                    f"(source id {record.source_id})"
                )
                continue
            links.add((character_ids[record.source_id], person_ids[person_source_id]))

    _insert_rows(
        session,
        CharacterActor,
        [{"character_id": c, "person_id": p} for c, p in sorted(links)],
    )
    return len(links), warnings


def replace_appearances(
    session: Session,
    records: Sequence[AppearanceRecord],
    character_ids: Mapping[int, int],
    title_ids: Mapping[TitleKey, int],
) -> tuple[int, list[str]]:
    """Returns the number of appearances stored, and warnings."""
    session.execute(delete(Appearance))

    rows: dict[tuple[int, int], dict[str, Any]] = {}  # keyed by the primary key, to skip repeats
    warnings: list[str] = []
    for record in records:
        character_id = character_ids.get(record.character_source_id)
        title_id = title_ids.get(record.title)
        if character_id is None or title_id is None:
            warnings.append(
                f"Skipped appearance of character {record.character_source_id} "
                f"in {_describe(record.title)}: "
                + ("unknown character" if character_id is None else "unknown title")
            )
            continue
        rows.setdefault(
            (character_id, title_id),
            {"character_id": character_id, "title_id": title_id, "role_type": record.role_type},
        )

    _insert_rows(session, Appearance, list(rows.values()))
    return len(rows), warnings


def replace_post_credit_scenes(
    session: Session,
    records: Sequence[PostCreditSceneRecord],
    title_ids: Mapping[TitleKey, int],
) -> tuple[int, list[str]]:
    """Returns the number of scenes stored, and warnings."""
    session.execute(delete(PostCreditScene))

    rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    for record in records:
        title_id = title_ids.get(record.title)
        if title_id is None:
            warnings.append(
                f"Skipped post-credit scene {record.source_id}: "
                f"unknown title {_describe(record.title)}"
            )
            continue
        teases_title_id = None
        if record.teases is not None:
            teases_title_id = title_ids.get(record.teases)
            if teases_title_id is None:
                warnings.append(
                    f"Post-credit scene {record.source_id} teases unknown title "
                    f"{_describe(record.teases)}"
                )
        rows.append(
            {
                "source_id": record.source_id,
                "title_id": title_id,
                "description": record.description,
                "is_stinger": record.is_stinger,
                "teases_title_id": teases_title_id,
            }
        )

    _insert_rows(session, PostCreditScene, rows)
    return len(rows), warnings


def replace_timeline(
    session: Session,
    records: Sequence[TimelineEntryRecord],
    title_ids: Mapping[TitleKey, int],
) -> tuple[int, list[str]]:
    """Returns the number of timeline entries stored, and warnings."""
    session.execute(delete(TimelineEntry))

    rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    for record in records:
        title_id = title_ids.get(record.title)
        if title_id is None:
            warnings.append(
                f"Skipped timeline entry in '{record.continuity}': "
                f"unknown title {_describe(record.title)}"
            )
            continue
        rows.append(
            {
                "continuity": record.continuity,
                "multiverse_designation": record.multiverse_designation,
                "title_id": title_id,
                "chronology_order": record.chronology_order,
            }
        )

    _insert_rows(session, TimelineEntry, rows)
    return len(rows), warnings


def _insert_rows(session: Session, model: type[Any], rows: list[dict[str, Any]]) -> None:
    """One INSERT for many rows. Skipped when there are none (an empty list would fail)."""
    if rows:
        session.execute(insert(model), rows)


def _describe(key: TitleKey) -> str:
    return f"{key.kind} {key.source_id}"
