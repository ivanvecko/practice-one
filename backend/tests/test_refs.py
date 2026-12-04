"""Source refs: the stable ids every tool result carries ("title:movie:1")."""

from mcu_guide.db.models import TitleKind
from mcu_guide.services.refs import (
    ActorRef,
    CharacterRef,
    ChunkRef,
    Ref,
    TitleRef,
    continuity_ref,
    find_refs,
    format_ref,
    parse_ref,
)


def test_find_refs_lists_every_ref_in_a_text() -> None:
    text = '{"ref":"title:movie:12","x":["character:3"]} wiki:5 and title:show:1'
    assert find_refs(text) == {"title:movie:12", "character:3", "wiki:5", "title:show:1"}
    assert "title:movie:1" not in find_refs("title:movie:12")
    assert find_refs("Iron Man, actor:, title:film:2") == frozenset()


def test_format_and_parse_round_trip() -> None:
    refs: list[Ref] = [TitleRef(TitleKind.SHOW, 2), CharacterRef(3), ActorRef(4), ChunkRef(5)]
    for ref in refs:
        assert parse_ref(format_ref(ref)) == ref
    assert format_ref(TitleRef(TitleKind.MOVIE, 1)) == "title:movie:1"
    assert format_ref(ChunkRef(5)) == "wiki:5"


def test_parse_ref_tolerates_brackets_quotes_and_spaces() -> None:
    assert parse_ref(' ["title:movie:1"] ') == TitleRef(TitleKind.MOVIE, 1)
    assert parse_ref("'actor:4'") == ActorRef(4)


def test_parse_ref_returns_none_for_names_and_malformed_refs() -> None:
    for text in ["Iron Man", "title:film:1", "title:movie:x", "actor:", "wiki:1:2", ""]:
        assert parse_ref(text) is None


def test_continuity_ref_names_the_continuity() -> None:
    assert continuity_ref("MCU") == "continuity:MCU"
