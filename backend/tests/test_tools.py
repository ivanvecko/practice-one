"""The agent's six tools, run against the invented catalog (no Ollama)."""

import json
from datetime import date
from typing import Any

import pytest
from sqlalchemy.orm import Session

from mcu_guide.agent.events import Source
from mcu_guide.agent.tools import TOOL_DEFINITIONS, Toolbox, to_json
from tests.fakes.catalog import FALCON_ARTICLE_URL
from tests.fakes.embedder import FakeEmbedder

QUESTION = "How does Mira escape?"
# Every dated title in the catalog is out by then; only the undated one isn't.
TODAY = date(2026, 12, 2)


@pytest.fixture
def toolbox(catalog_session: Session) -> Toolbox:
    embedder = FakeEmbedder(dimensions=3, query_vectors={QUESTION: [0.0, 1.0, 0.0]})
    return Toolbox(catalog_session, embedder, TODAY)


def toolbox_on(session: Session, today: date) -> Toolbox:
    """A toolbox for which `today` is the given day."""
    return Toolbox(session, FakeEmbedder(dimensions=3), today)


def run(toolbox: Toolbox, name: str, **arguments: Any) -> Any:
    """Runs a tool that must succeed, and returns its JSON content as Python data."""
    result = toolbox.run(name, arguments)
    assert result.ok, result.content
    return json.loads(result.content)


def string_titles(value: Any) -> list[str]:
    """Every "title" key whose value is a string (pydantic's schema labels)."""
    if isinstance(value, dict):
        own = [value["title"]] if isinstance(value.get("title"), str) else []
        return own + [t for item in value.values() for t in string_titles(item)]
    if isinstance(value, list):
        return [t for item in value for t in string_titles(item)]
    return []


# --- Definitions -----------------------------------------------------------------------


def test_get_title_definition_is_exactly_what_the_model_sees() -> None:
    assert TOOL_DEFINITIONS[1] == {
        "type": "function",
        "function": {
            "name": "get_title",
            "description": "Details of one movie or TV-show season: release date, phase, "
            "director, box office, continuity, overview and post-credit scenes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": 'A title ref from search, such as "title:movie:1", '
                        "or the exact title.",
                    }
                },
                "required": ["title"],
            },
        },
    }


def test_definitions_have_six_tools_and_describe_every_parameter() -> None:
    names = [definition["function"]["name"] for definition in TOOL_DEFINITIONS]
    assert names == [
        "search",
        "get_title",
        "get_cast",
        "get_appearances",
        "get_watch_order",
        "search_plots",
    ]
    assert string_titles(TOOL_DEFINITIONS) == []
    for definition in TOOL_DEFINITIONS:
        for name, schema in definition["function"]["parameters"]["properties"].items():
            assert schema.get("description"), name
            # Ollama's Python library drops "default" keys before sending, so the
            # definitions leave them out too and stay exactly what the model sees.
            assert "default" not in schema, name


def test_to_json_is_compact_and_drops_none_but_keeps_empty_lists() -> None:
    assert to_json({"a": None, "b": [], "c": {"d": None, "e": "é"}}) == '{"b":[],"c":{"e":"é"}}'


# --- The tools -------------------------------------------------------------------------


def test_search_returns_refs_labels_and_played_by(toolbox: Toolbox) -> None:
    result = toolbox.run("search", {"query": "mira vale", "kind": "character"})
    # Both are named exactly "Mira Vale", so both are the best match and both are sources.
    assert result.sources == (
        Source("character:1", "Mira Vale, alias Copper Falcon (MCU character)"),
        Source("character:2", "Mira Vale, alias Copper Falcon (Old Falcon Trilogy character)"),
    )
    assert json.loads(result.content)["matches"] == [
        {
            "ref": "character:1",
            "label": "Mira Vale, alias Copper Falcon (MCU character)",
            "played_by": ["Rowan Pike", "Ellis Thorne"],
            # The prompt's recast rule keys on this flag, and search alone can answer
            # "who played X?", so search carries it too.
            "recast": True,
        },
        {
            "ref": "character:2",
            "label": "Mira Vale, alias Copper Falcon (Old Falcon Trilogy character)",
            "played_by": ["Casey Morrow"],
        },
    ]
    assert result.summary.startswith("2 matches: Mira Vale, alias Copper Falcon (MCU character)")


