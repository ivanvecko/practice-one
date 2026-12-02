"""The terminal chat, with scripted turns and input (no model, no database)."""

import io
from collections.abc import Generator, Sequence
from dataclasses import dataclass, field

from mcu_guide.agent.events import AgentEvent, AnswerDelta, Source, ToolStep, TurnDone
from mcu_guide.agent.model import ChatMessage, ChatModelError
from mcu_guide.agent.terminal import run_chat

TITLE_SOURCE = Source("title:movie:1", "Copper Falcon (2008 movie, MCU)")
WIKI_SOURCE = Source(
    "wiki:2",
    "Wikipedia: Copper Falcon (2008 film) — Plot",
    "https://wikipedia.test/wiki/Copper_Falcon_(2008_film)",
)
STEP = ToolStep(
    1, "get_title", {"title": "title:movie:1"}, "Copper Falcon (2008 movie, MCU)", True, 9
)
FAILED_STEP = ToolStep(1, "get_titel", {}, "error: Unknown tool 'get_titel'.", False, 1)
DONE = TurnDone("In 2008.", (TITLE_SOURCE,), False, 1, 1, 812, 2.345)
UNREACHABLE = ChatModelError(
    "Ollama is not reachable at http://localhost:11434. Start it with `brew services start ollama`."
)

# One turn's script: events to yield, and an exception to raise at that point.
Script = list[AgentEvent | BaseException]


def answer(text: str, *sources: Source) -> Script:
    return [AnswerDelta(text), TurnDone(text, sources, False, 0, 0, 100, 0.5)]


@dataclass
class ScriptedTurns:
    """A TurnRunner that plays one script per question and records what it was given."""

    scripts: list[Script]
    histories: list[list[ChatMessage]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)

    def __call__(self, history: Sequence[ChatMessage], question: str) -> Generator[AgentEvent]:
        self.histories.append(list(history))
        self.questions.append(question)
        for item in self.scripts.pop(0):
            if isinstance(item, BaseException):
                raise item
            yield item


def chat_with(lines: list[str | BaseException], *scripts: Script) -> tuple[str, ScriptedTurns]:
    """Runs the chat on `lines` as typed input (then end of input), and returns what it
    printed, prompts included, and the scripted turns."""
    turns = ScriptedTurns(list(scripts))
    out = io.StringIO()
    typed = iter(lines)

    def read_line(prompt: str) -> str:
        out.write(prompt)
        line = next(typed, EOFError())
        if isinstance(line, BaseException):
            raise line
        return line

    run_chat(turns, "fake-chat", read_line, out)
    return out.getvalue(), turns


def test_chat_greets_with_the_model_and_the_commands() -> None:
    output, _ = chat_with([])
    assert output.startswith(
        "MCU Guide chat (fake-chat). Ask about Marvel movies and shows. "
        "/new starts over, /quit or Ctrl-D leaves.\n"
    )


def test_chat_shows_steps_streams_answer_and_lists_sources() -> None:
    script: Script = [STEP, FAILED_STEP, AnswerDelta("In "), AnswerDelta("2008."), DONE]
    output, turns = chat_with(["When did Copper Falcon come out?"], script)
    assert turns.questions == ["When did Copper Falcon come out?"]
    assert '  · get_title {"title":"title:movie:1"} → Copper Falcon (2008 movie, MCU)\n' in output
    assert "  ✗ get_titel {} → error: Unknown tool 'get_titel'.\n" in output
    assert "guide> In 2008.\n" in output
    assert "  Sources:\n   - Copper Falcon (2008 movie, MCU) [title:movie:1]\n" in output
    assert "  (1 tool round, 2.3s, prompt 812 tokens)\n" in output
    assert "CC BY-SA" not in output


def test_answer_without_tools_says_so_and_has_no_sources() -> None:
    output, _ = chat_with(["Hi"], answer("Hello."))
    assert "guide> Hello.\n  (no tools used, 0.5s, prompt 100 tokens)\n" in output
    assert "Sources" not in output


def test_wikipedia_sources_get_the_licence_line() -> None:
    output, _ = chat_with(["How does Mira escape?"], answer("In a suit.", WIKI_SOURCE))
    assert (
        "   - Wikipedia: Copper Falcon (2008 film) — Plot [wiki:2]\n"
        "   Wikipedia text is CC BY-SA.\n"
    ) in output


def test_history_grows_by_question_and_answer_and_new_clears_it() -> None:
    output, turns = chat_with(
        ["First?", "Second?", "/new", "Third?"],
        answer("One."),
        answer("Two."),
        answer("Three."),
    )
    assert turns.histories == [
        [],
        [ChatMessage("user", "First?"), ChatMessage("assistant", "One.")],
        [],
    ]
    assert "Started a new chat.\n" in output


def test_quit_end_of_input_and_ctrl_c_at_the_prompt_leave() -> None:
    endings: list[list[str | BaseException]] = [
        ["/quit", "Never asked?"],
        [],
        [KeyboardInterrupt(), "Never asked?"],
    ]
    for lines in endings:
        _, turns = chat_with(lines)
        assert turns.questions == []


def test_empty_lines_are_skipped() -> None:
    _, turns = chat_with(["", "   ", "Hi"], answer("Hello."))
    assert turns.questions == ["Hi"]


def test_model_error_keeps_chat_open_and_history_clean() -> None:  # Review Focus 5
    output, turns = chat_with(
        ["First?", "Second?"],
        [STEP, AnswerDelta("Partly"), UNREACHABLE],
        answer("Two."),
    )
    assert "guide> Partly\nChat model error: Ollama is not reachable" in output
    assert turns.histories[1] == []
    assert "guide> Two." in output


def test_ctrl_c_during_an_answer_stops_only_that_turn() -> None:
    output, turns = chat_with(
        ["First?", "Second?"],
        [AnswerDelta("In "), KeyboardInterrupt()],
        answer("Two."),
    )
    assert "guide> In \n(stopped)\n" in output
    assert turns.histories[1] == []
    assert "guide> Two." in output
