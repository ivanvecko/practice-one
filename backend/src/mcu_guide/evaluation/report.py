"""The eval's output: a report of plain-text tables, and the full results as JSON.

The report is for reading in the terminal and copying into `backend/evals/LOG.md`. It
holds scores and question ids only. The JSON holds everything, answers and tool results
included, so it is saved in `backend/evals/results/`, which git ignores: tool results
quote Wikipedia.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from statistics import mean
from typing import Any

from mcu_guide.evaluation.grade import Grade
from mcu_guide.evaluation.questions import CATEGORIES, Question
from mcu_guide.evaluation.records import TurnRecord

# Spec §11: the agent counts as done when every category scores at least this.
DONE_CATEGORY_RATE = 0.8


@dataclass(frozen=True)
class RunResult:
    """One question asked once, with one seed."""

    question: Question
    seed: int
    record: TurnRecord
    grade: Grade


@dataclass(frozen=True)
class EvalRun:
    """A whole eval: its setup and every run's result, in the order they ran."""

    model: str
    temperature: float | None  # None: the model's own default
    seeds: tuple[int, ...]
    today: date
    started_at: datetime
    questions_file: str
    question_count: int  # the questions chosen; with the seeds, the runs planned
    questions_in_file: int  # every question of the file: "agent done" needs them all
    results: tuple[RunResult, ...]  # fewer than planned when Ctrl-C stopped the eval

    @property
    def planned_runs(self) -> int:
        return self.question_count * len(self.seeds)

    @property
    def stopped_early(self) -> bool:
        return len(self.results) < self.planned_runs


# --- While it runs ----------------------------------------------------------------------


def progress_line(result: RunResult, done: int, total: int) -> str:
    """One line per finished run, for example
    "[ 3/81] loki-actor (seed 1): pass, 3 calls, 21.4s"."""
    grade, record = result.grade, result.record
    verdict = "pass" if grade.passed else f"FAIL (facts {grade.facts_share:.0%})"
    line = (
        f"[{done:>{len(str(total))}}/{total}] {result.question.id} (seed {result.seed}): "
        f"{verdict}, {record.tool_calls} calls, {record.duration_s:.1f}s"
    )
    flags = _flags(grade)
    return f"{line}; {'; '.join(flags)}" if flags else line


def run_details(result: RunResult) -> str:
    """The run's steps and answer, for `--show-answers`."""
    lines = []
    for step in result.record.steps:
        mark = "·" if step.ok else "✗"
        arguments = json.dumps(step.arguments, separators=(",", ":"), ensure_ascii=False)
        lines.append(f"  {mark} {step.tool} {arguments} → {step.summary}")
    answer = result.record.answer.replace("\n", "\n          ")
    lines.append(f"  answer: {answer}")
    return "\n".join(lines)


def _flags(grade: Grade) -> list[str]:
    """The grounding flags and the error of one run, as short phrases."""
    flags = []
    if grade.no_tools:
        flags.append("no tools")
    if grade.unsupported_names:
        flags.append(f"names: {', '.join(grade.unsupported_names)}")
    if grade.missing_sources:
        flags.append(f"sources: {', '.join(grade.missing_sources)}")
    if grade.missing_tools:
        flags.append(f"tools: {', '.join(grade.missing_tools)}")
    if grade.error is not None:
        flags.append(f"error: {grade.error}")
    return flags


# --- The report -------------------------------------------------------------------------


def render_report(run: EvalRun) -> str:
    questions = _questions_in_order(run.results)
    sections = [
        _header(run),
        "Questions (* design example, + conversation; flag columns count the runs flagged)\n"
        + _question_table(run.results, questions),
        "Categories\n" + _category_table(run.results),
    ]
    designs = [question for question in questions if question.design_example]
    if designs:
        sections.append("Design examples\n" + _question_table(run.results, designs))
    conversations = [question for question in questions if question.is_conversation]
    if conversations:
        sections.append("Conversations\n" + _question_table(run.results, conversations))
    sections.append("By origin\n" + _origin_table(run.results))
    sections.append(_agent_done(run, questions))
    errors = _error_lines(run.results)
    if errors:
        sections.append("Errors\n" + "\n".join(errors))
    failures = _failure_lines(run.results)
    if failures:
        sections.append("Flags and failures\n" + "\n".join(failures))
    return "\n\n".join(sections) + "\n"


def _questions_in_order(results: Sequence[RunResult]) -> list[Question]:
    """Each question once, in the order it first ran (the file's order)."""
    by_id = {result.question.id: result.question for result in results}
    return list(by_id.values())


def _runs_of(results: Sequence[RunResult], question: Question) -> list[RunResult]:
    return [result for result in results if result.question.id == question.id]


