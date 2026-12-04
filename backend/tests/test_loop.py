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
    ANSWER_NOW,
    CUT_OFF_NOTE,
    EMPTY_ANSWER,
    FULL_CONTEXT_NOTE,
    INCOMPLETE_NOTE,
    MAX_CALLS_PER_ROUND,
    MAX_TOOL_ROUNDS,
    ToolRunner,
    run_turn,
    trim_history,
)
from mcu_guide.agent.model import ChatMessage, ChatModelError, ToolCall
from mcu_guide.agent.prompt import EARLIER_HEADING, SYSTEM_PROMPT, system_prompt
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


@dataclass
class SizedTools:
    """Real tool definitions, and for every call a result of exactly `size` characters
    with a source of its own."""

    size: int
    calls: list[str] = field(default_factory=list)

    @property
    def definitions(self) -> Sequence[Mapping[str, Any]]:
        return TOOL_DEFINITIONS

    def run(self, name: str, arguments: Mapping[str, Any]) -> ToolResult:
        self.calls.append(name)
        number = len(self.calls)
        content = '{"text":"' + "x" * (self.size - 11) + '"}'
        assert len(content) == self.size
        return ToolResult(content, f"passage {number}", (Source(f"wiki:{number}", "Passage"),))


def turn(
    model: FakeChatModel,
    question: str = "Q",
    history: Sequence[ChatMessage] = (),
    tools: ToolRunner | None = None,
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
        [call_tool("get_title", title="Copper Falcon"), FakeReply("It came out in 2008.")]
    )
    events = turn(model, "When did Copper Falcon come out?")
    [step] = steps(events)
    assert (step.round, step.tool, step.arguments, step.summary, step.ok) == (
        1,
        "get_title",
        {"title": "Copper Falcon"},
        "Copper Falcon (2008 movie, MCU)",
        True,
    )
    assert step.duration_ms >= 0
    second = model.calls[1].messages
    assert second[-2] == ChatMessage(
        "assistant", "", (ToolCall("get_title", {"title": "Copper Falcon"}),)
    )
    assert second[-1] == ChatMessage("tool", '{"ref":"title:movie:1"}', tool_name="get_title")
    assert done(events).sources == (TITLE_SOURCE,)
    assert (done(events).tool_rounds, done(events).tool_calls) == (1, 1)
    assert done(events).prompt_tokens == 200  # from the last of the two model calls


