"""Name search and "a ref or an exact name" lookup, against the invented catalog."""

import pytest
from sqlalchemy.orm import Session

from mcu_guide.db.models import Character, Title, TitleKind
from mcu_guide.services.lookup import (
    EntityType,
    QueryError,
    resolve_character_or_actor,
    resolve_title,
    search_names,
)
from mcu_guide.services.summaries import ActorSummary, CharacterSummary
from tests.fakes.catalog import (
    ELLIS_THORNE,
    FALCON_1998,
    FALCON_RETURNS,
    MAYOR,
    QUIET_TOWN_S1,
    QUIET_TOWN_S2,
)


def test_search_tolerates_typos_and_finds_aliases(catalog_session: Session) -> None:
    labels = [match.item.label for match in search_names(catalog_session, "coper falcon")]
    assert labels[0] == "Copper Falcon (2008 movie, MCU)"  # ties with the alias; "C" before "M"
    assert {
        "Copper Falcon (1998 movie, Old Falcon Trilogy)",
        "Mira Vale, alias Copper Falcon (MCU character)",
    } <= set(labels)


def test_search_can_be_limited_to_one_type(catalog_session: Session) -> None:
    matches = search_names(catalog_session, "casey morow", [EntityType.ACTOR])
    assert [type(match.item) for match in matches] == [ActorSummary]
    assert matches[0].item.label == "Casey Morrow (actor)"


def test_search_drops_weak_matches(catalog_session: Session) -> None:
    assert search_names(catalog_session, "zebra") == []


def test_search_ranks_exact_names_before_longer_ones(catalog_session: Session) -> None:
    # "Copper Falcon" and "Copper Falcon Returns" both have word_similarity 1.0.
    matches = search_names(catalog_session, "Copper Falcon", [EntityType.TITLE])
    assert [match.item.name for match in matches][-1] == "Copper Falcon Returns"
    assert len(matches) == 3


def test_search_respects_the_limit(catalog_session: Session) -> None:
    assert len(search_names(catalog_session, "Copper Falcon", limit=2)) == 2


def test_resolve_title_by_exact_name_and_by_ref(catalog_session: Session) -> None:  # Review Focus 1
    assert resolve_title(catalog_session, "copper falcon returns").id == FALCON_RETURNS
    assert resolve_title(catalog_session, "title:show:2").id == QUIET_TOWN_S2


def test_resolve_title_lists_candidates_when_ambiguous(catalog_session: Session) -> None:  # RF 1
    with pytest.raises(QueryError) as error:
        resolve_title(catalog_session, "Quiet Town")
    message = str(error.value)
    assert message.startswith("'Quiet Town' matches several titles. Call again with one of")
    assert "title:show:1 Quiet Town season 1 (2021 show, MCU)" in message
    assert "title:show:2 Quiet Town season 2 (2023 show, MCU)" in message


def test_ambiguous_title_lists_mcu_candidates_first(catalog_session: Session) -> None:
    # The 1998 film is older, but the MCU one comes first: a small model tends to take the
    # first candidate, and the prompt says to prefer the MCU.
    with pytest.raises(QueryError) as error:
        resolve_title(catalog_session, "Copper Falcon")
    assert str(error.value).endswith(
        "title:movie:1 Copper Falcon (2008 movie, MCU); "
        "title:movie:3 Copper Falcon (1998 movie, Old Falcon Trilogy)"
    )


def test_resolve_title_suggests_closest_when_no_exact_name(catalog_session: Session) -> None:
    with pytest.raises(QueryError) as error:
        resolve_title(catalog_session, "Coper Falcon Returns")
    message = str(error.value)
    assert message.startswith("Nothing is named exactly 'Coper Falcon Returns'. Closest matches:")
    assert "title:movie:2 Copper Falcon Returns (2010 movie, MCU)" in message
    assert message.endswith("Call again with one of these refs.")


def test_resolve_title_with_nothing_close_says_try_search(catalog_session: Session) -> None:
    with pytest.raises(QueryError, match="Nothing matches 'zebra'. Try the search tool"):
        resolve_title(catalog_session, "zebra")


def test_resolve_title_rejects_missing_and_wrong_type_refs(catalog_session: Session) -> None:
    with pytest.raises(QueryError, match="Nothing has the ref 'title:movie:99'."):
        resolve_title(catalog_session, "title:movie:99")
    with pytest.raises(QueryError, match="'actor:1' is not a title ref."):
        resolve_title(catalog_session, "actor:1")


def test_resolve_character_or_actor_by_actor_name_and_character_name(
    catalog_session: Session,
) -> None:
    actor = resolve_character_or_actor(catalog_session, "Ellis Thorne")
    assert isinstance(actor, ActorSummary) and actor.id == ELLIS_THORNE
    character = resolve_character_or_actor(catalog_session, "town mayor")
    assert isinstance(character, CharacterSummary) and character.id == MAYOR
    assert resolve_character_or_actor(catalog_session, "character:3").id == MAYOR


