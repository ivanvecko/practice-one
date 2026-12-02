"""What the agent reports while it works.

Each event is plain, frozen data, so the terminal chat can print it now and stage 6 can
send it to the browser as a server-sent event without changing the loop.
"""

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Source:
    """Where a fact in an answer comes from: a database record or a Wikipedia passage."""

    ref: str  # for example "title:movie:1", "wiki:42" or "continuity:MCU"
    label: str  # for people, for example "Copper Falcon (2008 movie, MCU)"
    url: str | None = None  # a link, for Wikipedia passages


@dataclass(frozen=True)
class ToolStep:
    """One tool call the agent made, for the "what it looked up" list."""

    round: int  # which round of tool calls, from 1
    tool: str
    arguments: dict[str, Any]
    summary: str  # one line, for example "2 matches: ..." or "error: ..."
    ok: bool
    duration_ms: int


@dataclass(frozen=True)
class AnswerDelta:
    """The next piece of the answer's text."""

    text: str


@dataclass(frozen=True)
class TurnDone:
    """The last event of a turn."""

    answer: str  # all the answer's text
    sources: tuple[Source, ...]  # every source the tools returned, without repeats
    # The answer may miss something: it stopped looking things up early (the round cap, or
    # a full context), or the answer was cut off at its length limit.
    incomplete: bool
    tool_rounds: int
    tool_calls: int
    prompt_tokens: int | None  # how much context the last model call used
    duration_s: float


AgentEvent = ToolStep | AnswerDelta | TurnDone


def event_payload(event: AgentEvent) -> dict[str, Any]:
    """The event as JSON-ready data with a "type". Stage 6 sends this as each server-sent
    event's data."""
    match event:
        case ToolStep():
            kind = "step"
        case AnswerDelta():
            kind = "answer_delta"
        case TurnDone():
            kind = "done"
    return {"type": kind, **asdict(event)}