def test_search_names_only_its_best_matches_as_sources(toolbox: Toolbox) -> None:
    # An answer can come from search alone, so its best match is a source. "Copper Falcon
    # Returns" also contains the words, but it is a weaker match, so it isn't a source.
    result = toolbox.run("search", {"query": "Copper Falcon", "kind": "title"})
    labels = [match["label"] for match in json.loads(result.content)["matches"]]
    assert "Copper Falcon Returns (2010 movie, MCU)" in labels
    assert result.sources == (
        Source("title:movie:1", "Copper Falcon (2008 movie, MCU)"),
        Source("title:movie:3", "Copper Falcon (1998 movie, Old Falcon Trilogy)"),
    )


def test_search_names_a_typo_match_but_not_a_different_name_as_a_source(toolbox: Toolbox) -> None:
    # "Rowan Pyke" is a typo of "Rowan Pike" (score 0.64): the answer is about her.
    typo = toolbox.run("search", {"query": "Rowan Pyke", "kind": "actor"})
    assert typo.sources == (Source("actor:1", "Rowan Pike (actor)"),)
    # "Ellis Stone" is someone else who isn't in the data. "Ellis Thorne" (score 0.50) is
    # still offered as a candidate, but an answer about Ellis Stone isn't based on her.
    other = toolbox.run("search", {"query": "Ellis Stone", "kind": "actor"})
    assert json.loads(other.content)["matches"] == [
        {"ref": "actor:2", "label": "Ellis Thorne (actor)"}
    ]
    assert other.sources == ()


def test_search_without_matches_says_so(toolbox: Toolbox) -> None:
    result = toolbox.run("search", {"query": "zebra"})
    assert (json.loads(result.content), result.summary) == ({"matches": []}, "no matches")


def test_get_title_returns_details_scenes_and_its_source(toolbox: Toolbox) -> None:
    result = toolbox.run("get_title", {"title": "title:movie:1"})
    data = json.loads(result.content)
    assert data == {
        "ref": "title:movie:1",
        "label": "Copper Falcon (2008 movie, MCU)",
        "release_date": "2008-05-02",
        "phase": 1,
        "saga": "Infinity Saga",
        "directed_by": "Dana Example",
        "box_office_usd": 585000000,
        "duration_minutes": 126,
        "overview": "Mira Vale builds a flying suit.",
        "post_credit_scenes": [
            {
                "description": "A stranger waits in the hangar.",
                "teases": {
                    "ref": "title:movie:2",
                    "label": "Copper Falcon Returns (2010 movie, MCU)",
                },
            },
            {"description": "Mira eats a sandwich.", "stinger": True},
        ],
    }
    assert result.sources == (Source("title:movie:1", "Copper Falcon (2008 movie, MCU)"),)
    assert result.summary == "Copper Falcon (2008 movie, MCU)"


def test_get_title_of_a_season_has_season_episodes_and_last_aired(toolbox: Toolbox) -> None:
    data = run(toolbox, "get_title", title="title:show:1")
    assert (data["season"], data["episodes"], data["last_aired_date"]) == (1, 9, "2021-03-05")
    assert data["post_credit_scenes"] == []


def test_get_cast_accepts_exact_name(toolbox: Toolbox) -> None:  # Review Focus 1
    result = toolbox.run("get_cast", {"title": "Copper Falcon Returns"})
    data = json.loads(result.content)
    assert data["title"] == {
        "ref": "title:movie:2",
        "label": "Copper Falcon Returns (2010 movie, MCU)",
    }
    assert data["cast"] == [
        {
            "ref": "character:1",
            "name": "Mira Vale",
            "alias": "Copper Falcon",
            "role": "main",
            "played_by": ["Rowan Pike", "Ellis Thorne"],
            "recast": True,
        }
    ]
    assert result.summary == "Copper Falcon Returns (2010 movie, MCU): 1 character"
    assert result.sources == (Source("title:movie:2", "Copper Falcon Returns (2010 movie, MCU)"),)