def _header(run: EvalRun) -> str:
    temperature = "model default" if run.temperature is None else str(run.temperature)
    if len(run.seeds) == 1:
        seeds = f"seed {run.seeds[0]}"
    else:
        seeds = f"seeds {run.seeds[0]}-{run.seeds[-1]}"
    done = len(run.results)
    if run.stopped_early:
        runs = f"{done} of {run.planned_runs} runs (stopped early)"
    else:
        runs = count(done, "run")
    minutes = sum(result.record.duration_s for result in run.results) / 60
    header = (
        f"MCU Guide eval: {run.model}, temperature: {temperature}, {seeds}, "
        f"today {run.today.isoformat()}\n"
        f"{count(run.question_count, 'question')} x {count(len(run.seeds), 'seed')} = {runs}, "
        f"{minutes:.1f} min of model and tool time"
    )
    errors = _error_count(run.results)
    if errors:
        # A model error fails its run, so it lowers every rate below: say so up front.
        fails = "a fail" if errors == 1 else "fails"
        header += f"\n{_errors_phrase(errors)} (counted as {fails}; see Errors)"
    return header


def _error_count(results: Sequence[RunResult]) -> int:
    return sum(result.grade.error is not None for result in results)


def _errors_phrase(errors: int) -> str:
    """For example "1 run failed with a model error"."""
    return f"{count(errors, 'run')} failed with a model error"


def _question_table(results: Sequence[RunResult], questions: Sequence[Question]) -> str:
    headers = ["id", "category", "origin", "pass", "facts", "no tools", "names"]
    headers += ["sources", "tools", "calls", "time"]
    rows = []
    for question in questions:
        runs = _runs_of(results, question)
        grades = [run.grade for run in runs]
        mark = "*" if question.design_example else "+" if question.is_conversation else " "

        rows.append(
            [
                f"{question.id} {mark}",
                question.category,
                question.origin,
                _out_of(len(runs), sum(grade.passed for grade in grades)),
                f"{mean(grade.facts_share for grade in grades):.0%}",
                _out_of(len(runs), sum(grade.no_tools for grade in grades)),
                _out_of(len(runs), sum(bool(grade.unsupported_names) for grade in grades)),
                _out_of(len(runs), sum(bool(grade.missing_sources) for grade in grades)),
                _out_of(len(runs), sum(bool(grade.missing_tools) for grade in grades)),
                f"{mean(run.record.tool_calls for run in runs):.1f}",
                f"{mean(run.record.duration_s for run in runs):.1f}s",
            ]
        )
    return _table(headers, rows, left_columns=3)


def _category_table(results: Sequence[RunResult]) -> str:
    headers = ["category", "questions", "runs", "pass", "no tools", "names", "sources"]
    groups: list[tuple[str, list[RunResult]]] = [
        (category, [result for result in results if result.question.category == category])
        for category in CATEGORIES
    ]
    groups = [(name, runs) for name, runs in groups if runs]
    groups.append(("all", list(results)))
    if any(result.question.origin == "review" for result in results):
        others = [result for result in results if result.question.origin != "review"]
        groups.append(("all except review", others))
    rows = [
        [
            name,
            str(len({run.question.id for run in runs})),
            str(len(runs)),
            _rate(runs),
            str(sum(run.grade.no_tools for run in runs)),
            str(sum(bool(run.grade.unsupported_names) for run in runs)),
            str(sum(bool(run.grade.missing_sources) for run in runs)),
        ]
        for name, runs in groups
    ]
    return _table(headers, rows, left_columns=1)


def _origin_table(results: Sequence[RunResult]) -> str:
    rows = []
    for origin in ("claude", "review", "owner"):
        runs = [result for result in results if result.question.origin == origin]
        if runs:
            questions = len({run.question.id for run in runs})
            rows.append([origin, str(questions), str(len(runs)), _rate(runs)])
    return _table(["origin", "questions", "runs", "pass"], rows, left_columns=1)


def count(number: int, noun: str) -> str:
    """For example "1 seed" or "3 seeds"."""
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _out_of(total: int, part: int) -> str:
    """For example "1/3": runs that passed, or that have a flag."""
    return f"{part}/{total}"


def _rate(runs: Sequence[RunResult]) -> str:
    """The share of runs that passed, as a percentage."""
    return f"{_share(runs):.0%}"


def _share(runs: Sequence[RunResult]) -> float:
    return sum(run.grade.passed for run in runs) / len(runs) if runs else 0.0


