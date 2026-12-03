"""Names in an answer that no tool returned: a cheap check for made-up facts (spec §11).

The index holds every title, character, alias and actor name in our database. An answer
that names one of them, when none of that turn's tool results did, probably took it
from the model's memory. That is the "unsupported names" flag.

The matching rules, chosen on purpose:

- **Case-sensitive, whole words.** "vision" in lower case is a word, not the character
  Vision, and "Thorough" doesn't contain "Thor".
- **Longest name first.** "Thor: Ragnarok" is one title, not "Thor" plus a word.
- **Names shorter than 4 characters are skipped** (for example "MJ", "Sif"): too many
  words and abbreviations look like them.
- **Ordinary words:** a single-word name that the report flags for its everyday meaning
  (say "Speed" opening a sentence) goes into ORDINARY_WORDS, and is never checked again.
- **Support ignores case:** a name counts as returned when the question or a tool result
  holds it in any case, as whole words.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from mcu_guide.db.models import Character, Person, Title
from mcu_guide.evaluation.facts import normalize, tidy
from mcu_guide.importer.records import split_played_by

MIN_NAME_LENGTH = 4

# Single-word names that are also everyday words and were flagged for that meaning in a
# run. Empty at the start: macOS's word list holds 69 of our single-word names (among
# them Hulk, Groot, Vision and Wong), so a dictionary would hide real made-up names.
ORDINARY_WORDS: frozenset[str] = frozenset()


@dataclass(frozen=True)
class NameIndex:
    names: frozenset[str]
    # One regular expression for all the names, longest first; None when there are none.
    pattern: re.Pattern[str] | None


def build_name_index(
    names: Iterable[str], ordinary_words: frozenset[str] = ORDINARY_WORDS
) -> NameIndex:
    """An index of `names`, without the short ones and the ordinary words."""
    kept = {tidy(name) for name in names}
    kept = {name for name in kept if len(name) >= MIN_NAME_LENGTH and name not in ordinary_words}
    if not kept:
        return NameIndex(frozenset(), None)
    # A regular expression tries its alternatives in order, so listing the longest names
    # first makes "Copper Falcon Returns" win over "Copper Falcon" at the same position.
    longest_first = sorted(kept, key=lambda name: (-len(name), name))
    alternatives = "|".join(re.escape(name) for name in longest_first)
    return NameIndex(frozenset(kept), re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)"))


def load_name_index(session: Session) -> NameIndex:
    """Every title name, character name and alias, and actor name in the database,
    including the actors named in `played_by` who have no `people` row."""
    names: list[str] = list(session.scalars(select(Title.title)))
    names += session.scalars(select(Person.name))
    for name, alias, played_by in session.execute(
        select(Character.name, Character.alias, Character.played_by_raw)
    ):
        # An alias can list several, comma-separated, like played_by.
        names += [name, *split_played_by(alias), *split_played_by(played_by)]
    return build_name_index(names)


def names_in(text: str, index: NameIndex) -> tuple[str, ...]:
    """The indexed names in `text`, each once, in order of first mention."""
    if index.pattern is None:
        return ()
    # dict.fromkeys keeps the first-seen order and drops repeats, like an ordered set.
    return tuple(dict.fromkeys(match.group(0) for match in index.pattern.finditer(tidy(text))))


def unsupported_names(answer: str, support: Sequence[str], index: NameIndex) -> tuple[str, ...]:
    """The names in `answer` that none of the `support` texts holds."""
    supporting = "\n".join(normalize(text) for text in support)
    return tuple(
        name
        for name in names_in(answer, index)
        if not re.search(rf"(?<!\w){re.escape(normalize(name))}(?!\w)", supporting)
    )