def test_ambiguous_name_is_an_error_result_with_candidates(toolbox: Toolbox) -> None:  # RF 1
    result = toolbox.run("get_cast", {"title": "Quiet Town"})
    assert not result.ok
    error = json.loads(result.content)["error"]
    assert "title:show:1 Quiet Town season 1 (2021 show, MCU)" in error
    assert result.summary.startswith("error: 'Quiet Town' matches several titles")
    assert result.sources == ()


def test_get_appearances_for_a_character_with_recast_note(toolbox: Toolbox) -> None:
    result = toolbox.run("get_appearances", {"who": "character:1"})
    data = json.loads(result.content)
    assert data["character"] == {
        "ref": "character:1",
        "label": "Mira Vale, alias Copper Falcon (MCU character)",
        "played_by": ["Rowan Pike", "Ellis Thorne"],
        "recast": True,
    }
    assert data["titles"] == [
        {
            "ref": "title:movie:1",
            "label": "Copper Falcon (2008 movie, MCU)",
            "role": "main",
            "release_date": "2008-05-02",
        },
        {
            "ref": "title:movie:2",
            "label": "Copper Falcon Returns (2010 movie, MCU)",
            "role": "main",
            "release_date": "2010-05-07",
        },
        {
            "ref": "title:show:1",
            "label": "Quiet Town season 1 (2021 show, MCU)",
            "role": "cameo",
            "release_date": "2021-01-15",
        },
    ]
    assert data["note"].startswith("Several actors played this character")
    assert result.summary == "Mira Vale, alias Copper Falcon (MCU character): 3 titles"


def test_get_appearances_for_an_actor_names_the_other_actors(toolbox: Toolbox) -> None:
    result = toolbox.run("get_appearances", {"who": "Ellis Thorne"})
    data = json.loads(result.content)
    assert data["actor"] == {"ref": "actor:2", "label": "Ellis Thorne (actor)"}
    [mira] = data["characters"]
    assert mira["also_played_by"] == ["Rowan Pike"] and len(mira["titles"]) == 3
    assert "note" in data
    assert result.sources == (Source("actor:2", "Ellis Thorne (actor)"),)
    assert result.summary == "Ellis Thorne (actor): 1 character, 3 titles"


def test_actor_without_recasts_gets_no_note(toolbox: Toolbox) -> None:
    data = run(toolbox, "get_appearances", who="Jordan Vance")
    assert "note" not in data and "also_played_by" not in data["characters"][0]


def test_get_watch_order_story_with_not_placed(toolbox: Toolbox) -> None:
    result = toolbox.run("get_watch_order", {"order": "story"})
    data = json.loads(result.content)
    assert (data["continuity"], data["order"], data["total"], data["from"], data["to"]) == (
        "MCU",
        "story",
        4,
        1,
        4,
    )
    assert data["titles"][0] == {
        "n": 1,
        "ref": "title:movie:2",
        "label": "Copper Falcon Returns (2010 movie, MCU)",
    }
    assert data["not_placed"] == [
        {"ref": "title:movie:4", "label": "Night Market (undated movie, MCU)", "upcoming": True}
    ]
    assert result.summary == "MCU in story order: titles 1–4 of 4"
    assert result.sources == (Source("continuity:MCU", "MCU titles in story order"),)
    assert "earlier" not in data and "later" not in data  # the whole list fits