def test_several_calls_in_one_round_run_in_order_and_sources_are_deduplicated() -> None:
    calls = (
        ToolCall("get_title", {"title": "Copper Falcon"}),
        ToolCall("get_cast", {"title": "Copper Falcon"}),
        ToolCall("get_appearances", {"who": "Mira Vale"}),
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
    assert len(model.calls) == 7
    # The note repeats the question: after thousands of tokens of results, qwen3:8b
    # otherwise often answered an earlier question from the history instead (3 of 4 runs).
    assert json.loads(model.calls[6].messages[-1].content) == {"note": ANSWER_NOW, "question": "Q"}


def test_round_cap_only_adds_to_the_end_of_the_prompt() -> None:  # Review Focus 3
    # Ollama reuses its cache for the part of a prompt it has already read. A new user
    # message (qwen3's /no_think moves to the last one) or leaving out the tool definitions
    # changes the prompt early on, and the last call then re-reads all of it: 45 s for a
    # 9,000-token turn on an M1 Pro, instead of under a second.
    model = FakeChatModel(
        [call_tool("search", query="x")] * MAX_TOOL_ROUNDS + [FakeReply("Partial answer.")]
    )
    turn(model)
    last_round, final = model.calls[5], model.calls[6]
    assert final.tool_names == last_round.tool_names
    assert final.messages[: len(last_round.messages)] == last_round.messages
    added = final.messages[len(last_round.messages) :]
    assert [message.role for message in added] == ["assistant", "tool", "tool"]
    assert added[-1].tool_name == "search"
    assert json.loads(added[-1].content) == {"note": ANSWER_NOW, "question": "Q"}


def test_tool_calls_after_the_cap_are_ignored() -> None:  # Review Focus 3
    tools = ScriptedTools()
    model = FakeChatModel([call_tool("search", query="x")] * (MAX_TOOL_ROUNDS + 1))
    result = done(turn(model, tools=tools))
    assert len(tools.calls) == MAX_TOOL_ROUNDS
    assert result.answer == EMPTY_ANSWER + "\n\n" + INCOMPLETE_NOTE


# --- The context budget ------------------------------------------------------------------
# A prompt longer than the model's context isn't refused: Ollama silently drops the oldest
# messages, the question first, and the model answers something else. So the loop keeps
# every turn inside the context, with room left for the answer.
# With a 4,000-token context the results may fill the prompt up to 4,000 - 1,024 = 2,976
# tokens, less about 40 for the closing note. A result of 3,000 characters counts as 1,000
# tokens (3 characters a token).


def test_a_result_that_would_overflow_the_context_is_left_out() -> None:
    plot = ToolCall("search_plots", {"question": "q"})
    model = FakeChatModel(
        [FakeReply(tool_calls=(plot, plot, plot)), FakeReply("Partial answer.")],
        context_tokens=4_000,
    )
    tools = SizedTools(size=3_000)
    events = turn(model, tools=tools)
    # The first call read 100 tokens (the fake's count): 100 + 1,000 + 1,000 fit, and the
    # third 1,000 doesn't.
    assert [(step.ok, step.summary.startswith("error: Left out")) for step in steps(events)] == [
        (True, False),
        (True, False),
        (False, True),
    ]
    sent = model.calls[1].messages
    assert json.loads(sent[-2].content)["error"].startswith("Left out: no room left")
    assert json.loads(sent[-1].content) == {"note": ANSWER_NOW, "question": "Q"}
    result = done(events)
    assert result.sources == (Source("wiki:1", "Passage"), Source("wiki:2", "Passage"))
    assert result.incomplete
    assert result.answer == "Partial answer.\n\n" + FULL_CONTEXT_NOTE


def test_the_budget_starts_from_the_prompt_size_the_model_reports() -> None:
    # The model read 2,500 tokens, so even one 1,000-token result doesn't fit. After that
    # no more tools run, even if the model asks for them.
    model = FakeChatModel(
        [
            FakeReply(
                tool_calls=(ToolCall("search_plots", {"question": "q"}),), prompt_tokens=2_500
            ),
            call_tool("search", query="x"),
        ],
        context_tokens=4_000,
    )
    tools = SizedTools(size=3_000)
    result = done(turn(model, tools=tools))
    assert tools.calls == ["search_plots"]
    assert len(model.calls) == 2
    assert result.incomplete and result.sources == ()
    assert result.answer == EMPTY_ANSWER + "\n\n" + FULL_CONTEXT_NOTE


def test_the_budget_keeps_room_for_the_whole_reply() -> None:
    # A model that may write 2,000 tokens (for example with thinking on) leaves only
    # 2,000 of its 4,000 for the prompt: 100 + 1,000 fits, a second 1,000 doesn't.
    plot = ToolCall("search_plots", {"question": "q"})
    model = FakeChatModel(
        [FakeReply(tool_calls=(plot, plot)), FakeReply("Partial answer.")],
        context_tokens=4_000,
        reply_tokens=2_000,
    )
    events = turn(model, tools=SizedTools(size=3_000))
    assert [step.ok for step in steps(events)] == [True, False]
    assert done(events).answer == "Partial answer.\n\n" + FULL_CONTEXT_NOTE


def test_the_budget_keeps_room_to_repeat_the_question() -> None:
    # The closing note repeats the question, so a long question leaves less room for
    # results: this one takes about 1,000 tokens, so 100 + 1,000 fits and a second 1,000
    # doesn't.
    plot = ToolCall("search_plots", {"question": "q"})
    model = FakeChatModel(
        [FakeReply(tool_calls=(plot, plot)), FakeReply("Partial answer.")], context_tokens=4_000
    )
    events = turn(model, question="x" * 3_000, tools=SizedTools(size=3_000))
    assert [step.ok for step in steps(events)] == [True, False]


def test_at_most_four_calls_run_in_one_round() -> None:
    tools = ScriptedTools()
    model = FakeChatModel(
        [FakeReply(tool_calls=(ToolCall("search", {"query": "x"}),) * 5), FakeReply("Done.")]
    )
    events = turn(model, tools=tools)
    assert len(tools.calls) == MAX_CALLS_PER_ROUND == 4
    fifth = steps(events)[4]
    assert not fifth.ok and fifth.summary.startswith("error: Not run: at most 4 tool calls")
    assert done(events).answer == "Done."


def test_an_answer_cut_off_at_the_length_limit_says_so() -> None:
    model = FakeChatModel([FakeReply("Thor ends with Loki", cut_off=True)])
    events = turn(model)
    result = done(events)
    assert result.answer == "Thor ends with Loki\n\n" + CUT_OFF_NOTE
    assert answer_text(events) == result.answer  # the note is streamed too
    assert result.incomplete


def test_empty_answer_gets_fallback_text() -> None:  # Review Focus 4
    assert done(turn(FakeChatModel([FakeReply("")]))).answer == EMPTY_ANSWER
    assert done(turn(FakeChatModel([FakeReply("  ")]))).answer.endswith(EMPTY_ANSWER)


def test_text_before_a_tool_call_is_shown_but_not_sent_back() -> None:
    model = FakeChatModel(
        [
            FakeReply("Let me check.", (ToolCall("get_title", {"title": "Copper Falcon"}),)),
            FakeReply("Done now."),
        ]
    )
    events = turn(model)
    assert answer_text(events) == done(events).answer == "Let me check.\n\nDone now."
    assert model.calls[1].messages[-2].content == ""


def test_text_before_a_tool_call_streams_before_the_tool_runs() -> None:
    model = FakeChatModel(
        [
            FakeReply("Let me check.", (ToolCall("get_title", {"title": "Copper Falcon"}),)),
            FakeReply("Done now."),
        ]
    )
    events = turn(model)
    # Its text comes in the pieces the model sent, before the tool runs.
    kinds = [
        event.text if isinstance(event, AnswerDelta) else type(event).__name__ for event in events
    ]
    assert kinds == ["Let me", " check.", "ToolStep", "\n\n", "Done", " now.", "TurnDone"]
    assert len(model.calls) == 2


@dataclass
class ResultTools:
    """Real tool definitions, and the result given here for each tool name."""

    results: dict[str, ToolResult]
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    @property
    def definitions(self) -> Sequence[Mapping[str, Any]]:
        return TOOL_DEFINITIONS

    def run(self, name: str, arguments: Mapping[str, Any]) -> ToolResult:
        self.calls.append((name, dict(arguments)))
        return self.results[name]


FOUND_FALCON = ToolResult('{"matches":[{"ref":"title:movie:1"}]}', "1 match")
FALCON_DETAILS = ToolResult('{"ref":"title:movie:1"}', TITLE_SOURCE.label, (TITLE_SOURCE,))
NO_PASSAGES = ToolResult('{"passages":[]}', "no passages")


def test_a_ref_the_model_has_not_seen_is_refused() -> None:
    tools = ResultTools({"get_title": FALCON_DETAILS})
    model = FakeChatModel([call_tool("get_title", title="title:movie:1"), FakeReply("Sorry.")])
    [step] = steps(turn(model, tools=tools))
    assert tools.calls == []
    assert not step.ok
    refusal = model.calls[1].messages[-1]
    assert refusal.role == "tool"
    assert "title:movie:1" in refusal.content and "search" in refusal.content


def test_an_unseen_ref_inside_a_list_is_refused() -> None:
    tools = ResultTools({"search_plots": NO_PASSAGES})
    model = FakeChatModel(
        [call_tool("search_plots", question="q", titles=["title:movie:9"]), FakeReply("No.")]
    )
    [step] = steps(turn(model, tools=tools))
    assert tools.calls == [] and not step.ok
    assert "title:movie:9" in model.calls[1].messages[-1].content


def test_a_refused_ref_stays_unseen() -> None:
    # The refusal names the guessed ref. That doesn't make it a ref a tool gave: a retry,
    # in the same reply or the next one, is refused too (found by the stage 5 review).
    tools = ResultTools({"get_title": FALCON_DETAILS, "get_cast": FALCON_DETAILS})
    guess = ToolCall("get_title", {"title": "title:movie:3"})
    model = FakeChatModel(
        [
            FakeReply(tool_calls=(guess, ToolCall("get_cast", {"title": "title:movie:3"}))),
            FakeReply(tool_calls=(guess,)),
            FakeReply("Sorry."),
        ]
    )
    events = turn(model, tools=tools)
    assert tools.calls == []
    assert [step.ok for step in steps(events)] == [False, False, False]


def test_a_ref_echoed_from_the_calls_own_arguments_stays_unseen() -> None:
    # A guessed ref inside a name isn't a ref, so the call runs, and the tool's "not found"
    # error quotes the name back. The guess must not become seen through that echo, but a
    # candidate the error lists is fine (found by the PR #5 review).
    not_found = ToolResult(
        '{"error":"Nothing is named exactly \'Iron Man (title:movie:3)\'. '
        'Closest matches: title:movie:1 Copper Falcon (2008 movie, MCU)."}',
        "error: nothing is named exactly that",
        ok=False,
    )
    tools = ResultTools({"get_title": not_found})
    model = FakeChatModel(
        [
            call_tool("get_title", title="Iron Man (title:movie:3)"),
            FakeReply(
                tool_calls=(
                    ToolCall("get_title", {"title": "title:movie:3"}),
                    ToolCall("get_title", {"title": "title:movie:1"}),
                )
            ),
            FakeReply("Sorry."),
        ]
    )
    events = turn(model, tools=tools)
    assert steps(events)[1].summary.startswith("error: Not run: title:movie:3 didn't come")
    assert tools.calls == [
        ("get_title", {"title": "Iron Man (title:movie:3)"}),
        ("get_title", {"title": "title:movie:1"}),
    ]


def test_a_ref_from_an_earlier_result_is_accepted() -> None:
    tools = ResultTools({"search": FOUND_FALCON, "get_title": FALCON_DETAILS})
    model = FakeChatModel(
        [
            call_tool("search", query="falcon"),
            call_tool("get_title", title="title:movie:1"),
            FakeReply("2008."),
        ]
    )
    events = turn(model, tools=tools)
    assert [name for name, _ in tools.calls] == ["search", "get_title"]
    assert all(step.ok for step in steps(events))


def test_a_seen_ref_is_accepted_with_brackets_or_quotes() -> None:  # Review Focus 2
    tools = ResultTools({"search": FOUND_FALCON, "search_plots": NO_PASSAGES})
    model = FakeChatModel(
        [
            call_tool("search", query="falcon"),
            call_tool("search_plots", question="q", titles=['["title:movie:1"]']),
            FakeReply("Nothing."),
        ]
    )
    turn(model, tools=tools)
    assert [name for name, _ in tools.calls] == ["search", "search_plots"]


def test_refs_in_an_error_result_count_as_seen() -> None:  # Review Focus 3
    ambiguous = ToolResult(
        '{"error":"Several titles match: title:movie:1 X, title:movie:2 Y"}',
        "error: several titles match",
        ok=False,
    )
    tools = ResultTools({"get_title": ambiguous})
    model = FakeChatModel(
        [
            call_tool("get_title", title="Copper"),
            call_tool("get_title", title="title:movie:2"),
            FakeReply("Done."),
        ]
    )
    turn(model, tools=tools)
    assert tools.calls == [
        ("get_title", {"title": "Copper"}),
        ("get_title", {"title": "title:movie:2"}),
    ]


def test_names_are_never_refused() -> None:
    tools = ResultTools({"get_title": FALCON_DETAILS})
    turn(
        FakeChatModel([call_tool("get_title", title="Copper Falcon"), FakeReply("2008.")]),
        tools=tools,
    )
    assert tools.calls == [("get_title", {"title": "Copper Falcon"})]


def test_a_ref_in_the_question_counts_as_seen() -> None:
    tools = ResultTools({"get_title": FALCON_DETAILS})
    model = FakeChatModel([call_tool("get_title", title="title:movie:1"), FakeReply("2008.")])
    turn(model, "What is title:movie:1?", tools=tools)
    assert tools.calls == [("get_title", {"title": "title:movie:1"})]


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
    # The earlier turns are a digest in the question's message, not messages of their own.
    assert [message.role for message in sent] == ["system", "user"]
    lines = sent[1].content.splitlines()
    digest = lines[lines.index(EARLIER_HEADING) + 1 : lines.index("New question: Q8")]
    expected = [(f"User: Q{number}", f"You: A{number}") for number in range(2, 8)]
    assert digest == [line for pair in expected for line in pair] + [""]
    assert "{}" not in sent[1].content  # the old tool result stays out


def test_earlier_turns_go_before_the_question_in_its_message() -> None:  # Review Focus 1
    history = [
        ChatMessage("user", "When did Copper Falcon come out?"),
        ChatMessage("assistant", "In 2008."),
        ChatMessage("user", "Who played Mira Vale?"),
        ChatMessage("assistant", "Ada Stone."),
    ]
    model = FakeChatModel([FakeReply("Two more.")])
    turn(model, "Which other movies is she in?", history)
    sent = model.calls[0].messages
    assert [message.role for message in sent] == ["system", "user"]
    assert sent[0].content == system_prompt(TODAY)
    assert sent[1].content == "\n".join(
        [
            EARLIER_HEADING,
            "User: When did Copper Falcon come out?",
            "You: In 2008.",
            "User: Who played Mira Vale?",
            "You: Ada Stone.",
            "",
            "New question: Which other movies is she in?",
        ]
    )


def test_the_system_prompt_is_the_same_with_or_without_history() -> None:
    # qwen3's template puts the tool list after the system prompt. A system prompt that
    # changed every turn would make Ollama read the tool list again on every follow-up
    # (about 3.5 s on the owner's Mac, measured in the PR #5 review).
    alone = FakeChatModel([FakeReply("Hi.")])
    turn(alone, "Q1")
    following = FakeChatModel([FakeReply("Hi.")])
    turn(following, "Q2", [ChatMessage("user", "Q1"), ChatMessage("assistant", "A1")])
    assert following.calls[0].messages[0] == alone.calls[0].messages[0]


def test_without_history_the_question_is_sent_alone() -> None:
    model = FakeChatModel([FakeReply("Hi.")])
    turn(model, "Who played Mira Vale?")
    assert model.calls[0].messages[1] == ChatMessage("user", "Who played Mira Vale?")
    assert system_prompt(TODAY) == SYSTEM_PROMPT.format(today="2026-12-02")


def test_a_ref_in_an_earlier_turn_is_not_seen() -> None:
    # The digest is part of the question's message, but only the question itself counts:
    # earlier turns' results are gone, so their refs must be looked up again.
    tools = ResultTools({"get_title": FALCON_DETAILS})
    history = [ChatMessage("user", "Q1"), ChatMessage("assistant", "That is title:movie:1.")]
    model = FakeChatModel([call_tool("get_title", title="title:movie:1"), FakeReply("Sorry.")])
    [step] = steps(turn(model, "And its cast?", history, tools=tools))
    assert tools.calls == [] and not step.ok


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
    toolbox = Toolbox(catalog_session, FakeEmbedder(dimensions=3), TODAY)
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
