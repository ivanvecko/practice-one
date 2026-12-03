"""What one run of one question did: the record the grading and the report read."""

from dataclasses import dataclass
from typing import Any

from mcu_guide.agent.events import Source


@dataclass(frozen=True)
class StepRecord:
    """One tool call: the loop's `ToolStep`, plus the result the model saw."""

    round: int
    tool: str
    arguments: dict[str, Any]
    summary: str
    ok: bool
    duration_ms: int
    # The tool result as the model read it, or None when the model didn't see one: the
    # loop refused the call (too many in one round) or left its result out (no room).
    result: str | None


@dataclass(frozen=True)
class TurnRecord:
    """One answered question: the answer, its steps, and the loop's figures."""

    answer: str
    steps: tuple[StepRecord, ...]
    sources: tuple[Source, ...]
    incomplete: bool
    tool_rounds: int
    tool_calls: int
    prompt_tokens: int | None
    duration_s: float
    error: str | None = None  # a ChatModelError ended the turn: the run failed

    @property
    def seen_results(self) -> tuple[str, ...]:
        """Every tool result the model read in this turn."""
        return tuple(step.result for step in self.steps if step.result is not None)
