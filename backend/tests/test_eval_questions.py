"""The eval's question file: its format, its checks, and the committed set."""

from datetime import date
from pathlib import Path

import pytest

from mcu_guide.evaluation.questions import (
    CATEGORIES,
    QUESTIONS_PATH,
    AtLeast,
    Pattern,
    QuestionFileError,
    load_questions,
)

HEADER = "today: 2026-12-02\nquestions:\n"
GOOD = """\
  - id: falcon-cast
    question: "Who plays Mira Vale?"
    category: multi_step
    origin: claude
    facts:
      - Copper Falcon
      - re: '20(08|10)'
      - at_least: 1
        of: [Mira Vale, Rowan Pike]
    forbid: ["1998"]
    tools: [get_appearances]
    sources: ["character:1", "continuity:MCU"]
    history:
      - question: "When did Copper Falcon come out?"
        answer: "In 2008."
"""


def write(tmp_path: Path, questions: str) -> Path:
    path = tmp_path / "questions.yaml"
    path.write_text(HEADER + questions, encoding="utf-8")
    return path


def question(**changes: str) -> str:
    """One valid question as YAML, with some lines replaced: `question(category="plot")`."""
    lines = {
        "id": "falcon-date",
        "question": '"When did Copper Falcon come out?"',
        "category": "lookup",
        "origin": "claude",
        "facts": '["2008"]',
    } | changes
    first, *rest = [f"{key}: {value}" for key, value in lines.items() if value != ""]
    return "  - " + first + "\n" + "".join(f"    {line}\n" for line in rest)


def test_loads_text_pattern_at_least_forbid_and_history(tmp_path: Path) -> None:
    questions = load_questions(write(tmp_path, GOOD))
    assert questions.today == date(2026, 12, 2)
    [loaded] = questions.questions
    assert loaded.facts == (
        "Copper Falcon",
        Pattern(re="20(08|10)"),
        AtLeast(at_least=1, of=("Mira Vale", "Rowan Pike")),
    )
    assert loaded.forbid == ("1998",)
    assert loaded.tools == ("get_appearances",)
    assert loaded.history[0].answer == "In 2008."
    assert loaded.is_conversation
    assert not loaded.design_example


def test_unknown_key_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path, question(facts="", fact='["2008"]'))
    with pytest.raises(QuestionFileError, match="fact"):
        load_questions(path)


def test_bad_regex_names_the_question(tmp_path: Path) -> None:
    path = write(tmp_path, question(facts="[{re: '(unclosed'}]"))
    with pytest.raises(QuestionFileError) as caught:
        load_questions(path)
    message = str(caught.value)
    assert "falcon-date" in message
    assert "regular expression" in message


def test_duplicate_ids_are_refused(tmp_path: Path) -> None:
    path = write(tmp_path, question() + question())
    with pytest.raises(QuestionFileError, match="falcon-date"):
        load_questions(path)


def test_unknown_tool_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path, question(tools="[get_titel]"))
    with pytest.raises(QuestionFileError, match="get_titel"):
        load_questions(path)


def test_unknown_category_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path, question(category="trivia"))
    with pytest.raises(QuestionFileError, match="category"):
        load_questions(path)


def test_question_needs_facts_unless_not_in_data(tmp_path: Path) -> None:
    with pytest.raises(QuestionFileError, match="facts"):
        load_questions(write(tmp_path, question(facts="")))
    allowed = load_questions(write(tmp_path, question(facts="", category="not_in_data")))
    assert allowed.questions[0].facts == ()


def test_source_must_be_a_ref(tmp_path: Path) -> None:
    with pytest.raises(QuestionFileError, match="Iron Man"):
        load_questions(write(tmp_path, question(sources='["Iron Man"]')))
    loaded = load_questions(write(tmp_path, question(sources='["continuity:MCU", "actor:3"]')))
    assert loaded.questions[0].sources == ("continuity:MCU", "actor:3")


def test_source_cannot_be_a_wikipedia_chunk(tmp_path: Path) -> None:
    # Chunk ids are our own row ids: another database has other ones.
    with pytest.raises(QuestionFileError, match="wiki:12.*differ"):
        load_questions(write(tmp_path, question(sources='["wiki:12"]')))


def test_a_file_that_is_not_yaml_is_a_question_file_error(tmp_path: Path) -> None:
    path = tmp_path / "questions.yaml"
    path.write_text("today: [unclosed\n", encoding="utf-8")
    with pytest.raises(QuestionFileError):
        load_questions(path)


def test_the_committed_question_file_loads() -> None:
    questions = load_questions(QUESTIONS_PATH).questions
    assert len(questions) >= 20
    assert {q.category for q in questions} == set(CATEGORIES)
    designs = {q.question for q in questions if q.design_example}
    assert designs == {
        "What should I watch before Endgame, in story order?",
        "What happens to Wanda across her appearances?",
        "Who plays Loki, and what else is he in?",
    }
    assert sum(q.origin == "review" for q in questions) == 5
    assert sum(q.is_conversation for q in questions) >= 3
