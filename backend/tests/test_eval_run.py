"""Running one eval case through the real loop, with a fake model (no Ollama)."""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from mcu_guide.agent.loop import MAX_CALLS_PER_ROUND, NO_ROOM
from mcu_guide.agent.model import ChatModelError, ToolCall
from mcu_guide.agent.tools import TOOL_DEFINITIONS, Toolbox, ToolResult
from mcu_guide.evaluation.names import build_name_index, load_name_index
from mcu_guide.evaluation.questions import Question, Turn
from mcu_guide.evaluation.run import RecordingTools, history_messages, run_case, run_eval
from tests.fakes.chat_model import FakeChatModel, FakeReply, call_tool
from tests.fakes.embedder import FakeEmbedder

TODAY = date(2026, 12, 2)


def ask(text: str, *history: Turn) -> Question:
    return Question(
        id="q", question=text, category="lookup", origin="claude", facts=("x",), history=history
    )


@dataclass
class FixedTools:
    """Real tool definitions, and the same result for every call."""

    content: str
    calls: list[str] = field(default_factory=list)

    @property
    def definitions(self) -> Sequence[Mapping[str, Any]]:
        return TOOL_DEFINITIONS

    def run(self, name: str, arguments: Mapping[str, Any]) -> ToolResult:
        self.calls.append(name)
        return ToolResult(self.content, f"fixed {len(self.calls)}")


def test_run_case_records_steps_results_and_answer(catalog_session: Session) -> None:
    model = FakeChatModel(
        [call_tool("get_title", title="Copper Falcon Returns"), FakeReply("It came out in 2010.")]
    )
    tools = Toolbox(catalog_session, FakeEmbedder(dimensions=3), TODAY)
    record = run_case(model, tools, ask("When did Copper Falcon Returns come out?"), TODAY)
    assert record.answer == "It came out in 2010."
    [step] = record.steps
    assert (step.round, step.tool, step.arguments, step.ok) == (
        1,
        "get_title",
        {"title": "Copper Falcon Returns"},
        True,
    )
    assert step.result is not None and '"ref":"title:movie:2"' in step.result
    assert record.seen_results == (step.result,)
    assert record.sources[0].ref == "title:movie:2"
    assert (record.tool_rounds, record.tool_calls, record.error) == (1, 1, None)
    assert record.prompt_tokens == 200 and record.duration_s >= 0


def test_history_goes_before_the_question() -> None:
    model = FakeChatModel([FakeReply("In 2010.")] * 2)  # the second answers the check (NUDGE)
    question = ask(
        "And the second one?",
        Turn(question="When did Copper Falcon come out?", answer="In 2008."),
        Turn(question="Who directed it?", answer="Dana Example."),
    )
    run_case(model, FixedTools("{}"), question, TODAY)
    messages = model.calls[0].messages
    # The loop puts the earlier turns into the system prompt's digest (stage 5, round 1).
    assert [message.role for message in messages] == ["system", "user"]
    assert "User: When did Copper Falcon come out?\nYou: In 2008." in messages[0].content
    assert "User: Who directed it?\nYou: Dana Example." in messages[0].content
    assert messages[-1].content == "And the second one?"


def test_history_messages_are_question_and_answer_pairs() -> None:
    question = ask("Q3", Turn(question="Q1", answer="A1"))
    assert [(m.role, m.content) for m in history_messages(question)] == [
        ("user", "Q1"),
        ("assistant", "A1"),
    ]


def test_refused_calls_have_no_result() -> None:
    # The loop runs at most MAX_CALLS_PER_ROUND calls of one reply; the rest are refused.
    calls = tuple(ToolCall("search", {"query": str(n)}) for n in range(MAX_CALLS_PER_ROUND + 1))
    model = FakeChatModel([FakeReply(tool_calls=calls), FakeReply("Done.")])
    record = run_case(model, FixedTools('{"matches":[]}'), ask("Q"), TODAY)
    assert [step.result for step in record.steps] == ['{"matches":[]}'] * MAX_CALLS_PER_ROUND + [
        None
    ]
    assert record.seen_results == ('{"matches":[]}',) * MAX_CALLS_PER_ROUND


