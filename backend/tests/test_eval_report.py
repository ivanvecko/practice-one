"""The eval report (tables in the terminal) and the full results (JSON)."""

import json
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from mcu_guide.evaluation.facts import FactResult
from mcu_guide.evaluation.grade import Grade
from mcu_guide.evaluation.questions import CATEGORIES, Category, Origin, Question, Turn
from mcu_guide.evaluation.records import StepRecord, TurnRecord
from mcu_guide.evaluation.report import (
    EvalRun,
    RunResult,
    progress_line,
    render_report,
    results_json,
    run_details,
    save_results,
)

STEP = StepRecord(
    1, "get_title", {"title": "Copper Falcon"}, "Copper Falcon (2008 movie, MCU)", True, 5, "{}"
)


def make_question(
    id: str,
    category: Category = "lookup",
    origin: Origin = "claude",
    design: bool = False,
    conversation: bool = False,
) -> Question:
    history = (Turn(question="Q1", answer="A1"),) if conversation else ()
    return Question(
        id=id,
        question=f"Question {id}?",
        category=category,
        origin=origin,
        design_example=design,
        facts=("x",),
        history=history,
    )


def make_result(
    question: Question,
    seed: int,
    facts_ok: bool = True,
    names: tuple[str, ...] = (),
    no_tools: bool = False,
    error: str | None = None,
) -> RunResult:
    grade = Grade((FactResult("x", facts_ok),), (), None, no_tools, names, (), (), error)
    record = TurnRecord("The answer.", (STEP, STEP), (), False, 1, 2, 900, 10.0, error)
    return RunResult(question, seed, record, grade)


LOKI = make_question("loki-actor", "multi_step", design=True)
PEPPER = make_question("conv-pepper", conversation=True)
BLADE = make_question("review-blade", origin="review")
RUN = EvalRun(
    model="qwen3:8b",
    temperature=None,
    seeds=(1, 2),
    today=date(2026, 12, 2),
    started_at=datetime(2026, 12, 2, 10, 15, 0),
    questions_file="questions.yaml",
    question_count=3,
    questions_in_file=3,
    results=(
        make_result(LOKI, 1),
        make_result(PEPPER, 1),
        make_result(BLADE, 1, facts_ok=False),
        make_result(LOKI, 2, facts_ok=False, names=("Ellis Thorne",)),
        make_result(PEPPER, 2, no_tools=True),
        make_result(BLADE, 2, error="Ollama is not reachable"),
    ),
)


def row(report: str, start: str) -> list[str]:
    """The words of the first report line that starts (after indentation) with `start`."""
    for line in report.splitlines():
        if line.strip().startswith(start + " "):
            return line.split()
    raise AssertionError(f"no line starts with {start!r}")


def section(report: str, title: str) -> str:
    """The report's text from the line `title` to the next blank line."""
    start = report.index("\n" + title + "\n")
    end = report.find("\n\n", start + 1)
    return report[start : end if end != -1 else len(report)]


def test_header_names_the_setup() -> None:
    report = render_report(RUN)
    assert "qwen3:8b" in report
    assert "temperature: model default" in report
    assert "seeds 1-2" in report
    assert "today 2026-12-02" in report
    assert "3 questions x 2 seeds = 6 runs" in report


def test_question_rows_show_pass_counts_and_flags() -> None:
    words = row(render_report(RUN), "loki-actor")
    # id, mark, category, origin, pass, facts, no tools, names, sources, tools, calls, time
    assert words == [
        "loki-actor",
        "*",
        "multi_step",
        "claude",
        "1/2",
        "50%",
        "0/2",
        "1/2",
        "0/2",
        "0/2",
        "2.0",
        "10.0s",
    ]
    assert row(render_report(RUN), "conv-pepper")[1] == "+"


def test_category_rates_and_the_all_rows() -> None:
    categories = section(render_report(RUN), "Categories")
    # category, questions, runs, pass, no tools, names, sources
    assert row(categories, "lookup") == ["lookup", "2", "4", "50%", "1", "0", "0"]
    assert row(categories, "multi_step") == ["multi_step", "1", "2", "50%", "0", "1", "0"]
    assert row(categories, "all") == ["all", "3", "6", "50%", "1", "1", "0"]
    assert row(categories, "all except review")[3:] == ["2", "4", "75%", "1", "1", "0"]
    assert "plot" not in categories  # no question in this run


def test_design_examples_and_conversations_are_listed_apart() -> None:
    report = render_report(RUN)
    designs = section(report, "Design examples")
    assert "loki-actor" in designs and "conv-pepper" not in designs
    conversations = section(report, "Conversations")
    assert "conv-pepper" in conversations and "loki-actor" not in conversations


def test_by_origin() -> None:
    origins = section(render_report(RUN), "By origin")
    assert row(origins, "claude") == ["claude", "2", "4", "75%"]
    assert row(origins, "review") == ["review", "1", "2", "0%"]


def test_agent_done_is_not_judged_on_a_partial_run() -> None:
    assert "Agent done (spec §11): not judged" in render_report(RUN)


