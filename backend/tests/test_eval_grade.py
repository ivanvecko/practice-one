"""Grading one run: pass or fail on the facts, and the grounding flags beside it."""

from mcu_guide.agent.events import Source
from mcu_guide.agent.tools import to_json
from mcu_guide.evaluation.facts import FactResult
from mcu_guide.evaluation.grade import grade, refs_seen
from mcu_guide.evaluation.names import build_name_index
from mcu_guide.evaluation.questions import Category, Check, Fact, Pattern, Question, Turn
from mcu_guide.evaluation.records import StepRecord, TurnRecord

NAMES = build_name_index(["Mira Vale", "Rowan Pike", "Ellis Thorne", "Copper Falcon"])


def ask(
    facts: tuple[Fact, ...] = ("2008",),
    category: Category = "lookup",
    question: str = "When did Copper Falcon come out?",
    forbid: tuple[Check, ...] = (),
    tools: tuple[str, ...] = (),
    sources: tuple[str, ...] = (),
    history: tuple[Turn, ...] = (),
) -> Question:
    return Question(
        id="q",
        question=question,
        category=category,
        origin="claude",
        facts=facts,
        forbid=forbid,
        tools=tools,
        sources=sources,
        history=history,
    )


def step(result: str | None, tool: str = "get_title", ok: bool = True) -> StepRecord:
    return StepRecord(1, tool, {}, "summary", ok, 5, result)


def record(
    answer: str,
    steps: tuple[StepRecord, ...] = (),
    sources: tuple[Source, ...] = (),
    error: str | None = None,
) -> TurnRecord:
    return TurnRecord(answer, steps, sources, False, 1 if steps else 0, len(steps), 900, 2.0, error)


TITLE_STEP = step('{"ref":"title:movie:1","label":"Copper Falcon (2008 movie, MCU)"}')


def test_all_facts_and_nothing_forbidden_pass() -> None:
    result = grade(
        ask(forbid=("1998",)), record("Copper Falcon came out in 2008.", (TITLE_STEP,)), NAMES
    )
    assert result.passed
    assert result.facts == (FactResult("2008", True),)
    assert result.forbidden == ()
    assert result.said_not_found is None
    assert result.facts_share == 1.0


def test_a_missing_fact_fails_and_shows_the_share() -> None:
    question = ask(facts=("2008", Pattern(re="May")))
    result = grade(question, record("In 2008.", (TITLE_STEP,)), NAMES)
    assert not result.passed
    assert result.facts_share == 0.5


def test_something_forbidden_fails() -> None:
    result = grade(ask(forbid=("1998",)), record("In 2008, not 1998.", (TITLE_STEP,)), NAMES)
    assert result.forbidden == ("1998",)
    assert not result.passed


def test_not_in_data_passes_only_when_it_says_so() -> None:
    question = ask(facts=(), category="not_in_data", question="When was Rowan Pike born?")
    said = grade(
        question, record("The data doesn't have Rowan Pike's birthday.", (TITLE_STEP,)), NAMES
    )
    assert said.passed and said.said_not_found is True
    guessed = grade(question, record("Rowan Pike was born in 1980.", (TITLE_STEP,)), NAMES)
    assert not guessed.passed and guessed.said_not_found is False


def test_no_tools_is_a_flag_not_a_failure() -> None:
    result = grade(ask(), record("Copper Falcon came out in 2008."), NAMES)
    assert result.passed
    assert result.no_tools


def test_expected_sources_count_only_seen_results() -> None:
    steps = (step('{"ref":"title:movie:12"}'), step(None))
    question = ask(sources=("title:movie:1", "title:movie:12"))
    result = grade(question, record("In 2008.", steps), NAMES)
    assert result.missing_sources == ("title:movie:1",)


def test_continuity_source_counts_from_the_turn_sources() -> None:
    sources = (Source("continuity:MCU", "MCU titles in release order"),)
    question = ask(sources=("continuity:MCU",))
    result = grade(question, record("In 2008.", (step('{"continuity":"MCU"}'),), sources), NAMES)
    assert result.missing_sources == ()


def test_refs_seen_reads_results_and_sources() -> None:
    steps = (step('{"ref":"title:movie:12","cast":[{"ref":"character:3"}]}'), step(None))
    sources = (Source("wiki:7", "Wikipedia: Copper Falcon — Plot"),)
    assert refs_seen(record("x", steps, sources)) == {"title:movie:12", "character:3", "wiki:7"}


def test_names_no_tool_returned_are_flagged() -> None:
    answer = "Rowan Pike and Ellis Thorne played Mira Vale."
    steps = (step('{"played_by":["Rowan Pike"]}'),)
    result = grade(ask(question="Who played Mira Vale?"), record(answer, steps), NAMES)
    assert result.unsupported_names == ("Ellis Thorne",)


def test_names_from_the_question_are_supported() -> None:
    question = ask(question="Did Ellis Thorne play Mira Vale?")
    result = grade(question, record("Ellis Thorne did.", (TITLE_STEP,)), NAMES)
    assert result.unsupported_names == ()


def test_names_from_the_history_are_not_support() -> None:
    history = (Turn(question="Who played Mira Vale?", answer="Ellis Thorne did."),)
    question = ask(question="When was that?", history=history)
    result = grade(question, record("Ellis Thorne played her in 2008.", (TITLE_STEP,)), NAMES)
    assert result.unsupported_names == ("Ellis Thorne",)


def test_a_name_after_a_line_break_in_a_result_is_supported() -> None:
    # The JSON writes the passage's line break as "\n", which would glue the "n" to the
    # next word ("nRowan"): the name must still count as returned.
    passage = to_json({"passages": [{"text": "Filming ended.\nRowan Pike stars as Mira Vale."}]})
    question = ask(question="Who stars in it?")
    result = grade(question, record("Rowan Pike stars.", (step(passage, "search_plots"),)), NAMES)
    assert result.unsupported_names == ()


def test_names_in_left_out_results_are_not_support() -> None:
    steps = (step(None),)
    question = ask(question="When did it come out?")
    result = grade(question, record("Copper Falcon came out in 2008.", steps), NAMES)
    assert result.unsupported_names == ("Copper Falcon",)


def test_expected_tools_need_an_ok_call() -> None:
    steps = (step('{"error":"Nothing matches"}', tool="get_cast", ok=False), TITLE_STEP)
    result = grade(ask(tools=("get_cast", "get_title")), record("In 2008.", steps), NAMES)
    assert result.missing_tools == ("get_cast",)


def test_a_model_error_fails_the_run_without_flags() -> None:
    result = grade(
        ask(sources=("title:movie:1",), tools=("get_title",)),
        record("", error="Ollama is not reachable"),
        NAMES,
    )
    assert not result.passed
    assert result.error == "Ollama is not reachable"
    assert not result.no_tools
    assert (result.unsupported_names, result.missing_sources, result.missing_tools) == ((), (), ())