def test_resolve_character_by_alias_is_ambiguous_across_continuities(
    catalog_session: Session,
) -> None:
    with pytest.raises(QueryError) as error:
        resolve_character_or_actor(catalog_session, "Copper Falcon")
    message = str(error.value)
    assert "character:1 Mira Vale, alias Copper Falcon (MCU character)" in message
    assert "character:2 Mira Vale, alias Copper Falcon (Old Falcon Trilogy character)" in message


# "Sam Unlisted" is named in the Town Mayor's `played_by` but has no actor record, like
# 58 real actors (Idris Elba, Michael Rooker, ...). The characters they played are how
# the agent finds them.


def test_search_finds_an_actor_without_a_record_through_their_character(
    catalog_session: Session,
) -> None:
    matches = search_names(catalog_session, "sam unlisted")
    assert [(match.item.label, match.score) for match in matches] == [
        ("Town Mayor (MCU character)", 1.0)
    ]
    # An actor search finds them too, with a typo.
    actor_search = search_names(catalog_session, "Sam Unlistd", [EntityType.ACTOR])
    assert [match.item.id for match in actor_search] == [MAYOR]


def test_a_character_found_through_two_of_its_actors_is_listed_once(
    catalog_session: Session,
) -> None:
    mayor = catalog_session.get_one(Character, MAYOR)
    mayor.played_by_raw = "Casey Morrow, Sam Unlisted, Sam Unlistedson"
    catalog_session.flush()
    matches = search_names(catalog_session, "Sam Unlisted", [EntityType.ACTOR])
    assert [match.item.id for match in matches] == [MAYOR]


def test_an_actor_with_a_record_is_not_also_found_through_their_characters(
    catalog_session: Session,
) -> None:
    matches = search_names(catalog_session, "Casey Morrow", [EntityType.ACTOR])
    assert [match.item.label for match in matches] == ["Casey Morrow (actor)"]


def test_resolve_actor_without_a_record_lists_the_characters_they_played(
    catalog_session: Session,
) -> None:
    with pytest.raises(QueryError) as error:
        resolve_character_or_actor(catalog_session, "sam unlisted")
    assert str(error.value) == (
        "'sam unlisted' has no actor record, but is named as an actor of: "
        "character:3 Town Mayor (MCU character). Call again with one of these character refs."
    )


def test_resolve_character_or_actor_rejects_a_title_ref(catalog_session: Session) -> None:
    with pytest.raises(QueryError, match="'title:movie:1' is not a character or actor ref."):
        resolve_character_or_actor(catalog_session, "title:movie:1")


def test_summaries_carry_actors_from_played_by_including_unlisted_ones(
    catalog_session: Session,
) -> None:
    mayor = resolve_character_or_actor(catalog_session, "character:3")
    assert isinstance(mayor, CharacterSummary)
    assert mayor.actors == ("Casey Morrow", "Sam Unlisted") and mayor.recast
    assert mayor.label == "Town Mayor (MCU character)"
    assert (
        resolve_title(catalog_session, "Night Market").label == "Night Market (undated movie, MCU)"
    )


# --- Names as the tools print them (final review, Important #1) ------------------------


def test_resolve_title_accepts_a_name_with_its_season(catalog_session: Session) -> None:
    assert resolve_title(catalog_session, "Quiet Town season 2").id == QUIET_TOWN_S2
    assert resolve_title(catalog_session, "quiet town SEASON 1").id == QUIET_TOWN_S1
    with pytest.raises(QueryError, match="Nothing is named exactly 'Quiet Town season 9'"):
        resolve_title(catalog_session, "Quiet Town season 9")


def test_resolve_title_accepts_a_label_copied_from_a_tool(catalog_session: Session) -> None:
    # The bare name "Copper Falcon" fits two movies; the label says which one.
    label = "Copper Falcon (1998 movie, Old Falcon Trilogy)"
    assert resolve_title(catalog_session, label).id == FALCON_1998
    assert resolve_title(catalog_session, "Quiet Town season 1 (2021 show, MCU)").id == (
        QUIET_TOWN_S1
    )


def test_ambiguous_exact_name_lists_every_match(catalog_session: Session) -> None:
    for season in range(3, 8):  # Quiet Town gets seasons 3 to 7
        catalog_session.add(
            Title(
                kind=TitleKind.SHOW,
                source_id=season,
                title="Quiet Town",
                season=season,
                continuity="MCU",
                is_mcu=True,
            )
        )
    catalog_session.flush()
    with pytest.raises(QueryError) as error:
        resolve_title(catalog_session, "Quiet Town")
    for season in range(1, 8):
        assert f"title:show:{season} Quiet Town season {season} (" in str(error.value)


def test_search_finds_a_season_by_name_and_number(catalog_session: Session) -> None:
    matches = search_names(catalog_session, "Quiet Town season 2", [EntityType.TITLE])
    assert matches[0].item.id == QUIET_TOWN_S2
    assert matches[0].score == 1.0
