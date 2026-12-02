"""Splits a Wikipedia article's plain text into sections, and keeps the story ones.

The text comes from Wikipedia's TextExtracts API with `explaintext`, where a heading is a
line like `== Plot ==` (a section) or `=== Filming ===` (a subsection). The lead, the part
before the first heading, has no heading at all.

These are pure functions: no network and no database.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

# Our name for the lead section, the summary at the top of every article.
LEAD_SECTION = "Introduction"

# The sections that tell the story. Production, Reception and the rest are left out on
# purpose: the agent's plot search should find story text, and those sections are several
# times longer than the plot. Stage 5's retrieval tuning may revisit this list.
STORY_SECTIONS: tuple[str, ...] = ("Plot", "Premise", "Synopsis", "Episodes")

# A heading line: 2 to 6 "=" signs, the heading text, and the same number of "=" signs.
HEADING = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$")


@dataclass(frozen=True)
class Section:
    name: str
    text: str


def split_sections(extract: str) -> list[Section]:
    """The lead (if it has any text), then each top-level `==` section in article order.

    A subsection's text is added to the section it belongs to, and its heading line is
    dropped, so "Production" includes the text of "Filming" and "Music".
    """
    names: list[str] = [LEAD_SECTION]
    bodies: list[list[str]] = [[]]
    for line in extract.splitlines():
        heading = HEADING.match(line)
        if heading is None:
            bodies[-1].append(line)
        elif len(heading[1]) == 2:  # "==": a new top-level section
            names.append(heading[2])
            bodies.append([])
        # A deeper heading ("===" and more) starts no new section: its text follows.

    sections = [
        Section(name, "\n".join(lines).strip()) for name, lines in zip(names, bodies, strict=True)
    ]
    if not sections[0].text:
        sections.pop(0)  # an article whose text starts with a heading has no lead
    return sections


def story_sections(sections: Sequence[Section]) -> list[Section]:
    """Keeps the lead and the `STORY_SECTIONS`, comparing names without case.

    Sections with no text are kept: TextExtracts leaves "Episodes" empty, and the wiki run
    fills it from the article's episode table.
    """
    wanted = {name.casefold() for name in (LEAD_SECTION, *STORY_SECTIONS)}
    return [section for section in sections if section.name.casefold() in wanted]
