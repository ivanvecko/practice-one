"""The list pages' queries, against the invented catalog."""

from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.models import Character, Person, TitleKind
from mcu_guide.services.lists import (
    ActorRow,
    CharacterRow,
    ListPage,
    TitleRow,
    list_actors,
    list_characters,
    list_titles,
)
from mcu_guide.services.titles import WatchOrder, watch_order
from tests.fakes.catalog import (
    FALCON_1998,
    FALCON_2008,
    FALCON_POSTER,
    FALCON_RETURNS,
    MAYOR,
    MIRA_MCU,
    MIRA_OLD,
    NIGHT_MARKET,
    QUIET_TOWN_POSTER,
    QUIET_TOWN_S1,
    QUIET_TOWN_S2,
    RIVAL,
    seed_catalog,
)


def titles(session: Session, **changes: Any) -> ListPage[TitleRow]:
    options: dict[str, Any] = {"mcu_only": True, "kind": None, "offset": 0, "limit": 50}
    return list_titles(session, **(options | changes))


def characters(session: Session, **changes: Any) -> ListPage[CharacterRow]:
    options: dict[str, Any] = {"search": "", "mcu_only": True, "offset": 0, "limit": 50}
    return list_characters(session, **(options | changes))


def actors(session: Session, **changes: Any) -> ListPage[ActorRow]:
    options: dict[str, Any] = {"search": "", "offset": 0, "limit": 50}
    return list_actors(session, **(options | changes))


def title_ids(page: ListPage[TitleRow]) -> list[int]:
    return [row.summary.id for row in page.items]


def character_ids(rows: ListPage[CharacterRow] | list[CharacterRow]) -> list[int]:
    items = rows.items if isinstance(rows, ListPage) else rows
    return [row.summary.id for row in items]


def actor_names(page: ListPage[ActorRow]) -> list[str]:
    return [row.name for row in page.items]


def test_titles_come_in_release_order_with_undated_last(catalog_session: Session) -> None:
    page = titles(catalog_session)
    assert title_ids(page) == [
        FALCON_2008,
        FALCON_RETURNS,
        QUIET_TOWN_S1,
        QUIET_TOWN_S2,
        NIGHT_MARKET,
    ]
    assert page.total == 5
    first = page.items[0]
    assert (first.phase, first.cover_url) == (1, "https://images.test/copper-falcon.jpg")


def test_a_title_has_its_mcuapi_cover_and_its_wikipedia_articles_lead_image(
    catalog_session: Session,
) -> None:
    page = titles(catalog_session)
    images = {row.summary.id: (row.cover_url, row.lead_image_url) for row in page.items}
    assert images == {
        # Both: the page shows the cover, and the lead image if the cover doesn't load.
        FALCON_2008: ("https://images.test/copper-falcon.jpg", FALCON_POSTER),
        FALCON_RETURNS: (None, None),  # no cover and no article
        QUIET_TOWN_S1: (None, QUIET_TOWN_POSTER),  # the seasons share the series article
        QUIET_TOWN_S2: (None, QUIET_TOWN_POSTER),
        NIGHT_MARKET: (None, None),  # no cover and no article
    }


def test_titles_match_the_watch_order_tools_release_order(catalog_session: Session) -> None:
    watch = watch_order(catalog_session, "MCU", WatchOrder.RELEASE, limit=100)
    assert [row.summary for row in titles(catalog_session).items] == watch.items


def test_titles_of_every_continuity_or_of_one_kind(catalog_session: Session) -> None:
    assert title_ids(titles(catalog_session, mcu_only=False))[0] == FALCON_1998
    shows = titles(catalog_session, kind=TitleKind.SHOW)
    assert title_ids(shows) == [QUIET_TOWN_S1, QUIET_TOWN_S2]
    assert shows.total == 2


def test_a_page_is_a_window_with_the_total(catalog_session: Session) -> None:
    page = titles(catalog_session, offset=1, limit=2)
    assert title_ids(page) == [FALCON_RETURNS, QUIET_TOWN_S1]
    assert page.total == 5
    past = titles(catalog_session, offset=10, limit=2)
    assert past.items == []
    assert past.total == 5


