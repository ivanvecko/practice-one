"""The agent loop: one question in, a stream of events out.

`run_turn` is a generator: it hands back each event (`yield`) the moment it happens,
and the caller picks them up with a plain `for` loop. It is the same idea as a Swift
`AsyncSequence` the caller reads with `for await`. The terminal chat prints each event as
it comes; stage 6 sends each one to the browser as a server-sent event.

One turn goes like this:

1. The model gets the system prompt (with a digest of the recent conversation) and the
   question.
2. It answers with text, or asks for tool calls. A first answer that calls no tool isn't
   shown: the model is asked once to check it with the tools (NUDGE).
3. Tool calls run, their results go back to the model, and it gets another go: one
   "round". After MAX_TOOL_ROUNDS rounds, or once the results fill the model's context,
   it must answer with what it has.
4. A reply without tool calls is the answer.
"""

import math
import time
from collections.abc import Generator, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from mcu_guide.agent.events import AgentEvent, AnswerDelta, Source, ToolStep, TurnDone
from mcu_guide.agent.model import ChatMessage, ChatModel, ToolCall
from mcu_guide.agent.prompt import system_prompt
from mcu_guide.agent.tools import ToolResult, to_json
from mcu_guide.services.refs import find_refs, format_ref, parse_ref

# Most questions need two or three rounds (find the ref, then look it up). Six leaves
# room for a retry or two without letting a confused model loop for minutes.
MAX_TOOL_ROUNDS = 6
# One reply may ask for several tools at once. Past four, the model is casting about
# rather than looking something up, so the rest get an error result instead of running.
MAX_CALLS_PER_ROUND = 4
# How many earlier questions (with their answers) the system prompt's digest holds, so
# "and who directed it?" works without the conversation filling the context.
MAX_HISTORY_TURNS = 6

# The context budget. A prompt longer than the model's context isn't refused: Ollama
# silently drops the oldest messages, the question first, and the model answers something
# else. So a tool result goes into the prompt only while the prompt leaves room for the
# closing note and the longest reply the model may write (`ChatModel.reply_tokens`).
# Tool results are counted at 3 characters a token. Real results average about 4, so the
# count errs on the safe side.
CHARS_PER_TOKEN = 3

# The closing note, after the last tool result when the loop stops looking things up. It
# repeats the question: after thousands of tokens of results, qwen3:8b otherwise often
# answered an earlier question from the history instead (3 of 4 runs, measured).
ANSWER_NOW = "No more tool calls for this question. Answer it now with the facts you already have."
NO_ROOM = "Left out: no room left in the model's context for this result."
TOO_MANY_CALLS = (
    f"Not run: at most {MAX_CALLS_PER_ROUND} tool calls at a time. "
    "Ask for it again in the next round."
)
# A ref the model made up rather than read: in the stage 4 baseline, qwen3:8b guessed refs
# such as "title:movie:3" for a film it had never looked up, and got another film's record.
UNSEEN_REF = (
    "Not run: {refs} didn't come from a tool result for this question. "
    "Find the ref with search first, or pass the exact name."
)
# Sent once, as a user message, after a first reply that called no tool. In the stage 4
# baseline, 17 of 135 runs answered without any tool call: from memory, which the rules
# forbid (stage 5, round 8).
NUDGE = "Check this with the tools before you answer."
INCOMPLETE_NOTE = "(This answer may be incomplete: I stopped after 6 rounds of tool calls.)"
FULL_CONTEXT_NOTE = (
    "(This answer may be incomplete: I stopped looking things up because the results "
    "filled the model's context.)"
)
CUT_OFF_NOTE = (
    "(This answer was cut off at its length limit. Ask about one part at a time for more.)"
)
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
    answer as the model writes them, and a TurnDone at the end. The first reply is the
    exception: its text comes only once it is complete (see NUDGE), so nothing is yielded
    while it is written.

    A ChatModelError (for example Ollama not running) is raised to the caller.
    """
    started = time.monotonic()
    # The earlier turns go into the system prompt as a digest, not in as messages of their
    # own: see `system_prompt` for why.
    messages = [
        ChatMessage("system", system_prompt(today, trim_history(history))),
        ChatMessage("user", question),
    ]
    answer = ""  # all the text shown so far
    sources: dict[str, Source] = {}  # by ref, in the order first seen
    rounds = 0
    calls = 0
    prompt_tokens: int | None = None
    checked = False  # a first reply without tools has been sent back with NUDGE
    out_of_room = False  # a result was left out for lack of room, so no more tools run
    # Every ref the model has read in this turn: in the question, or in a tool result that
    # went into the prompt (errors included: an ambiguous name's error lists candidates).
    # The loop's own refusals don't count.
    seen_refs = set(find_refs(question))
    closing_note = to_json({"note": ANSWER_NOW, "question": question})
    # The most a prompt may hold, so the closing note and the reply still fit after it.
    room = model.context_tokens - model.reply_tokens - _tokens(closing_note)

    while True:
        # The tool definitions are offered even in the last call, when no more calls are
        # allowed: Ollama reuses its cache only for a prompt that keeps its beginning.
        # `yield from` passes the round's AnswerDelta events straight on to our caller,
        # then gives back what the round returned.
        # The first reply waits until it is complete: only then do we know whether it
        # calls a tool, and one that doesn't is sent back instead of shown.
        hold = rounds == 0 and not checked
        reply = yield from _model_round(
            model, messages, tools.definitions, after_text=answer != "", show=not hold
        )
        prompt_tokens = reply.prompt_tokens if reply.prompt_tokens is not None else prompt_tokens
        if hold and not reply.tool_calls:
            checked = True
            messages += [ChatMessage("assistant", reply.text), ChatMessage("user", NUDGE)]
            continue
        if hold:
            # It calls a tool, so its text (if any) is shown after all, in its pieces.
            for piece in reply.pieces:
                yield AnswerDelta(piece)
        answer += reply.text

        if reply.tool_calls and rounds < MAX_TOOL_ROUNDS and not out_of_room:
            # The text before a tool call is shown but not sent back: with text, qwen3's
            # chat template drops the tool calls from the message, so the model would see
            # results for calls it never made.
            messages.append(ChatMessage("assistant", "", tool_calls=reply.tool_calls))
            rounds += 1
            # The next prompt is the one the model just read plus this round's results.
            # Ollama reports every prompt's size; the short messages around the results
            # fit in the answer's reserve.
            prompt_size = prompt_tokens or 0
            for number, call in enumerate(reply.tool_calls, start=1):
                call_started = time.monotonic()
                unseen = _unseen_refs(call.arguments, seen_refs)
                if number > MAX_CALLS_PER_ROUND:
                    result = _refused(TOO_MANY_CALLS)
                elif out_of_room:
                    result = _refused(NO_ROOM)
                elif unseen:
                    result = _refused(UNSEEN_REF.format(refs=", ".join(unseen)))
                else:
                    result = tools.run(call.name, call.arguments)
                    size = _tokens(result.content)
                    if prompt_size + size > room:
                        out_of_room = True
                        result = _refused(NO_ROOM)
                    else:
                        prompt_size += size
                        # Only a result the tool gave counts, errors included. A
                        # refusal names the guessed ref, so counting it would let
                        # the same guess through on the next try.
                        seen_refs |= find_refs(result.content)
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
            if rounds == MAX_TOOL_ROUNDS or out_of_room:
                # The closing note goes after the last tool result, as one more tool
                # message. Not a system message: qwen3's template only renders one at the
                # very start. Not a user message: qwen3 gets its "/no_think" on the last
                # user message, so a new one would change the prompt from the question
                # on, and Ollama would read the whole turn again (45 s at 9,000 tokens).
                messages.append(
                    ChatMessage("tool", closing_note, tool_name=reply.tool_calls[-1].name)
                )
            continue

        # No tool calls (or none allowed any more): this reply is the answer.
        if out_of_room:
            stopped_early: str | None = FULL_CONTEXT_NOTE
        elif rounds >= MAX_TOOL_ROUNDS:
            stopped_early = INCOMPLETE_NOTE
        else:
            stopped_early = None
        endings = []
        if not answer.strip():
            endings.append(EMPTY_ANSWER)
        if reply.cut_off:
            endings.append("\n\n" + CUT_OFF_NOTE)
        if stopped_early is not None:
            endings.append("\n\n" + stopped_early)
        for ending in endings:
            answer += ending
            yield AnswerDelta(ending)

        yield TurnDone(
            answer=answer,
            sources=tuple(sources.values()),
            incomplete=stopped_early is not None or reply.cut_off,
            tool_rounds=rounds,
            tool_calls=calls,
            prompt_tokens=prompt_tokens,
            duration_s=time.monotonic() - started,
        )
        return


def _refused(message: str) -> ToolResult:
    """A tool call the loop didn't run, or whose result it left out."""
    return ToolResult(to_json({"error": message}), f"error: {message}", ok=False)


