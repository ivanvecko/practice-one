"""Splitting a TextExtracts plain-text article into sections, and keeping the story ones.

All article text here is invented.
"""

from mcu_guide.wiki.sections import LEAD_SECTION, Section, split_sections, story_sections

ARTICLE = """Copper Falcon is an invented 2008 film.
It stars nobody real.

== Plot ==
A pilot builds a copper suit.

== Cast ==
Actor A as the pilot.

== Production ==

=== Filming ===
Shot in a field.

=== Music ===
A brass score.

== Episodes ==


== References ==
"""


def test_split_sections_puts_lead_first_as_introduction() -> None:
    sections = split_sections(
        "Lead line one.\nLead line two.\n\n== Plot ==\nA plot.\n\n== References ==\n"
    )
    assert [s.name for s in sections] == ["Introduction", "Plot", "References"]
    assert sections[0] == Section(LEAD_SECTION, "Lead line one.\nLead line two.")
    assert sections[1] == Section("Plot", "A plot.")
    assert sections[2] == Section("References", "")


def test_split_sections_without_lead_starts_with_first_heading() -> None:
    assert [s.name for s in split_sections("== Plot ==\nA plot.")] == ["Plot"]


def test_split_sections_folds_subsections_into_their_section() -> None:
    production = next(s for s in split_sections(ARTICLE) if s.name == "Production")
    assert production.text == "Shot in a field.\n\nA brass score."


def test_story_sections_keeps_lead_and_story_sections_only() -> None:
    kept = story_sections(split_sections(ARTICLE))
    # Episodes is kept even though TextExtracts left it empty: the run fills it from HTML.
    assert kept == [
        Section("Introduction", "Copper Falcon is an invented 2008 film.\nIt stars nobody real."),
        Section("Plot", "A pilot builds a copper suit."),
        Section("Episodes", ""),
    ]


def test_story_sections_matches_headings_case_insensitively() -> None:
    kept = story_sections(split_sections("== PLOT ==\nLoud plot.\n== premise ==\nQuiet premise."))
    assert [s.name for s in kept] == ["PLOT", "premise"]
