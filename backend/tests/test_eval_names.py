"""The name index: which titles, characters and actors an answer names, and which of them
no tool returned."""

from sqlalchemy.orm import Session

from mcu_guide.db.models import Character
from mcu_guide.evaluation.names import (
    ORDINARY_WORDS,
    build_name_index,
    load_name_index,
    names_in,
    unsupported_names,
)


def test_index_has_titles_characters_aliases_and_actors(catalog_session: Session) -> None:
    index = load_name_index(catalog_session)
    text = "Rowan Pike played Mira Vale, the Copper Falcon, in Quiet Town; so did Sam Unlisted."
    assert names_in(text, index) == (
        "Rowan Pike",
        "Mira Vale",
        "Copper Falcon",
        "Quiet Town",
        "Sam Unlisted",
    )


def test_each_name_is_listed_once_in_order_of_first_mention() -> None:
    index = build_name_index(["Mira Vale", "Rowan Pike"])
    assert names_in("Mira Vale, Rowan Pike and Mira Vale again.", index) == (
        "Mira Vale",
        "Rowan Pike",
    )


def test_longer_name_wins() -> None:
    index = build_name_index(["Copper Falcon", "Copper Falcon Returns"])
    assert names_in("Copper Falcon Returns is better.", index) == ("Copper Falcon Returns",)
    assert names_in("Copper Falcon is older.", index) == ("Copper Falcon",)


def test_lowercase_words_short_names_and_ordinary_words_are_not_names() -> None:
    index = build_name_index(["Mira Vale", "Ego", "Speed"], ordinary_words=frozenset({"Speed"}))
    assert names_in("a mira vale moment; Ego; Speed matters.", index) == ()


def test_ordinary_words_start_empty() -> None:
    # Filled from evidence only: a word goes in when a run flags it for its ordinary meaning.
    assert frozenset() == ORDINARY_WORDS


def test_comma_separated_aliases_are_separate_names(catalog_session: Session) -> None:
    catalog_session.add(
        Character(
            source_id=99,
            name="Wing Rider",
            alias="Sky Hawk, Night Owl",
            continuity="MCU",
            is_mcu=True,
        )
    )
    catalog_session.flush()
    index = load_name_index(catalog_session)
    assert names_in("Sky Hawk is also Night Owl.", index) == ("Sky Hawk", "Night Owl")


def test_names_are_found_through_typography() -> None:
    index = build_name_index(["Spider-Man: Homecoming"])
    assert names_in("**Spider\u2011Man:  Homecoming**", index) == ("Spider-Man: Homecoming",)
    # Markdown italics with underscores: "_" counts as a letter in a regex.
    assert names_in("_Spider-Man: Homecoming_", index) == ("Spider-Man: Homecoming",)


def test_an_empty_index_finds_nothing() -> None:
    assert names_in("Mira Vale", build_name_index([])) == ()


def test_unsupported_names_are_the_ones_no_support_text_has() -> None:
    index = build_name_index(["Rowan Pike", "Ellis Thorne", "Mira Vale"])
    support = ['{"played_by":["ROWAN PIKE"]}', "Who played Mira Vale?"]
    answer = "Rowan Pike and Ellis Thorne played Mira Vale."
    assert unsupported_names(answer, support, index) == ("Ellis Thorne",)


def test_a_name_inside_a_longer_supported_name_is_not_support() -> None:
    # "Copper Falcon" in the support is not "Copper Falcon Returns".
    index = build_name_index(["Copper Falcon", "Copper Falcon Returns"])
    answer = "Copper Falcon Returns came out in 2010."
    assert unsupported_names(answer, ['{"label":"Copper Falcon"}'], index) == (
        "Copper Falcon Returns",
    )