def test_get_watch_order_says_how_to_see_later_titles(
    toolbox: Toolbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mcu_guide.agent.tools.WATCH_LIMIT", 2)
    data = run(toolbox, "get_watch_order")
    assert [t["n"] for t in data["titles"]] == [1, 2]
    assert data["later"] == {
        "titles": data["total"] - 2,
        "next_call": {"continuity": "MCU", "order": "release", "after": data["titles"][-1]["ref"]},
    }
    assert "earlier" not in data


def test_get_watch_order_says_how_to_see_earlier_titles(  # Review Focus 4
    toolbox: Toolbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    fourth = run(toolbox, "get_watch_order", order="story")["titles"][3]["ref"]
    monkeypatch.setattr("mcu_guide.agent.tools.WATCH_LIMIT", 2)
    data = run(toolbox, "get_watch_order", order="story", before=fourth)
    assert [t["n"] for t in data["titles"]] == [2, 3]
    assert data["earlier"] == {
        "titles": 1,
        "next_call": {"continuity": "MCU", "order": "story", "before": data["titles"][0]["ref"]},
    }


def test_get_watch_order_before_a_title_offers_nothing_after_the_window(
    toolbox: Toolbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Everything after the window is the asked-for title and later ones: outside the
    # question, so no "later" hint (found by the PR #5 review).
    fourth = run(toolbox, "get_watch_order", order="story")["titles"][3]["ref"]
    monkeypatch.setattr("mcu_guide.agent.tools.WATCH_LIMIT", 2)
    data = run(toolbox, "get_watch_order", order="story", before=fourth)
    assert [t["n"] for t in data["titles"]] == [2, 3]
    assert "later" not in data


def test_get_watch_order_after_a_title_offers_nothing_before_the_window(
    toolbox: Toolbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = run(toolbox, "get_watch_order")["titles"][0]["ref"]
    monkeypatch.setattr("mcu_guide.agent.tools.WATCH_LIMIT", 2)
    data = run(toolbox, "get_watch_order", after=first)
    assert [t["n"] for t in data["titles"]] == [2, 3]
    assert "earlier" not in data
    assert data["later"]["titles"] == 2


def test_get_watch_order_pages_between_two_titles_without_passing_the_second(
    toolbox: Toolbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    refs = [t["ref"] for t in run(toolbox, "get_watch_order")["titles"]]  # 5 in release order
    monkeypatch.setattr("mcu_guide.agent.tools.WATCH_LIMIT", 2)
    data = run(toolbox, "get_watch_order", after=refs[0], before=refs[4])
    assert [t["ref"] for t in data["titles"]] == refs[1:3]
    assert "earlier" not in data
    assert data["later"] == {
        "titles": 1,
        "next_call": {"continuity": "MCU", "order": "release", "after": refs[2], "before": refs[4]},
    }
    rest = run(toolbox, "get_watch_order", **data["later"]["next_call"])
    assert [t["ref"] for t in rest["titles"]] == [refs[3]]
    assert "earlier" not in rest and "later" not in rest


def test_watch_order_definition_explains_paging() -> None:
    [definition] = [
        d["function"] for d in TOOL_DEFINITIONS if d["function"]["name"] == "get_watch_order"
    ]
    assert "next_call" in definition["description"]
    parameters = definition["parameters"]["properties"]
    assert "starting with the very next title" in parameters["after"]["description"]
    assert "ending with the title right before it" in parameters["before"]["description"]


def test_get_watch_order_after_a_title_and_in_release_order(toolbox: Toolbox) -> None:
    data = run(toolbox, "get_watch_order", continuity="mcu", after="Copper Falcon Returns")
    assert [t["n"] for t in data["titles"]] == [3, 4, 5] and "not_placed" not in data


def test_get_appearances_gives_release_dates_and_marks_titles_not_out_yet(
    catalog_session: Session,
) -> None:
    # On 2022-01-01, season 2 (2023-10-06) is still to come. A year alone in the label
    # can't tell the model that when the release is later in the current year.
    data = run(toolbox_on(catalog_session, date(2022, 1, 1)), "get_appearances", who="character:3")
    assert data["titles"] == [
        {
            "ref": "title:show:1",
            "label": "Quiet Town season 1 (2021 show, MCU)",
            "role": "supporting",
            "release_date": "2021-01-15",
        },
        {
            "ref": "title:show:2",
            "label": "Quiet Town season 2 (2023 show, MCU)",
            "role": "main",
            "release_date": "2023-10-06",
            "upcoming": True,
        },
    ]


def test_get_watch_order_marks_titles_not_out_yet(catalog_session: Session) -> None:
    # Undated titles are announced ones (MCUAPI dates every released title), so they
    # haven't come out either.
    toolbox = toolbox_on(catalog_session, date(2022, 1, 1))
    release = run(toolbox, "get_watch_order", order="release")
    assert [(t["n"], t.get("upcoming")) for t in release["titles"]] == [
        (1, None),
        (2, None),
        (3, None),
        (4, True),  # Quiet Town season 2, 2023-10-06
        (5, True),  # Night Market, undated
    ]
    story = run(toolbox, "get_watch_order", order="story")
    assert story["not_placed"] == [
        {"ref": "title:movie:4", "label": "Night Market (undated movie, MCU)", "upcoming": True}
    ]


def test_get_title_marks_a_title_not_out_yet(catalog_session: Session) -> None:
    toolbox = toolbox_on(catalog_session, date(2023, 10, 5))
    assert run(toolbox, "get_title", title="title:show:2")["upcoming"] is True
    on_the_day = toolbox_on(catalog_session, date(2023, 10, 6))
    assert "upcoming" not in run(on_the_day, "get_title", title="title:show:2")


def test_get_watch_order_unknown_continuity_lists_known_ones(toolbox: Toolbox) -> None:
    result = toolbox.run("get_watch_order", {"continuity": "Marvel Cinematic Universe"})
    assert not result.ok and "Known continuities: MCU, Old Falcon Trilogy." in result.content


def test_search_plots_returns_passages_and_wiki_sources(toolbox: Toolbox) -> None:
    result = toolbox.run("search_plots", {"question": QUESTION})
    passages = json.loads(result.content)["passages"]
    assert passages[0] == {
        "ref": "wiki:2",
        "article": "Copper Falcon (2008 film)",
        "section": "Plot",
        "titles": ["title:movie:1"],
        "text": "Mira Vale escapes the cave in a copper suit.",
    }
    assert result.sources[0] == Source(
        "wiki:2", "Wikipedia: Copper Falcon (2008 film) — Plot", FALCON_ARTICLE_URL
    )
    assert result.summary.startswith("3 passages, best: Copper Falcon (2008 film) — Plot (1.00)")


def test_search_plots_names_titles_without_plot_text(toolbox: Toolbox) -> None:
    data = run(toolbox, "search_plots", question=QUESTION, titles=["title:movie:2"])
    assert data == {
        "passages": [],
        "no_plot_text_for": ["Copper Falcon Returns (2010 movie, MCU)"],
    }


def test_search_plots_when_nothing_is_embedded_says_run_make_embed(
    catalog_session: Session,
) -> None:
    toolbox = Toolbox(catalog_session, FakeEmbedder(model="unused-embed", dimensions=3), TODAY)
    result = toolbox.run("search_plots", {"question": QUESTION})
    assert not result.ok
    assert (
        "No plot text has been embedded with unused-embed yet. Run `make embed`."
        in (json.loads(result.content)["error"])
    )


def test_embedder_failure_is_an_error_result(catalog_session: Session) -> None:
    toolbox = Toolbox(catalog_session, FakeEmbedder(dimensions=3, fail=True), TODAY)
    result = toolbox.run("search_plots", {"question": QUESTION})
    assert not result.ok and "Ollama is not reachable" in result.content


# --- Bad calls from the model (Review Focus 2) ------------------------------------------


def test_unknown_tool_is_an_error_result(toolbox: Toolbox) -> None:
    result = toolbox.run("get_titel", {})
    assert not result.ok
    assert json.loads(result.content)["error"].startswith("Unknown tool 'get_titel'.")


def test_missing_argument_is_an_error_result(toolbox: Toolbox) -> None:
    result = toolbox.run("get_title", {})
    assert not result.ok
    assert "Invalid arguments for get_title: title: Field required" in result.content


def test_wrongly_typed_argument_is_an_error_result(toolbox: Toolbox) -> None:
    result = toolbox.run("get_watch_order", {"order": "alphabetical"})
    assert not result.ok and "Invalid arguments for get_watch_order: order:" in result.content


def test_null_and_empty_optional_arguments_use_defaults(toolbox: Toolbox) -> None:
    assert toolbox.run("search", {"query": "Night Market", "kind": None}).ok
    data = run(toolbox, "get_watch_order", after="", order="story", extra="ignored")
    assert data["continuity"] == "MCU"


def test_single_string_is_accepted_for_a_list(toolbox: Toolbox) -> None:
    data = run(toolbox, "search_plots", question=QUESTION, titles="title:show:1")
    assert [p["ref"] for p in data["passages"]] == ["wiki:3"]
