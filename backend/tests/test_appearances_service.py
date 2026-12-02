"""Where a character or an actor appears, against the invented catalog."""

from sqlalchemy.orm import Session

from mcu_guide.services.appearances import actor_appearances, character_appearances
from tests.fakes.catalog import (
    CASEY_MORROW,
    ELLIS_THORNE,
    FALCON_2008,
    FALCON_RETURNS,
    MAYOR,
    MIRA_MCU,
    QUIET_TOWN_S1,
    QUIET_TOWN_S2,
)


def test_character_appearances_in_release_order_with_roles(catalog_session: Session) -> None:
    result = character_appearances(catalog_session, MIRA_MCU)
    assert result.character.label == "Mira Vale, alias Copper Falcon (MCU character)"
    assert [(a.title.id, a.role_type) for a in result.titles] == [
        (FALCON_2008, "main"),
        (FALCON_RETURNS, "main"),
        (QUIET_TOWN_S1, "cameo"),
    ]


def test_seasons_of_one_show_come_in_season_order(catalog_session: Session) -> None:
    result = character_appearances(catalog_session, MAYOR)
    assert [a.title.id for a in result.titles] == [QUIET_TOWN_S1, QUIET_TOWN_S2]


def test_actor_appearances_cover_every_character_they_played(catalog_session: Session) -> None:
    result = actor_appearances(catalog_session, CASEY_MORROW)
    assert result.actor.label == "Casey Morrow (actor)"
    assert [(c.character.name, c.character.continuity) for c in result.characters] == [
        ("Mira Vale", "Old Falcon Trilogy"),
        ("Town Mayor", "MCU"),
    ]


def test_actor_of_a_recast_gets_all_titles_of_the_character(catalog_session: Session) -> None:
    result = actor_appearances(catalog_session, ELLIS_THORNE)
    [mira] = result.characters
    assert len(mira.titles) == 3 and mira.character.recast