def full_run(failing: Category | None = None, names: tuple[str, ...] = ()) -> EvalRun:
    """One question per category, the first three of them design examples, one seed."""
    questions = [
        make_question("q-" + category.replace("_", "-"), category, design=index < 3)
        for index, category in enumerate(CATEGORIES)
    ]
    results = tuple(
        make_result(question, 1, facts_ok=question.category != failing, names=names)
        for question in questions
    )
    return EvalRun(
        "qwen3:8b",
        0.0,
        (1,),
        date(2026, 12, 2),
        datetime(2026, 12, 2),
        "q",
        len(questions),
        len(questions),
        results,
    )


def test_agent_done_when_everything_passes() -> None:
    report = render_report(full_run())
    assert "Agent done (spec §11): done" in report
    assert "temperature: 0.0" in report


def test_agent_done_is_not_judged_on_part_of_the_file() -> None:
    # Every category and all three design examples ran, but only 6 of the file's 27
    # questions (for example picked with --question): no verdict on a sample.
    report = render_report(replace(full_run(), questions_in_file=27))
    assert "Agent done (spec §11): not judged (only 6 of the file's 27 questions ran)" in report


def test_agent_done_says_why_not() -> None:
    report = render_report(full_run(failing="watch_order", names=("Ellis Thorne",)))
    assert "Agent done (spec §11): not done" in report
    assert "q-watch-order 0/1" in report  # a design example (the first three are)
    assert "watch_order 0%" in report
    assert "6 runs with unsupported names" in report


def test_a_run_stopped_early_counts_what_was_planned_and_is_not_judged() -> None:
    whole = full_run()
    # Stopped during the first seed: the header counts the questions it didn't reach too.
    in_first_seed = render_report(replace(whole, results=whole.results[:2]))
    assert "6 questions x 1 seed = 2 of 6 runs (stopped early)" in in_first_seed
    one = render_report(replace(whole, question_count=1, results=whole.results[:1]))
    assert "1 question x 1 seed = 1 runs" not in one and "1 question x 1 seed = 1 run," in one
    # Stopped during the second seed: every category ran, but not equally often.
    in_second_seed = render_report(replace(whole, seeds=(1, 2)))
    assert "6 questions x 2 seeds = 6 of 12 runs (stopped early)" in in_second_seed
    assert "Agent done (spec §11): not judged (the run stopped early)" in in_second_seed


def test_flags_and_failures_name_the_run() -> None:
    flags = section(render_report(RUN), "Flags and failures")
    lines = flags.splitlines()
    assert "  loki-actor seed 2: FAIL; facts missed: x; names: Ellis Thorne" in lines
    assert "  conv-pepper seed 2: no tools" in lines
    assert not any(line.startswith("  loki-actor seed 1") for line in lines)
    assert "review-blade seed 2" not in flags  # listed under Errors instead


def test_model_errors_are_counted_in_the_header_and_listed_apart() -> None:
    # An error fails its run and lowers every rate, so the report says so up front.
    report = render_report(RUN)
    assert "1 run failed with a model error (counted as a fail; see Errors)" in report
    errors = section(report, "Errors").strip("\n").splitlines()
    assert errors == ["Errors", "  review-blade seed 2: Ollama is not reachable"]
    assert report.index("\nErrors\n") < report.index("\nFlags and failures\n")
    assert "model error" not in render_report(full_run())


def test_agent_done_is_not_judged_with_model_errors() -> None:
    whole = full_run()
    errored = make_result(whole.results[0].question, 1, error="Ollama is not reachable")
    report = render_report(replace(whole, results=(errored, *whole.results[1:])))
    assert "Agent done (spec §11): not judged (1 run failed with a model error)" in report


def test_progress_line() -> None:
    assert progress_line(RUN.results[0], 3, 81) == (
        "[ 3/81] loki-actor (seed 1): pass, 2 calls, 10.0s"
    )
    assert progress_line(RUN.results[3], 4, 81) == (
        "[ 4/81] loki-actor (seed 2): FAIL (facts 0%), 2 calls, 10.0s; names: Ellis Thorne"
    )


def test_run_details_shows_steps_and_answer() -> None:
    details = run_details(RUN.results[0])
    assert '  · get_title {"title":"Copper Falcon"} → Copper Falcon (2008 movie, MCU)' in details
    assert "  answer: The answer." in details


def test_results_json_has_answers_steps_and_grades() -> None:
    data = json.loads(json.dumps(results_json(RUN)))  # as it reads back from the file
    assert (data["model"], data["seeds"], data["today"]) == ("qwen3:8b", [1, 2], "2026-12-02")
    assert data["planned_runs"] == 6
    first = data["runs"][0]
    assert (first["id"], first["seed"], first["passed"]) == ("loki-actor", 1, True)
    assert first["design_example"] and not first["conversation"]
    assert first["answer"] == "The answer."
    assert first["record"]["steps"][0]["result"] == "{}"
    assert first["grade"]["unsupported_names"] == []


def test_save_results_names_the_file(tmp_path: Path) -> None:
    path = save_results(RUN, tmp_path / "results")
    assert path.name == "20261202-101500-qwen3-8b.json"
    assert json.loads(path.read_text(encoding="utf-8"))["seeds"] == [1, 2]
