"""Grading one run: does the answer pass, and is it grounded in what the tools returned?

Two separate things, shown in separate columns of the report:

- **Pass** is about the answer: every expected fact is there, nothing forbidden is, and a
  "not in the data" answer says the information wasn't found (spec §11).
- **The grounding flags** are about where the answer came from: no tool calls at all,
  names no tool returned, expected sources the tools never returned, expected tools never
  used. A right answer from memory passes and is flagged.
"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from mcu_guide.evaluation.facts import FactResult, check_facts, forbidden_in, says_not_found
from mcu_guide.evaluation.names import NameIndex, unsupported_names
from mcu_guide.evaluation.questions import Question
from mcu_guide.evaluation.records import TurnRecord

# A ref inside a tool result, such as "title:movie:12". (?!\d) keeps "title:movie:1" from
# matching the start of "title:movie:12".
REF_PATTERN = re.compile(r"\b(?:title:(?:movie|show)|character|actor|wiki):\d+(?!\d)")


@dataclass(frozen=True)
class Grade:
    facts: tuple[FactResult, ...]
    forbidden: tuple[str, ...]  # the forbidden strings or patterns the answer has
    said_not_found: bool | None  # for "not in the data" questions only, else None
    # The grounding flags. All empty (or False) when the run failed with an error.
    no_tools: bool
    unsupported_names: tuple[str, ...]
    missing_sources: tuple[str, ...]
    missing_tools: tuple[str, ...]
    error: str | None

    @property
    def passed(self) -> bool:
        return (
            self.error is None
            and all(fact.ok for fact in self.facts)
            and not self.forbidden
            and self.said_not_found is not False
        )

    @property
    def facts_share(self) -> float:
        """The share of expected facts the answer has, from 0.0 to 1.0."""
        if not self.facts:
            return 1.0
        return sum(fact.ok for fact in self.facts) / len(self.facts)


def refs_seen(record: TurnRecord) -> frozenset[str]:
    """Every ref in the tool results the model read, plus the turn's sources (a watch
    order's source, "continuity:MCU", appears nowhere else)."""
    refs = {ref for result in record.seen_results for ref in REF_PATTERN.findall(result)}
    return frozenset(refs | {source.ref for source in record.sources})


def readable(result: str) -> str:
    """The text of a tool result as the model reads it: the strings of its JSON, decoded.

    The raw JSON writes a line break inside a passage as "\\n", which would glue the "n"
    to the next word ("nIman Vellani") and hide that name from the support check. A result
    that isn't JSON is used as it is.
    """
    try:
        data = json.loads(result)
    except ValueError:  # json.JSONDecodeError is a ValueError
        return result
    return "\n".join(_strings(data))


def _strings(value: Any) -> Iterator[str]:
    """Every string inside a decoded JSON value, without the keys."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def grade(question: Question, record: TurnRecord, names: NameIndex) -> Grade:
    facts = check_facts(question.facts, record.answer)
    forbidden = forbidden_in(question.forbid, record.answer)
    said_not_found = says_not_found(record.answer) if question.category == "not_in_data" else None
    if record.error is not None:
        # The run failed; flags about an answer that was never finished would mislead.
        return Grade(facts, forbidden, said_not_found, False, (), (), (), record.error)

    # Support for a name: this turn's question and the tool results the model read. Not
    # the earlier turns of a conversation: every question gets fresh tool calls.
    support = [question.question, *(readable(result) for result in record.seen_results)]
    seen = refs_seen(record)
    used_tools = {step.tool for step in record.steps if step.ok}
    return Grade(
        facts=facts,
        forbidden=forbidden,
        said_not_found=said_not_found,
        no_tools=record.tool_calls == 0,
        unsupported_names=unsupported_names(record.answer, support, names),
        missing_sources=tuple(ref for ref in question.sources if ref not in seen),
        missing_tools=tuple(tool for tool in question.tools if tool not in used_tools),
        error=None,
    )