def _unseen_refs(arguments: Mapping[str, Any], seen: Set[str]) -> list[str]:
    """The refs among a call's arguments that the model hasn't read in this turn, in order.

    An argument counts when it is a ref, alone or in a list (search_plots's "titles"),
    copied with or without brackets and quotes. Names are never refs, so they always pass.
    """
    values: list[Any] = []
    for value in arguments.values():
        values += value if isinstance(value, list) else [value]
    unseen = []
    for value in values:
        ref = parse_ref(value) if isinstance(value, str) else None
        if ref is not None and format_ref(ref) not in seen:
            unseen.append(format_ref(ref))
    return unseen


def _tokens(text: str) -> int:
    """About how many tokens `text` takes, rounded up (see CHARS_PER_TOKEN)."""
    return math.ceil(len(text) / CHARS_PER_TOKEN)


@dataclass(frozen=True)
class _Reply:
    """What one model call produced."""

    text: str  # its text, including any "\n\n" put before it (shown only with `show`)
    pieces: tuple[str, ...]  # the same text, in the pieces it streamed in
    tool_calls: tuple[ToolCall, ...]
    prompt_tokens: int | None
    cut_off: bool  # it stopped at the length limit


def _model_round(
    model: ChatModel,
    messages: Sequence[ChatMessage],
    tools: Sequence[Mapping[str, Any]],
    after_text: bool,
    show: bool = True,
) -> Generator[AnswerDelta, None, _Reply]:
    """Streams one model call: yields its text as AnswerDelta events and returns the
    whole reply. With `after_text`, the first piece is set apart from the earlier text
    by an empty line. With `show=False`, nothing is yielded: the caller decides later
    whether to show the reply's pieces."""
    pieces: list[str] = []
    calls: list[ToolCall] = []
    prompt_tokens = None
    cut_off = False
    for chunk in model.stream_chat(messages, tools):
        if chunk.text:
            new = ["\n\n", chunk.text] if not pieces and after_text else [chunk.text]
            pieces += new
            if show:
                for piece in new:
                    yield AnswerDelta(piece)
        calls.extend(chunk.tool_calls)
        if chunk.prompt_tokens is not None:
            prompt_tokens = chunk.prompt_tokens
        cut_off = cut_off or chunk.cut_off
    return _Reply("".join(pieces), tuple(pieces), tuple(calls), prompt_tokens, cut_off)