def test_left_out_results_have_no_result() -> None:
    # 3,000 characters (about 1,000 tokens) don't fit next to a 1,024-token reply in 2,000.
    model = FakeChatModel(
        [call_tool("search", query="x"), FakeReply("Done.")], context_tokens=2_000
    )
    record = run_case(model, FixedTools("x" * 3_000), ask("Q"), TODAY)
    [step] = record.steps
    assert step.summary == f"error: {NO_ROOM}"
    assert step.result is None
    assert record.seen_results == ()


def test_model_error_is_recorded_on_the_run() -> None:
    model = FakeChatModel([], fail=ChatModelError("Ollama is not reachable"))
    record = run_case(model, FixedTools("{}"), ask("Q"), TODAY)
    assert record.error == "Ollama is not reachable"
    assert (record.answer, record.steps, record.tool_calls) == ("", (), 0)


def test_recording_tools_hand_back_the_last_result_once() -> None:
    recorder = RecordingTools(FixedTools("{}"))
    assert recorder.definitions == TOOL_DEFINITIONS
    assert recorder.take_last() is None
    result = recorder.run("search", {"query": "x"})
    assert recorder.take_last() == result
    assert recorder.take_last() is None


@dataclass
class ClosingFake(FakeChatModel):
    """A fake model that remembers being closed."""

    closed: bool = False

    def close(self) -> None:
        self.closed = True


FALCON = Question(
    id="a",
    question="When did Copper Falcon Returns come out?",
    category="lookup",
    origin="claude",
    facts=("2010",),
)
MIRA = Question(
    id="b",
    question="Who plays Mira Vale?",
    category="multi_step",
    origin="claude",
    facts=("Rowan Pike",),
)


def eval_parts(catalog_session: Session) -> tuple[list[ClosingFake], list[int], Any]:
    """A model factory that records seeds and models, and a tools opener over the catalog."""
    models: list[ClosingFake] = []
    seeds: list[int] = []

    def make_model(seed: int) -> ClosingFake:
        seeds.append(seed)
        # Each answer twice: the loop sends a first answer without tools back once to be
        # checked (NUDGE), and the fake answers the same again.
        model = ClosingFake(
            [FakeReply("It came out in 2010.")] * 2 + [FakeReply("Rowan Pike plays her.")] * 2
        )
        models.append(model)
        return model

    @contextmanager
    def open_tools() -> Iterator[Toolbox]:
        yield Toolbox(catalog_session, FakeEmbedder(dimensions=3), TODAY)

    return models, seeds, (make_model, open_tools)


def test_run_eval_goes_seed_by_seed_and_yields_graded_results(catalog_session: Session) -> None:
    models, seeds, (make_model, open_tools) = eval_parts(catalog_session)
    names = load_name_index(catalog_session)
    results = list(run_eval([FALCON, MIRA], TODAY, (1, 2), make_model, open_tools, names))
    assert [(result.question.id, result.seed) for result in results] == [
        ("a", 1),
        ("b", 1),
        ("a", 2),
        ("b", 2),
    ]
    assert seeds == [1, 2]
    assert all(model.closed for model in models)
    assert all(result.grade.passed for result in results)
    assert results[0].grade.no_tools  # the fake answered without tools


def test_run_eval_closes_the_model_when_stopped_early(catalog_session: Session) -> None:
    models, _, (make_model, open_tools) = eval_parts(catalog_session)
    results = run_eval([FALCON, MIRA], TODAY, (1, 2), make_model, open_tools, build_name_index([]))
    next(results)
    results.close()  # what happens to the generator when Ctrl-C stops the eval
    assert [model.closed for model in models] == [True]
