"""The question file (`backend/evals/questions.yaml`): its format and how it's read.

Each question is a pydantic model, like the tools' arguments: it works like a Swift
`Decodable` struct, which checks the file while reading it. The checks are strict on
purpose (`extra="forbid"`): the file is edited by hand, and a misspelt key such as `fact:`
would otherwise silently drop a question's facts.
"""

import re
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal, get_args

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import ErrorDetails

from mcu_guide.agent.tools import TOOL_DEFINITIONS
from mcu_guide.services.refs import ChunkRef, parse_ref

# config.py's REPO_ROOT would do too; this file sits at backend/src/mcu_guide/evaluation/.
QUESTIONS_PATH = Path(__file__).resolve().parents[3] / "evals" / "questions.yaml"

# The six categories of spec §11, in its order.
Category = Literal[
    "lookup", "multi_step", "watch_order", "plot", "continuity_recast", "not_in_data"
]
CATEGORIES: tuple[Category, ...] = get_args(Category)

# Who wrote a question: drafted by Claude, taken from the PR #3 review, or the owner's own.
Origin = Literal["claude", "review", "owner"]

TOOL_NAMES = frozenset(definition["function"]["name"] for definition in TOOL_DEFINITIONS)


class QuestionFileError(Exception):
    """The question file can't be read. The message names each problem."""


class _Strict(BaseModel):
    """Unknown keys are refused, and a loaded question can't be changed."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Pattern(_Strict):
    """A regular expression the answer must contain (case is ignored)."""

    re: str

    @field_validator("re")
    @classmethod
    def _compiles(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as error:
            raise ValueError(f"not a valid regular expression: {error}") from error
        return value


# A plain string or a pattern. The YAML says which by its shape, so pydantic is told how to
# tell them apart (a "discriminator") instead of trying each kind and reporting every
# failure. It is like decoding a Swift enum with associated values by its key.
def _check_kind(value: Any) -> str:
    return "text" if isinstance(value, str) else "pattern"


Check = Annotated[
    Annotated[str, Tag("text")] | Annotated[Pattern, Tag("pattern")],
    Discriminator(_check_kind),
]


class AtLeast(_Strict):
    """At least `at_least` of the strings or patterns in `of` must appear."""

    at_least: int = Field(ge=1)
    of: tuple[Check, ...]

    @model_validator(mode="after")
    def _enough_options(self) -> AtLeast:
        if len(self.of) < self.at_least:
            raise ValueError(f"at_least is {self.at_least}, but `of` has only {len(self.of)}")
        return self


def _fact_kind(value: Any) -> str:
    if isinstance(value, str):
        return "text"
    if isinstance(value, AtLeast) or (isinstance(value, Mapping) and "at_least" in value):
        return "at_least"
    return "pattern"


# A fact the answer must contain: a plain string, a pattern, or "at least n of these".
Fact = Annotated[
    Annotated[str, Tag("text")]
    | Annotated[Pattern, Tag("pattern")]
    | Annotated[AtLeast, Tag("at_least")],
    Discriminator(_fact_kind),
]


class Turn(_Strict):
    """An earlier turn of a conversation, as the chat keeps it: the question and the answer."""

    question: str
    answer: str


class Question(_Strict):
    id: str = Field(pattern=r"^[a-z0-9-]+$")
    question: str
    category: Category
    origin: Origin
    # One of the three example questions of the design conversation (spec §11, "agent done").
    design_example: bool = False
    facts: tuple[Fact, ...] = ()
    # Strings or patterns that must not appear: a fact added from memory, for example.
    forbid: tuple[Check, ...] = ()
    # The tools the answer is expected to use, and the source refs it is expected to rest on.
    tools: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    # Earlier turns: when set, the question is asked as the last turn of this conversation.
    history: tuple[Turn, ...] = ()

    @property
    def is_conversation(self) -> bool:
        return bool(self.history)

    @field_validator("tools")
    @classmethod
    def _known_tools(cls, tools: tuple[str, ...]) -> tuple[str, ...]:
        unknown = [tool for tool in tools if tool not in TOOL_NAMES]
        if unknown:
            raise ValueError(
                f"unknown tool {', '.join(unknown)}; the tools are {sorted(TOOL_NAMES)}"
            )
        return tools

    @field_validator("sources")
    @classmethod
    def _refs_only(cls, sources: tuple[str, ...]) -> tuple[str, ...]:
        for source in sources:
            is_continuity = source.startswith("continuity:") and len(source) > len("continuity:")
            ref = parse_ref(source)
            if ref is None and not is_continuity:
                raise ValueError(f"'{source}' is not a ref such as title:movie:1 or continuity:MCU")
            if isinstance(ref, ChunkRef):
                # Titles, characters and actors keep MCUAPI's ids in every database; chunks
                # get our own row ids, so the same passage has another ref in another one.
                raise ValueError(
                    f"'{source}': Wikipedia chunk ids differ from database to database; "
                    "expect the title instead, such as title:movie:1"
                )
        return sources

    @model_validator(mode="after")
    def _has_facts(self) -> Question:
        # A "not in the data" question can pass on its "says it wasn't found" check alone.
        if not self.facts and self.category != "not_in_data":
            raise ValueError("facts: needs at least one, except in the not_in_data category")
        return self


class QuestionSet(_Strict):
    # The date the agent is told is today, so "upcoming" doesn't change between runs.
    today: date
    questions: tuple[Question, ...]

    @model_validator(mode="after")
    def _unique_ids(self) -> QuestionSet:
        seen: set[str] = set()
        for question in self.questions:
            if question.id in seen:
                raise ValueError(f"the id {question.id} is used twice")
            seen.add(question.id)
        return self


def load_questions(path: Path) -> QuestionSet:
    """Reads and checks the question file. Every problem raises a QuestionFileError."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise QuestionFileError(f"{path.name} can't be read: {error}") from error
    try:
        return QuestionSet.model_validate(data)
    except ValidationError as error:
        problems = "\n".join(f"  {_describe(problem, data)}" for problem in error.errors())
        raise QuestionFileError(f"{path.name} has problems:\n{problems}") from error


def _describe(problem: ErrorDetails, data: Any) -> str:
    """One problem, with the question it is in named by its id, for example
    "loki-actor: facts.1.pattern.re: Value error, not a valid regular expression: ..."."""
    location = list(problem["loc"])
    where = ".".join(str(part) for part in location)
    if len(location) >= 2 and location[0] == "questions" and isinstance(location[1], int):
        index = location[1]
        raw = data.get("questions") if isinstance(data, Mapping) else None
        entry = raw[index] if isinstance(raw, list) and index < len(raw) else None
        name = entry.get("id") if isinstance(entry, Mapping) else None
        where = ".".join(str(part) for part in location[2:])
        label = str(name) if name else f"question {index + 1}"
        return f"{label}: {where}: {problem['msg']}" if where else f"{label}: {problem['msg']}"
    return f"{where}: {problem['msg']}" if where else str(problem["msg"])
