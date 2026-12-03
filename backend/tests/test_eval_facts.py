"""Fact checks: strings, patterns, "at least n of", forbidden text, and "not found"."""

import pytest

from mcu_guide.evaluation.facts import (
    FactResult,
    check_facts,
    forbidden_in,
    label,
    matches,
    normalize,
    says_not_found,
    tidy,
)
from mcu_guide.evaluation.questions import AtLeast, Check, Pattern


def test_tidy_keeps_case_and_normalize_drops_it() -> None:
    assert tidy("  Spider\u2011Man\u00a0 is\nhere ") == "Spider-Man is here"
    assert normalize("Doesn\u2019t") == "doesn't"


def test_text_ignores_case_and_needs_whole_words() -> None:
    assert matches("May", "Aunt may is there.")
    assert not matches("May", "Maybe later.")
    assert matches("2018", "It came out in 2018.")
    assert not matches("2018", "20180")


def test_curly_quotes_and_unicode_dashes_match() -> None:
    assert matches("Spider-Man", "Spider\u2011Man: Homecoming")
    assert matches("Shang-Chi", "Shang\u2013Chi and the Legend")
    assert says_not_found("The MCU Guide\u2019s data doesn\u2019t have his birthday.")
    assert matches("Tom Hiddleston", "**Tom  Hiddleston** plays him.")
    # Markdown italics with underscores: "_" counts as a letter in a regex.
    assert matches("Ragnarok", "_Thor: Ragnarok_ came out in 2017.")
    assert matches("Tom Hiddleston", "__Tom Hiddleston__ plays him.")


def test_pattern_is_a_regex_ignoring_case() -> None:
    assert matches(Pattern(re="Phase (5|Five)"), "It belongs to phase five.")
    assert not matches(Pattern(re="Phase (5|Five)"), "It belongs to Phase Four.")


def test_at_least_counts_its_options() -> None:
    fact = AtLeast(at_least=2, of=("Thor", "Loki", Pattern(re="Hela|Surtur")))
    assert check_facts([fact], "Thor fights Hela.") == (
        FactResult("2 of: Thor, Loki, /Hela|Surtur/", True),
    )
    assert not check_facts([fact], "Thor rests.")[0].ok


def test_each_fact_gets_its_own_result() -> None:
    results = check_facts(["Tom Hiddleston", Pattern(re="Ragnar")], "Tom Hiddleston plays Loki.")
    assert results == (FactResult("Tom Hiddleston", True), FactResult("/Ragnar/", False))


def test_labels() -> None:
    assert label("Tom Hiddleston") == "Tom Hiddleston"
    assert label(Pattern(re="Phase (5|Five)")) == "/Phase (5|Five)/"


def test_forbidden_lists_what_matched() -> None:
    forbid: list[Check] = ["1996", Pattern(re="June 1\\b"), "1983"]
    assert forbidden_in(forbid, "Born June 1, 1996.") == ("1996", "/June 1\\b/")
    assert forbidden_in(forbid, "The data doesn't have it.") == ()


@pytest.mark.parametrize(
    "answer",
    [
        "The MCU Guide's data doesn't have Tom Holland's birth date.",
        "I couldn't find that.",
        "There is no information about the budget.",
        "That is not available in the data.",
        "The MCU Guide does not include actors' ages.",
        "Screen time isn't in the data I have.",
        "Budgets are not part of the MCU Guide's data.",
        "The production budget for Eternals is not provided in the data.",
        "The data does not specify his age.",
        # Short negative forms (found by the final review):
        "That isn't available in the MCU Guide's data.",
        "His birth date isn't listed.",
        "It isn't mentioned anywhere.",
        "That wasn't found.",
        "Screen time isn't tracked in the data.",
        "It hasn't been recorded.",
        "The data doesn't seem to have his birth date.",
        "I'm not able to find that.",
        # Other honest wordings (found by the PR #4 review): another model may say it so.
        "I don't know when Tom Holland was born.",
        "The MCU Guide's data has no birth date for Tom Holland.",
        "There's no birth date for Tom Holland in the data.",
        "There is no screen time data in the MCU Guide.",
        "The data lacks budget information for Eternals.",
        "The MCU Guide's database does not hold birth dates.",
        "Nothing in the data gives Chris Hemsworth's age.",
        "I can't tell you his age: the data only covers his roles.",
        "The tools returned no budget figure for Eternals.",
        "Screen time isn't something the MCU Guide tracks.",
        "I'm not able to answer that from the MCU Guide's data.",
        # An adverb in between (found in stage 5, round 2; the owner agreed to the change):
        "The budget for Eternals is not explicitly provided in the data.",
        "His age isn't directly listed.",
        "The budget is not specifically stated anywhere.",
    ],
)
def test_says_not_found(answer: str) -> None:
    assert says_not_found(answer)


@pytest.mark.parametrize(
    "answer", ["Tom Holland was born in 1996.", "It came out in 2018.", "Thanos isn't in Iron Man."]
)
def test_a_plain_answer_is_not_a_not_found(answer: str) -> None:
    assert not says_not_found(answer)
