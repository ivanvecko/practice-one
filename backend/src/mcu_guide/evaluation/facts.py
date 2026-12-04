"""Fact checks: does an answer contain what a question expects, and nothing it forbids?

Answers are compared after `normalize`, so typography doesn't decide a score: a model
may write "doesn’t" with a curly apostrophe or "Spider‑Man" with a non-breaking hyphen,
and the question file is written with plain ASCII.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass

from mcu_guide.evaluation.questions import AtLeast, Check, Fact, Pattern

# Typographic characters and their plain forms. `str.maketrans` builds the lookup table
# that `str.translate` uses, one character at a time.
_PLAIN = str.maketrans(
    {
        **dict.fromkeys("\u2018\u2019\u201a\u201b\u2032", "'"),
        **dict.fromkeys("\u201c\u201d\u201e\u2033", '"'),
        **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"),
        # Markdown italics ("_Thor: Ragnarok_"): a regex counts "_" as a letter, so it
        # would hide the word next to it from whole-word matching.
        "_": " ",
    }
)

# Phrases that say the information wasn't found. Matched in the normalized answer (lower
# case, plain apostrophes). The system prompt asks for "the MCU Guide's data doesn't have
# it", but a model words it in many ways.
NOT_FOUND_PATTERNS = (
    # "doesn't have", "does not seem to have", "don't know", "does not hold"
    r"\b(doesn't|does not|don't|do not|didn't|did not)\s+((seem|appear) to\s+)?"
    r"(have|contain|include|list|mention|cover|provide|show|specify|state|know|hold|track"
    r"|record|store|give)\b",
    # "couldn't find", "can't tell", "not able to answer"
    r"\b(couldn't|could not|can't|cannot|wasn't able to|not able to|unable to)\s+"
    r"(find|locate|tell|say|answer|confirm|determine)\b",
    r"\bno (information|data|details|record|records|mention|entry)\b",
    # "has no birth date", "there's no budget", "the tools returned no figure"
    r"\b(has|have|had|holds?|there's|there is|there are|returned|gave)\s+no\b",
    # "the data lacks", "nothing in the data gives", "isn't something the data tracks"
    r"\black(s|ing)?\b",
    r"\bnothing\b[^.]{0,40}\b(data|database|records|tools?)\b",
    r"\b(isn't|is not|aren't|are not)\s+something\b",
    # "not available", "isn't listed", "hasn't been recorded", "not explicitly provided":
    # "not" or a short "n't", then the word, maybe with an adverb before it.
    r"(\bnot|n't)\s+(yet\s+)?(been\s+)?((explicitly|directly|specifically|clearly)\s+)?"
    r"(available|found|listed|included|mentioned|provided|specified|stated|tracked|recorded)\b",
    # "isn't in the data", "not part of the MCU Guide's data". The data word keeps
    # "Thanos isn't in Iron Man" out.
    r"\b(isn't|aren't|wasn't|not)\s+(in|part of)\s+[^.]{0,30}\b(data|database|records)\b",
)


def tidy(text: str) -> str:
    """`text` with plain quotes and dashes and single spaces. Case is kept, because the
    name check (`names.py`) is case-sensitive."""
    # NFKC turns look-alike characters into their plain forms, for example a no-break
    # space into a space; the table above does the quotes and dashes NFKC leaves alone.
    plain = unicodedata.normalize("NFKC", text).translate(_PLAIN)
    return " ".join(plain.split())


def normalize(text: str) -> str:
    """`tidy(text)` in lower case (`casefold` is `lower` that also handles letters such as
    the German ß), for comparisons that ignore case."""
    return tidy(text).casefold()


def matches(check: Check, answer: str) -> bool:
    """A string matches as whole words ("May" is not in "Maybe"); a pattern is searched."""
    text = normalize(answer)
    if isinstance(check, Pattern):
        return re.search(check.re, text, re.IGNORECASE) is not None
    # (?<!\w) and (?!\w): no letter or digit right before or after. Unlike \b, this also
    # works for a string that starts or ends with punctuation.
    return re.search(rf"(?<!\w){re.escape(normalize(check))}(?!\w)", text) is not None


def label(fact: Fact) -> str:
    """How a fact is shown in the report: "Tom Hiddleston", "/Phase 5/" or "2 of: …"."""
    if isinstance(fact, AtLeast):
        return f"{fact.at_least} of: {', '.join(label(option) for option in fact.of)}"
    if isinstance(fact, Pattern):
        return f"/{fact.re}/"
    return fact


@dataclass(frozen=True)
class FactResult:
    label: str
    ok: bool


def check_facts(facts: Sequence[Fact], answer: str) -> tuple[FactResult, ...]:
    """One result per fact, in the question's order."""
    results = []
    for fact in facts:
        if isinstance(fact, AtLeast):
            found = sum(matches(option, answer) for option in fact.of)
            ok = found >= fact.at_least
        else:
            ok = matches(fact, answer)
        results.append(FactResult(label(fact), ok))
    return tuple(results)


def forbidden_in(forbid: Sequence[Check], answer: str) -> tuple[str, ...]:
    """The labels of the forbidden strings or patterns that appear in the answer."""
    return tuple(label(check) for check in forbid if matches(check, answer))


def says_not_found(answer: str) -> bool:
    """True when the answer says the information wasn't found (see NOT_FOUND_PATTERNS)."""
    text = normalize(answer)
    return any(re.search(pattern, text) for pattern in NOT_FOUND_PATTERNS)