def test_characters_come_by_name_with_the_mcu_first(catalog_session: Session) -> None:
    every = characters(catalog_session, mcu_only=False)
    assert character_ids(every) == [MIRA_MCU, MIRA_OLD, RIVAL, MAYOR]
    assert character_ids(characters(catalog_session)) == [MIRA_MCU, RIVAL, MAYOR]
    mira = every.items[0]
    assert mira.summary.actors == ("Rowan Pike", "Ellis Thorne")
    assert mira.image_url == "https://images.test/mira-vale.jpg"


def test_character_search_matches_part_of_a_name_or_alias_in_any_case(
    catalog_session: Session,
) -> None:
    by_alias = characters(catalog_session, search="FALCON", mcu_only=False)
    assert character_ids(by_alias) == [MIRA_MCU, MIRA_OLD]
    found = characters(catalog_session, search="mayo")
    assert character_ids(found) == [MAYOR]
    assert found.total == 1


def test_search_treats_wildcards_as_text_and_ignores_spaces(catalog_session: Session) -> None:
    for wildcard in ["%", "_"]:
        assert characters(catalog_session, search=wildcard, mcu_only=False).total == 0
        assert actors(catalog_session, search=wildcard).total == 0
    assert characters(catalog_session, search="  mira  ", mcu_only=False).total == 2
    assert characters(catalog_session, search="   ", mcu_only=False).total == 4


def test_actors_are_the_names_in_played_by_even_without_a_people_row(
    catalog_session: Session,
) -> None:
    page = actors(catalog_session)
    assert actor_names(page) == [
        "Casey Morrow",
        "Ellis Thorne",
        "Jordan Vance",
        "Rowan Pike",
        "Sam Unlisted",  # named in `played_by`, but has no `people` row
    ]
    assert page.total == 5


def test_someone_without_a_role_is_not_an_actor(session_factory: sessionmaker[Session]) -> None:
    seed_catalog(session_factory)
    with session_factory.begin() as session:
        session.add(Person(source_id=99, name="Dana Example"))  # a director, say
    with session_factory() as session:
        assert "Dana Example" not in actor_names(actors(session))


def test_actor_names_are_split_like_split_played_by(
    session_factory: sessionmaker[Session],
) -> None:
    seed_catalog(session_factory)
    with session_factory.begin() as session:
        session.add(
            Character(
                source_id=99,
                name="Messy",
                continuity="MCU",
                is_mcu=True,
                played_by_raw=" Ann Lee ,, Bo ",
            )
        )
    with session_factory() as session:
        names = actor_names(actors(session))
    assert {"Ann Lee", "Bo"} <= set(names)
    assert "" not in names


def test_an_actor_row_has_their_characters_and_title_count(catalog_session: Session) -> None:
    rows = {row.name: row for row in actors(catalog_session).items}
    casey = rows["Casey Morrow"]
    assert character_ids(casey.characters) == [MAYOR, MIRA_OLD]  # MCU first
    assert casey.title_count == 3  # Copper Falcon (1998) and both Quiet Town seasons
    jordan = rows["Jordan Vance"]
    assert jordan.title_count == 1
    assert not jordan.characters[0].summary.recast
    rowan = rows["Rowan Pike"]
    assert rowan.characters[0].summary.recast
    assert rowan.title_count == 3


def test_actor_search_and_paging(catalog_session: Session) -> None:
    assert actor_names(actors(catalog_session, search="MORROW")) == ["Casey Morrow"]
    page = actors(catalog_session, offset=3, limit=2)
    assert actor_names(page) == ["Rowan Pike", "Sam Unlisted"]
    assert page.total == 5


def test_a_variant_says_which_universe_it_comes_from(
    session_factory: sessionmaker[Session],
) -> None:
    # MCUAPI keeps a character's variants (another universe's Mira, say) as characters of
    # their own, with the same name; only the universe tells them apart.
    seed_catalog(session_factory)
    with session_factory.begin() as session:
        for source_id, universe in [(98, "Earth-838"), (99, None)]:
            session.add(
                Character(
                    source_id=source_id,
                    name="Mira Vale",
                    continuity="MCU",
                    is_mcu=True,
                    variant_of_id=MIRA_MCU,
                    multiverse_designation=universe,
                    played_by_raw="Rowan Pike",
                )
            )
    with session_factory() as session:
        mira = characters(session, search="mira").items
        rowan = actors(session, search="rowan").items[0]
    assert [row.variant for row in mira] == [None, "Earth-838", "Unknown"]
    assert [role.variant for role in rowan.characters] == [None, "Earth-838", "Unknown"]
