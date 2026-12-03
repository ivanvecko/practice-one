"""Running eval questions through the real agent loop, the one `mcu-guide chat` uses."""

import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import date
from typing import Any

from mcu_guide.agent.events import AnswerDelta, ToolStep, TurnDone
from mcu_guide.agent.loop import ToolRunner, run_turn
from mcu_guide.agent.model import ChatMessage, ChatModel, ChatModelError
from mcu_guide.agent.tools import ToolResult
from mcu_guide.evaluation.grade import grade
from mcu_guide.evaluation.names import NameIndex
from mcu_guide.evaluation.questions import Question
from mcu_guide.evaluation.records import StepRecord, TurnRecord
from mcu_guide.evaluation.report import RunResult


class RecordingTools:
    """Runs tools like the toolbox it wraps, and keeps the last full result.

    The loop's `ToolStep` events carry only a one-line summary, but the grounding checks
    need the whole result the model read. This wrapper fits the loop's `ToolRunner`
    protocol, so the loop uses it like the real toolbox, unchanged.
    """

    def __init__(self, tools: ToolRunner) -> None:
        self._tools = tools
        self._last: ToolResult | None = None

    @property
    def definitions(self) -> Sequence[Mapping[str, Any]]:
        return self._tools.definitions

    def run(self, name: str, arguments: Mapping[str, Any]) -> ToolResult:
        result = self._tools.run(name, arguments)
        self._last = result
        return result

    def take_last(self) -> ToolResult | None:
        """The result of the last call since the previous take, or None if no tool ran."""
        last, self._last = self._last, None
        return last


def history_messages(question: Question) -> list[ChatMessage]:
    """The question's earlier turns as the chat keeps them: a question and its answer."""
    messages = []
    for turn in question.history:
        messages += [ChatMessage("user", turn.question), ChatMessage("assistant", turn.answer)]
    return messages


def run_case(model: ChatModel, tools: ToolRunner, question: Question, today: date) -> TurnRecord:
    """Asks one question (after its history, if any) and records what happened.

    A ChatModelError (for example Ollama stopped) doesn't stop the eval: it ends up in the
    record, and the run counts as failed.
    """
    recorder = RecordingTools(tools)
    started = time.monotonic()
    steps: list[StepRecord] = []
    answer = ""
    try:
        events = run_turn(model, recorder, history_messages(question), question.question, today)
        for event in events:
            match event:
                case ToolStep():
                    steps.append(_step_record(event, recorder.take_last()))
                case AnswerDelta(text=text):
                    answer += text
                case TurnDone():
                    return TurnRecord(
                        answer=event.answer,
                        steps=tuple(steps),
                        sources=event.sources,
                        incomplete=event.incomplete,
                        tool_rounds=event.tool_rounds,
                        tool_calls=event.tool_calls,
                        prompt_tokens=event.prompt_tokens,
                        duration_s=event.duration_s,
                    )
    except ChatModelError as error:
        return TurnRecord(
            answer=answer,
            steps=tuple(steps),
            sources=(),
            incomplete=False,
            tool_rounds=max((step.round for step in steps), default=0),
            tool_calls=len(steps),
            prompt_tokens=None,
            duration_s=time.monotonic() - started,
            error=str(error),
        )
    raise RuntimeError("The agent loop ended without a TurnDone event.")


def _step_record(step: ToolStep, ran: ToolResult | None) -> StepRecord:
    """The step with the result the model saw.

    The loop runs a tool and yields its step before it runs the next one, so `ran` is
    this step's result, or None if the loop didn't run the call. When the loop leaves a
    result out for lack of room, it sends the model an error instead, and the step's
    summary is that error's, not the result's: then the model saw no result either.
    """
    seen = ran is not None and ran.summary == step.summary and ran.ok == step.ok
    return StepRecord(
        round=step.round,
        tool=step.tool,
        arguments=step.arguments,
        summary=step.summary,
        ok=step.ok,
        duration_ms=step.duration_ms,
        result=ran.content if seen and ran is not None else None,
    )


def run_eval(
    questions: Sequence[Question],
    today: date,
    seeds: Sequence[int],
    make_model: Callable[[int], ChatModel],
    open_tools: Callable[[], AbstractContextManager[ToolRunner]],
    names: NameIndex,
) -> Generator[RunResult]:
    """Asks every question once per seed and yields each graded result as it finishes.

    Seeds are the outer loop, so a run stopped early has asked every question about
    equally often. Each seed gets its own model (the seed goes with every request), closed
    after its questions, also when the caller stops early. Each question gets its own
    toolbox, so one database session never spans two questions.
    """
    for seed in seeds:
        model = make_model(seed)
        try:
            for question in questions:
                with open_tools() as tools:
                    record = run_case(model, tools, question, today)
                yield RunResult(question, seed, record, grade(question, record, names))
        finally:
            model.close()
