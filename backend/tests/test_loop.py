"""The agent loop, driven by a fake chat model (no Ollama)."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from unittest.mock import ANY

import pytest
from sqlalchemy.orm import Session

from mcu_guide.agent.events import (
    AgentEvent,
    AnswerDelta,
    Source,
    ToolStep,
    TurnDone,
    event_payload,
)
from mcu_guide.agent.loop import (
    EMPTY_ANSWER,
    INCOMPLETE_NOTE,
    LIMIT_INSTRUCTION,
    MAX_TOOL_ROUNDS,
    run_turn,
    trim_history,
)
from mcu_guide.agent.model import ChatMessage, ChatModelError, ToolCall
from mcu_guide.agent.tools import TOOL_DEFINITIONS, Toolbox, ToolResult
from tests.fakes.chat_model import FakeChatModel, FakeReply, call_tool
from tests.fakes.embedder import FakeEmbedder

TODAY = date(2026, 12, 2)
TITLE_SOURCE = Source("title:movie:1", "Copper Falcon (2008 movie, MCU)")
CHARACTER_SOURCE = Source("character:1", "Mira Vale, alias Copper Falcon (MCU character)")
SCRIPT = {
    "search": ToolResult('{"matches":[]}', "no matches"),
    "get_title": ToolResult('{"ref":"title:movie:1"}', TITLE_SOURCE.label, (TITLE_SOURCE,)),
    "get_cast": ToolResult('{"cast":[]}', "1 character", (TITLE_SOURCE,)),
    "get_appearances": ToolResult('{"titles":[]}', "3 titles", (CHARACTER_SOURCE,)),
}


@dataclass
class ScriptedTools:
    """Real tool definitions, a fixed result per tool, and an error for any other name."""

    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    @property
    def definitions(self) -> Sequence[Mapping[str, Any]]:
        return TOOL_DEFINITIONS

    def run(self, name: str, arguments: Mapping[str, Any]) -> ToolResult:
        self.calls.append((name, dict(arguments)))
        if name in SCRIPT:
            return SCRIPT[name]
        message = f"Unknown tool '{name}'."
        return ToolResult(json.dumps({"error": message}), f"error: {message}", ok=False)


def turn(
    model: FakeChatModel,
    question: str = "Q",
    history: Sequence[ChatMessage] = (),
    tools: ScriptedTools | Toolbox | None = None,
) -> list[AgentEvent]:
    return list(run_turn(model, tools or ScriptedTools(), history, question, TODAY))


def answer_text(events: list[AgentEvent]) -> str:
    return "".join(event.text for event in events if isinstance(event, AnswerDelta))


def steps(events: list[AgentEvent]) -> list[ToolStep]:
    return [event for event in events if isinstance(event, ToolStep)]


def done(events: list[AgentEvent]) -> TurnDone:
    last = events[-1]
    assert isinstance(last, TurnDone)
    return last


def test_answer_without_tools_streams_text_and_finishes() -> None:
    events = turn(FakeChatModel([FakeReply("Hello there, fan.")]), "Hi")
    assert [event.text for event in events if isinstance(event, AnswerDelta)] == [
        "Hello",
        " there, fan.",
    ]
    assert events[-1] == TurnDone("Hello there, fan.", (), False, 0, 0, 100, ANY)


def test_tool_call_runs_and_its_result_goes_back_to_the_model() -> None:
    model = FakeChatModel(
        [call_tool("get_title", title="title:movie:1"), FakeReply("It came out in 2008.")]
    )
    events = turn(model, "When did Copper Falcon come out?")
    [step] = steps(events)
    assert (step.round, step.tool, step.arguments, step.summary, step.ok) == (
        1,
        "get_title",
        {"title": "title:movie:1"},
        "Copper Falcon (2008 movie, MCU)",
        True,
    )
    assert step.duration_ms >= 0
    second = model.calls[1].messages
    assert second[-2] == ChatMessage(
        "assistant", "", (ToolCall("get_title", {"title": "title:movie:1"}),)
    )
    assert second[-1] == ChatMessage("tool", '{"ref":"title:movie:1"}', tool_name="get_title")
    assert done(events).sources == (TITLE_SOURCE,)
    assert (done(events).tool_rounds, done(events).tool_calls) == (1, 1)
    assert done(events).prompt_tokens == 200  # from the last of the two model calls


def test_several_calls_in_one_round_run_in_order_and_sources_are_deduplicated() -> None:
    calls = (
        ToolCall("get_title", {"title": "title:movie:1"}),
        ToolCall("get_cast", {"title": "title:movie:1"}),
        ToolCall("get_appearances", {"who": "character:1"}),
    )
    tools = ScriptedTools()
    events = turn(FakeChatModel([FakeReply(tool_calls=calls), FakeReply("Done.")]), tools=tools)
    assert [(step.round, step.tool) for step in steps(events)] == [
        (1, "get_title"),
        (1, "get_cast"),
        (1, "get_appearances"),
    ]
    assert [name for name, _ in tools.calls] == ["get_title", "get_cast", "get_appearances"]
    assert done(events).sources == (TITLE_SOURCE, CHARACTER_SOURCE)
    assert (done(events).tool_rounds, done(events).tool_calls) == (1, 3)


def test_tool_error_goes_back_to_the_model_and_the_turn_continues() -> None:  # Review Focus 2
    model = FakeChatModel([call_tool("get_titel", title="x"), FakeReply("Sorry.")])
    events = turn(model)
    [step] = steps(events)
    assert not step.ok and step.summary == "error: Unknown tool 'get_titel'."
    tool_message = model.calls[1].messages[-1]
    assert json.loads(tool_message.content) == {"error": "Unknown tool 'get_titel'."}
    assert done(events).answer == "Sorry."


def test_round_cap_forces_an_answer_and_marks_it_incomplete() -> None:  # Review Focus 3
    model = FakeChatModel(
        [call_tool("search", query="x")] * MAX_TOOL_ROUNDS + [FakeReply("Partial answer.")]
    )
    result = done(turn(model))
    assert result.incomplete and result.tool_rounds == MAX_TOOL_ROUNDS == 6
    assert result.answer == "Partial answer.\n\n" + INCOMPLETE_NOTE
    assert all(call.tool_names for call in model.calls[:6])
    assert model.calls[6].tool_names == []
    assert model.calls[6].messages[-1] == ChatMessage("user", LIMIT_INSTRUCTION)


def test_tool_calls_after_the_cap_are_ignored() -> None:  # Review Focus 3
    tools = ScriptedTools()
    model = FakeChatModel([call_tool("search", query="x")] * (MAX_TOOL_ROUNDS + 1))
    result = done(turn(model, tools=tools))
    assert len(tools.calls) == MAX_TOOL_ROUNDS
    assert result.answer == EMPTY_ANSWER + "\n\n" + INCOMPLETE_NOTE


def test_empty_answer_gets_fallback_text() -> None:  # Review Focus 4
    assert done(turn(FakeChatModel([FakeReply("")]))).answer == EMPTY_ANSWER
    assert done(turn(FakeChatModel([FakeReply("  ")]))).answer.endswith(EMPTY_ANSWER)


def test_text_before_a_tool_call_is_shown_but_not_sent_back() -> None:
    model = FakeChatModel(
        [
            FakeReply("Let me check.", (ToolCall("get_title", {"title": "title:movie:1"}),)),
            FakeReply("Done now."),
        ]
    )
    events = turn(model)
    assert answer_text(events) == done(events).answer == "Let me check.\n\nDone now."
    assert model.calls[1].messages[-2].content == ""


def test_history_is_trimmed_and_old_tool_messages_are_dropped() -> None:
    history: list[ChatMessage] = []
    for number in range(8):
        history.append(ChatMessage("user", f"Q{number}"))
        if number == 5:
            history.append(ChatMessage("assistant", "", (ToolCall("search", {"query": "x"}),)))
            history.append(ChatMessage("tool", "{}", tool_name="search"))
        history.append(ChatMessage("assistant", f"A{number}"))

    model = FakeChatModel([FakeReply("Hi.")])
    turn(model, "Q8", history)
    sent = model.calls[0].messages
    assert len(sent) == 14
    assert sent[0].role == "system"
    assert [message.content for message in sent[1:]] == [
        "Q2",
        "A2",
        "Q3",
        "A3",
        "Q4",
        "A4",
        "Q5",
        "A5",
        "Q6",
        "A6",
        "Q7",
        "A7",
        "Q8",
    ]


def test_trim_history_keeps_everything_when_short() -> None:
    history = [ChatMessage("user", "Q0"), ChatMessage("assistant", "A0")]
    assert trim_history(history, max_turns=3) == history
    assert trim_history(history, max_turns=0) == []


def test_system_prompt_states_the_rules_and_todays_date() -> None:
    model = FakeChatModel([FakeReply("Hi.")])
    turn(model)
    prompt = model.calls[0].messages[0]
    assert prompt.role == "system" and prompt.content.startswith("You are MCU Guide.")
    assert "Today's date is 2026-12-02." in prompt.content
    assert "prefer the MCU" in prompt.content
    assert model.calls[0].tool_names == [d["function"]["name"] for d in TOOL_DEFINITIONS]


def test_model_error_propagates() -> None:
    with pytest.raises(ChatModelError, match="down"):
        turn(FakeChatModel([], fail=ChatModelError("down")))


def test_events_serialize_to_json() -> None:
    step = ToolStep(1, "search", {"query": "x"}, "no matches", True, 12)
    finished = TurnDone("x", (TITLE_SOURCE,), False, 1, 1, 812, 1.5)
    events: list[AgentEvent] = [step, AnswerDelta("x"), finished]
    sent = [json.loads(json.dumps(event_payload(event))) for event in events]
    assert sent[1] == {"type": "answer_delta", "text": "x"}
    assert sent[0] == {
        "type": "step",
        "round": 1,
        "tool": "search",
        "arguments": {"query": "x"},
        "summary": "no matches",
        "ok": True,
        "duration_ms": 12,
    }
    assert sent[2]["type"] == "done"
    assert sent[2]["sources"] == [
        {"ref": "title:movie:1", "label": "Copper Falcon (2008 movie, MCU)", "url": None}
    ]


def test_turn_end_to_end_with_real_tools(catalog_session: Session) -> None:
    toolbox = Toolbox(catalog_session, FakeEmbedder(dimensions=3))
    model = FakeChatModel(
        [
            call_tool("search", query="Copper Falcon Returns"),
            call_tool("get_cast", title="title:movie:2"),
            FakeReply("Mira Vale, played by Rowan Pike and Ellis Thorne."),
        ]
    )
    events = turn(model, "Who is in Copper Falcon Returns?", tools=toolbox)
    assert [(step.tool, step.ok) for step in steps(events)] == [
        ("search", True),
        ("get_cast", True),
    ]
    assert "title:movie:2" in model.calls[1].messages[-1].content
    assert "Rowan Pike" in model.calls[2].messages[-1].content
    assert done(events).sources == (
        Source("title:movie:2", "Copper Falcon Returns (2010 movie, MCU)"),
    )
