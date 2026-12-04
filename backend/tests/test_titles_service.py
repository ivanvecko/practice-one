"""Title details, cast and watch order, against the invented catalog."""

from datetime import date

import pytest
from sqlalchemy.orm import Session

from mcu_guide.services.lookup import QueryError
from mcu_guide.services.titles import (
    WatchOrder,
    continuity_names,
    find_continuity,
    title_cast,
    title_details,
    watch_order,
)
from tests.fakes.catalog import (
    FALCON_1998,
    FALCON_2008,
    FALCON_RETURNS,
    NIGHT_MARKET,
    QUIET_TOWN_S1,
    QUIET_TOWN_S2,
)


def test_title_details_include_scenes_with_teased_title(catalog_session: Session) -> None:
    details = title_details(catalog_session, FALCON_2008)
    assert (details.directed_by, details.box_office_usd, details.phase) == (
        "Dana Example",
        585000000,
        1,
    )
    assert (details.saga, details.duration_minutes) == ("Infinity Saga", 126)
    assert details.overview == "Mira Vale builds a flying suit."
    assert [(s.description, s.is_stinger, s.teases and s.teases.id) for s in details.scenes] == [
        ("A stranger waits in the hangar.", False, FALCON_RETURNS),
        ("Mira eats a sandwich.", True, None),
    ]


def test_show_details_have_season_episodes_and_last_aired(catalog_session: Session) -> None:
    details = title_details(catalog_session, QUIET_TOWN_S1)
    assert details.summary.label == "Quiet Town season 1 (2021 show, MCU)"
    assert (details.number_episodes, details.last_aired_date) == (9, date(2021, 3, 5))
    assert details.scenes == []


def test_cast_orders_by_role_and_keeps_every_actor_of_a_recast(catalog_session: Session) -> None:
    cast = title_cast(catalog_session, FALCON_2008)
    assert [(m.character.name, m.role_type) for m in cast] == [
        ("Mira Vale", "main"),
        ("Old Rival", "supporting"),
    ]
    assert cast[0].character.actors == ("Rowan Pike", "Ellis Thorne")
    assert cast[0].character.recast


def test_cast_puts_bigger_roles_first(catalog_session: Session) -> None:
    cast = title_cast(catalog_session, QUIET_TOWN_S1)
    assert [(m.character.name, m.role_type) for m in cast] == [
        ("Town Mayor", "supporting"),
        ("Mira Vale", "cameo"),
    ]


def test_cast_keeps_actors_without_a_people_row(catalog_session: Session) -> None:
    cast = title_cast(catalog_session, QUIET_TOWN_S2)
    assert [m.character.actors for m in cast] == [("Casey Morrow", "Sam Unlisted")]


def test_find_continuity_is_case_insensitive_and_lists_names_when_unknown(
    catalog_session: Session,
) -> None:
    assert continuity_names(catalog_session) == ["MCU", "Old Falcon Trilogy"]
    assert find_continuity(catalog_session, "old falcon trilogy") == "Old Falcon Trilogy"
    with pytest.raises(QueryError) as error:
        find_continuity(catalog_session, "Marvel Cinematic Universe")
    assert str(error.value) == (
        "There is no continuity named 'Marvel Cinematic Universe'. "
        "Known continuities: MCU, Old Falcon Trilogy."
    )


def test_release_order_puts_undated_titles_last(catalog_session: Session) -> None:
    result = watch_order(catalog_session, "MCU", WatchOrder.RELEASE)
    assert [t.id for t in result.items] == [
        FALCON_2008,
        FALCON_RETURNS,
        QUIET_TOWN_S1,
        QUIET_TOWN_S2,
        NIGHT_MARKET,
    ]
    assert (result.total, result.first, result.not_placed) == (5, 1, [])


def test_story_order_follows_timeline_and_lists_unplaced_titles_apart(
    catalog_session: Session,
) -> None:
    result = watch_order(catalog_session, "MCU", WatchOrder.STORY)
    assert [t.id for t in result.items] == [
        FALCON_RETURNS,
        FALCON_2008,
        QUIET_TOWN_S1,
        QUIET_TOWN_S2,
    ]
    assert [t.id for t in result.not_placed] == [NIGHT_MARKET]
    assert result.total == 4


def test_watch_order_window_after_before_and_between(catalog_session: Session) -> None:
    after = watch_order(
        catalog_session, "MCU", WatchOrder.RELEASE, after_id=FALCON_RETURNS, limit=2
    )
    assert ([t.id for t in after.items], after.first, after.total) == (
        [QUIET_TOWN_S1, QUIET_TOWN_S2],
        3,
        5,
    )
    before = watch_order(
        catalog_session, "MCU", WatchOrder.RELEASE, before_id=QUIET_TOWN_S2, limit=2
    )
    assert ([t.id for t in before.items], before.first) == ([FALCON_RETURNS, QUIET_TOWN_S1], 2)
    between = watch_order(
        catalog_session,
        "MCU",
        WatchOrder.RELEASE,
        after_id=FALCON_2008,
        before_id=QUIET_TOWN_S2,
    )
    assert ([t.id for t in between.items], between.first) == ([FALCON_RETURNS, QUIET_TOWN_S1], 2)


def test_watch_order_counts_the_titles_left_in_the_asked_range(catalog_session: Session) -> None:
    # Release order: FALCON_2008, FALCON_RETURNS, QUIET_TOWN_S1, QUIET_TOWN_S2, NIGHT_MARKET.
    # `earlier` and `later` count only titles inside after/before, not the whole list.
    def counts(after_id: int | None = None, before_id: int | None = None) -> tuple[int, int]:
        found = watch_order(
            catalog_session, "MCU", WatchOrder.RELEASE, after_id, before_id, limit=2
        )
        return found.earlier, found.later

    assert counts() == (0, 3)
    assert counts(after_id=FALCON_RETURNS) == (0, 1)
    assert counts(before_id=QUIET_TOWN_S2) == (1, 0)
    assert counts(after_id=FALCON_2008, before_id=NIGHT_MARKET) == (0, 1)
    assert counts(after_id=FALCON_RETURNS, before_id=QUIET_TOWN_S2) == (0, 0)


def test_watch_order_limit_keeps_the_first_items(catalog_session: Session) -> None:
    result = watch_order(catalog_session, "MCU", WatchOrder.RELEASE, limit=2)
    assert [t.id for t in result.items] == [FALCON_2008, FALCON_RETURNS]
    assert (result.first, result.total) == (1, 5)


def test_watch_order_rejects_a_title_from_another_continuity(catalog_session: Session) -> None:
    with pytest.raises(QueryError) as error:
        watch_order(catalog_session, "MCU", WatchOrder.RELEASE, after_id=FALCON_1998)
    assert str(error.value) == (
        "Copper Falcon (1998 movie, Old Falcon Trilogy) is not in the MCU release order list."
    )


def test_unplaced_title_is_not_in_the_story_order_list(catalog_session: Session) -> None:
    with pytest.raises(QueryError, match="is not in the MCU story order list"):
        watch_order(catalog_session, "MCU", WatchOrder.STORY, before_id=NIGHT_MARKET)