def _agent_done(run: EvalRun, questions: Sequence[Question]) -> str:
    """Spec §11's "agent done" rule, judged only on a finished run of the whole set."""
    title = "Agent done (spec §11)"
    results = run.results
    if run.stopped_early:
        return f"{title}: not judged (the run stopped early)"
    errors = _error_count(results)
    if errors:
        # A run that never got an answer says nothing about the agent.
        return f"{title}: not judged ({_errors_phrase(errors)})"
    if run.question_count < run.questions_in_file:
        # A few chosen questions (--question, --category) are a sample, not the agent.
        return (
            f"{title}: not judged (only {run.question_count} of the file's "
            f"{run.questions_in_file} questions ran)"
        )
    designs = [question for question in questions if question.design_example]
    categories = {question.category for question in questions}
    if len(designs) < 3 or categories != set(CATEGORIES):
        return (
            f"{title}: not judged (this run doesn't cover every category and all three "
            "design examples)"
        )

    failing_designs = []
    for question in designs:
        runs = _runs_of(results, question)
        passed = sum(run.grade.passed for run in runs)
        if passed < len(runs):
            failing_designs.append(f"{question.id} {passed}/{len(runs)}")
    low_categories = []
    for category in CATEGORIES:
        runs = [result for result in results if result.question.category == category]
        if _share(runs) < DONE_CATEGORY_RATE:
            low_categories.append(f"{category} {_rate(runs)}")
    named = sum(bool(result.grade.unsupported_names) for result in results)

    def verdict(problems: list[str]) -> str:
        return f"no ({', '.join(problems)})" if problems else "yes"

    checks = [
        f"  design examples pass in every run: {verdict(failing_designs)}",
        f"  every category at least {DONE_CATEGORY_RATE:.0%}: {verdict(low_categories)}",
        "  no unsupported-name flags: "
        + verdict([f"{named} runs with unsupported names"] if named else []),
    ]
    done = not failing_designs and not low_categories and not named
    return f"{title}: {'done' if done else 'not done'}\n" + "\n".join(checks)


def _error_lines(results: Sequence[RunResult]) -> list[str]:
    """One line for each run that ended in a model error, in the order they ran."""
    return [
        f"  {result.question.id} seed {result.seed}: {result.grade.error}"
        for result in results
        if result.grade.error is not None
    ]


def _failure_lines(results: Sequence[RunResult]) -> list[str]:
    """One line for each run that failed or has a flag, in the order they ran. Runs that
    ended in a model error are listed under "Errors" instead: no answer came back, so
    their missed facts would say nothing more than the error."""
    lines = []
    for result in results:
        grade = result.grade
        if grade.error is not None:
            continue
        parts = [] if grade.passed else ["FAIL"]
        missed = [fact.label for fact in grade.facts if not fact.ok]
        if missed:
            parts.append(f"facts missed: {', '.join(missed)}")
        if grade.forbidden:
            parts.append(f"forbidden: {', '.join(grade.forbidden)}")
        if grade.said_not_found is False:
            parts.append("didn't say it wasn't found")
        parts += _flags(grade)
        if parts:
            lines.append(f"  {result.question.id} seed {result.seed}: {'; '.join(parts)}")
    return lines


def _table(headers: list[str], rows: list[list[str]], left_columns: int) -> str:
    """Columns padded to their widest cell: the first `left_columns` aligned left (names),
    the rest right (numbers)."""
    widths = [max(len(row[index]) for row in [headers, *rows]) for index in range(len(headers))]

    def line(cells: list[str]) -> str:
        padded = [
            cell.ljust(width) if index < left_columns else cell.rjust(width)
            for index, (cell, width) in enumerate(zip(cells, widths, strict=True))
        ]
        return "  " + "  ".join(padded).rstrip()

    return "\n".join([line(headers), *(line(row) for row in rows)])


# --- The JSON file ----------------------------------------------------------------------


def results_json(run: EvalRun) -> dict[str, Any]:
    """Everything about the run, as plain JSON data."""
    return {
        "model": run.model,
        "temperature": run.temperature,
        "seeds": list(run.seeds),
        "today": run.today.isoformat(),
        "started_at": run.started_at.isoformat(),
        "questions_file": run.questions_file,
        "planned_runs": run.planned_runs,  # more than the runs below if it stopped early
        "runs": [
            {
                "id": result.question.id,
                "category": result.question.category,
                "origin": result.question.origin,
                "design_example": result.question.design_example,
                "conversation": result.question.is_conversation,
                "seed": result.seed,
                "question": result.question.question,
                "answer": result.record.answer,
                "passed": result.grade.passed,
                "facts_share": result.grade.facts_share,
                # asdict turns the frozen dataclasses (and those inside them) into dicts.
                "grade": asdict(result.grade),
                "record": asdict(result.record),
            }
            for result in run.results
        ],
    }


def save_results(run: EvalRun, folder: Path) -> Path:
    """Writes the JSON as `<folder>/<started at>-<model>.json` and returns its path."""
    model = re.sub(r"[^A-Za-z0-9._-]", "-", run.model)  # "qwen3:8b" -> "qwen3-8b"
    path = folder / f"{run.started_at:%Y%m%d-%H%M%S}-{model}.json"
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(results_json(run), indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")
    return path
