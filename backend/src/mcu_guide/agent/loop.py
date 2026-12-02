"""The agent loop: one question in, a stream of events out.

`run_turn` is a generator: it hands back each event (`yield`) the moment it happens,
and the caller picks them up with a plain `for` loop. It is the same idea as a Swift
`AsyncSequence` the caller reads with `for await`. The terminal chat prints each event as
it comes; stage 6 sends each one to the browser as a server-sent event.

One turn goes like this:

1. The model gets the system prompt, the recent conversation and the question.
2. It answers with text, or asks for tool calls.
3. Tool calls run, their results go back to the model, and it gets another go: one
   "round". After MAX_TOOL_ROUNDS rounds it must answer with what it has.
4. A reply without tool calls is the answer.
"""

import time
from collections.abc import Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from mcu_guide.agent.events import AgentEvent, AnswerDelta, Source, ToolStep, TurnDone
from mcu_guide.agent.model import ChatMessage, ChatModel, ToolCall
from mcu_guide.agent.prompt import system_prompt
from mcu_guide.agent.tools import ToolResult

# Most questions need two or three rounds (find the ref, then look it up). Six leaves
# room for a retry or two without letting a confused model loop for minutes.
MAX_TOOL_ROUNDS = 6
# How many earlier questions (with their answers) the model sees, so "and who directed
# it?" works without the conversation filling the context.
MAX_HISTORY_TURNS = 6

LIMIT_INSTRUCTION = (
    "You have used all your tool calls for this question. "
    "Answer now with the facts you already have."
)
INCOMPLETE_NOTE = "(This answer may be incomplete: I stopped after 6 rounds of tool calls.)"
EMPTY_ANSWER = "I couldn't put an answer together. Please try asking another way."


class ToolRunner(Protocol):
    """What the loop needs from the tools. `Toolbox` fits it, and so do test fakes."""

    @property
    def definitions(self) -> Sequence[Mapping[str, Any]]: ...

    def run(self, name: str, arguments: Mapping[str, Any]) -> ToolResult: ...


def trim_history(
    history: Sequence[ChatMessage], max_turns: int = MAX_HISTORY_TURNS
) -> list[ChatMessage]:
    """The questions and answers of the last `max_turns` turns.

    Tool calls and tool results from earlier turns are dropped: they are the bulk of the
    context, and the answers already hold what they found. If a follow-up needs a fact
    again, the model looks it up again.
    """
    kept = [
        message
        for message in history
        if message.role == "user" or (message.role == "assistant" and not message.tool_calls)
    ]
    questions = [index for index, message in enumerate(kept) if message.role == "user"]
    if max_turns <= 0:
        return []
    if len(questions) <= max_turns:
        return kept
    return kept[questions[-max_turns] :]


def run_turn(
    model: ChatModel,
    tools: ToolRunner,
    history: Sequence[ChatMessage],
    question: str,
    today: date,
) -> Iterator[AgentEvent]:
    """Answers `question`, yielding a ToolStep per tool call, AnswerDelta pieces of the
    answer as the model writes them, and a TurnDone at the end.

    A ChatModelError (for example Ollama not running) is raised to the caller.
    """
    started = time.monotonic()
    messages = [
        ChatMessage("system", system_prompt(today)),
        *trim_history(history),
        ChatMessage("user", question),
    ]
    answer = ""  # all the text shown so far
    sources: dict[str, Source] = {}  # by ref, in the order first seen
    rounds = 0
    calls = 0
    prompt_tokens: int | None = None

    while True:
        offered = tools.definitions if rounds < MAX_TOOL_ROUNDS else []
        # `yield from` passes the round's AnswerDelta events straight on to our caller,
        # then gives back what the round returned.
        reply = yield from _model_round(model, messages, offered, after_text=answer != "")
        answer += reply.text
        prompt_tokens = reply.prompt_tokens if reply.prompt_tokens is not None else prompt_tokens

        if reply.tool_calls and offered:
            # The text before a tool call is shown but not sent back: with text, qwen3's
            # chat template drops the tool calls from the message, so the model would see
            # results for calls it never made.
            messages.append(ChatMessage("assistant", "", tool_calls=reply.tool_calls))
            rounds += 1
            for call in reply.tool_calls:
                call_started = time.monotonic()
                result = tools.run(call.name, call.arguments)
                calls += 1
                messages.append(ChatMessage("tool", result.content, tool_name=call.name))
                for source in result.sources:
                    sources.setdefault(source.ref, source)
                yield ToolStep(
                    round=rounds,
                    tool=call.name,
                    arguments=call.arguments,
                    summary=result.summary,
                    ok=result.ok,
                    duration_ms=round((time.monotonic() - call_started) * 1000),
                )
            if rounds == MAX_TOOL_ROUNDS:
                # A user message, not a system one: qwen3's template only renders a
                # system message at the very start.
                messages.append(ChatMessage("user", LIMIT_INSTRUCTION))
            continue

        # No tool calls (or none allowed any more): this reply is the answer.
        incomplete = rounds >= MAX_TOOL_ROUNDS
        endings = []
        if not answer.strip():
            endings.append(EMPTY_ANSWER)
        if incomplete:
            endings.append("\n\n" + INCOMPLETE_NOTE)
        for ending in endings:
            answer += ending
            yield AnswerDelta(ending)

        yield TurnDone(
            answer=answer,
            sources=tuple(sources.values()),
            incomplete=incomplete,
            tool_rounds=rounds,
            tool_calls=calls,
            prompt_tokens=prompt_tokens,
            duration_s=time.monotonic() - started,
        )
        return


@dataclass(frozen=True)
class _Reply:
    """What one model call produced."""

    text: str  # the text it showed, including any "\n\n" put before it
    tool_calls: tuple[ToolCall, ...]
    prompt_tokens: int | None


def _model_round(
    model: ChatModel,
    messages: Sequence[ChatMessage],
    tools: Sequence[Mapping[str, Any]],
    after_text: bool,
) -> Generator[AnswerDelta, None, _Reply]:
    """Streams one model call: yields its text as AnswerDelta events and returns the
    whole reply. With `after_text`, the first piece is set apart from the earlier text
    by an empty line."""
    shown = ""
    calls: list[ToolCall] = []
    prompt_tokens = None
    for chunk in model.stream_chat(messages, tools):
        if chunk.text:
            if not shown and after_text:
                shown += "\n\n"
                yield AnswerDelta("\n\n")
            shown += chunk.text
            yield AnswerDelta(chunk.text)
        calls.extend(chunk.tool_calls)
        if chunk.prompt_tokens is not None:
            prompt_tokens = chunk.prompt_tokens
    return _Reply(shown, tuple(calls), prompt_tokens)
