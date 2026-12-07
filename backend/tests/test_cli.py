"""The `mcu-guide` commands, run in-process against the test database and the fakes."""

import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide import cli
from mcu_guide.agent.model import ChatMessage, ChatModelError, ModelChunk
from mcu_guide.cli import main
from mcu_guide.config import Settings, get_settings
from mcu_guide.db.models import WikiChunk
from mcu_guide.importer.mcuapi_client import McuApiClient
from mcu_guide.wiki.wikimedia_client import WikimediaClient
from tests.fakes.catalog import seed_catalog
from tests.fakes.chat_model import FakeChatModel, FakeReply, call_tool
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.http_api import ollama_listing_every_model, sse_events
from tests.fakes.mcuapi import (
    FakeMcuApi,
    client_for,
    sample_dataset,
    sample_dataset_with_many_people,
)
from tests.fakes.wikimedia import (
    SAMPLE_TITLES,
    FakeWikimedia,
    sample_wiki,
    seed_titles,
    wiki_client_for,
)


def use_test_database_and_fake(monkeypatch: pytest.MonkeyPatch, fake: FakeMcuApi) -> None:
    monkeypatch.setenv("DATABASE_URL", get_settings().test_database_url)

    def fake_build_client(settings: Settings) -> McuApiClient:
        return client_for(fake)

    monkeypatch.setattr(cli, "build_client", fake_build_client)


def test_cli_import_prints_summary_and_returns_0(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    session_factory: sessionmaker[Session],
) -> None:
    use_test_database_and_fake(monkeypatch, sample_dataset())
    assert main(["import"]) == 0
    assert "Titles: 3" in capsys.readouterr().out


def test_cli_returns_1_and_explains_on_api_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    session_factory: sessionmaker[Session],
) -> None:
    broken = sample_dataset()
    broken.fail_after_requests = 0
    use_test_database_and_fake(monkeypatch, broken)
    assert main(["import"]) == 1
    error_output = capsys.readouterr().err
    assert "Import failed" in error_output
    assert "The database was not changed" in error_output


def import_then_empty_people(monkeypatch: pytest.MonkeyPatch) -> None:
    """Imports the many-people dataset, then points the CLI at an MCUAPI whose people
    list is empty (so the next import would delete all 23 people)."""
    use_test_database_and_fake(monkeypatch, sample_dataset_with_many_people())
    assert main(["import"]) == 0
    emptied = sample_dataset_with_many_people()
    emptied.people = []
    use_test_database_and_fake(monkeypatch, emptied)


def test_cli_refuses_mass_delete_and_names_the_flag(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    session_factory: sessionmaker[Session],
) -> None:
    import_then_empty_people(monkeypatch)
    capsys.readouterr()  # drop the first import's output
    assert main(["import"]) == 1
    error_output = capsys.readouterr().err
    assert "people: 23 -> 0 rows" in error_output
    assert "The database was not changed" in error_output
    assert "--allow-mass-delete" in error_output


def test_cli_allow_mass_delete_flag_lets_the_import_finish(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    session_factory: sessionmaker[Session],
) -> None:
    import_then_empty_people(monkeypatch)
    capsys.readouterr()
    assert main(["import", "--allow-mass-delete"]) == 0
    assert "People: 0" in capsys.readouterr().out


# --- `mcu-guide wiki` and `mcu-guide embed` ----------------------------------------------


def use_test_database_and_wiki_fakes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fake: FakeWikimedia,
    embedder: FakeEmbedder,
) -> None:
    monkeypatch.setenv("DATABASE_URL", get_settings().test_database_url)

    def fake_build_wikimedia_client(settings: Settings) -> WikimediaClient:
        return wiki_client_for(fake)

    def fake_build_embedder(settings: Settings) -> FakeEmbedder:
        return embedder

    monkeypatch.setattr(cli, "build_wikimedia_client", fake_build_wikimedia_client)
    monkeypatch.setattr(cli, "build_embedder", fake_build_embedder)
    overrides = tmp_path / "overrides.yaml"
    overrides.write_text("movie:\n  3: Night Market (heist film)\n", encoding="utf-8")
    monkeypatch.setattr(cli, "OVERRIDES_PATH", overrides)


def unembedded_chunk_count(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as s:
        return (
            s.scalar(
                select(func.count()).select_from(WikiChunk).where(WikiChunk.embedding.is_(None))
            )
            or 0
        )


def test_cli_wiki_prints_report_embeds_and_returns_0(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    use_test_database_and_wiki_fakes(monkeypatch, tmp_path, sample_wiki(), FakeEmbedder())
    assert main(["wiki"]) == 0
    out = capsys.readouterr().out
    assert "Matched: 5 (override 1, Wikidata 3, search 1)" in out
    assert "Embedded 10 chunks with fake-embed" in out
    assert unembedded_chunk_count(session_factory) == 0


def test_cli_wiki_without_titles_returns_1(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:
    use_test_database_and_wiki_fakes(monkeypatch, tmp_path, sample_wiki(), FakeEmbedder())
    assert main(["wiki"]) == 1
    assert "Run `make import` first" in capsys.readouterr().err


def test_cli_wiki_returns_1_when_wikimedia_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    broken = sample_wiki()
    broken.fail_after_requests = 0
    use_test_database_and_wiki_fakes(monkeypatch, tmp_path, broken, FakeEmbedder())
    assert main(["wiki"]) == 1
    error_output = capsys.readouterr().err
    assert "Wikipedia step failed" in error_output
    assert "The database was not changed" in error_output


def test_cli_wiki_keeps_text_when_ollama_is_down(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:  # Review Focus 3
    seed_titles(session_factory, SAMPLE_TITLES)
    use_test_database_and_wiki_fakes(monkeypatch, tmp_path, sample_wiki(), FakeEmbedder(fail=True))
    assert main(["wiki"]) == 1
    captured = capsys.readouterr()
    assert "Matched: 5" in captured.out  # the report was still printed
    assert "Embedding failed" in captured.err and "run `make embed`" in captured.err
    assert unembedded_chunk_count(session_factory) == 10


def test_cli_embed_finishes_after_ollama_returns(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:  # Review Focus 3
    seed_titles(session_factory, SAMPLE_TITLES)
    fake = sample_wiki()
    use_test_database_and_wiki_fakes(monkeypatch, tmp_path, fake, FakeEmbedder(fail=True))
    assert main(["wiki"]) == 1

    fake.requests.clear()
    use_test_database_and_wiki_fakes(monkeypatch, tmp_path, fake, FakeEmbedder())
    assert main(["embed"]) == 0
    assert "Embedded 10 chunks with fake-embed" in capsys.readouterr().out
    assert unembedded_chunk_count(session_factory) == 0
    assert fake.requests == []  # embedding alone never asks Wikipedia


@pytest.mark.parametrize("command", ["import", "wiki", "embed", "serve"])
def test_cli_refuses_to_run_on_an_outdated_schema(
    command: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    engine: Engine,
    session_factory: sessionmaker[Session],
) -> None:
    # Without this check `make wiki` on a database still at 0001 would spend the whole
    # network phase (about 50 minutes) before failing on the missing wiki tables.
    seed_titles(session_factory, SAMPLE_TITLES)
    wikimedia = sample_wiki()
    mcuapi = sample_dataset()
    use_test_database_and_wiki_fakes(monkeypatch, tmp_path, wikimedia, FakeEmbedder())
    monkeypatch.setattr(cli, "build_client", lambda settings: client_for(mcuapi))
    monkeypatch.setattr(cli, "run_server", lambda *args: pytest.fail("the server started"))
    with engine.begin() as connection:
        head = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        connection.execute(text("UPDATE alembic_version SET version_num = '0001'"))
    try:
        assert main([command]) == 1
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE alembic_version SET version_num = :head"), {"head": head}
            )
    error_output = capsys.readouterr().err
    assert "Run `make migrate` first" in error_output
    assert wikimedia.requests == [] and mcuapi.requests == []


@pytest.mark.parametrize("command", ["import", "wiki", "embed", "chat", "serve"])
def test_cli_says_how_to_start_postgres_when_it_is_down(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Nothing listens on port 1, so the connection is refused, as with Postgres stopped.
    # (When `make serve` can't start, the page says "Start it with `make serve`": the
    # terminal must then say what is really wrong, not show a traceback.)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost:1/nothing")
    monkeypatch.setattr(cli, "run_server", lambda *args: pytest.fail("the server started"))
    assert main([command]) == 1
    assert "Start it with `brew services start postgresql@18`." in capsys.readouterr().err


def test_cli_chat_answers_with_tools_against_the_test_database(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    session_factory: sessionmaker[Session],
) -> None:
    seed_catalog(session_factory)
    monkeypatch.setenv("DATABASE_URL", get_settings().test_database_url)
    model = FakeChatModel(
        [call_tool("get_title", title="Copper Falcon Returns"), FakeReply("In 2010.")]
    )

    def fake_build_chat_model(settings: Settings) -> FakeChatModel:
        return model

    def fake_build_embedder(settings: Settings) -> FakeEmbedder:
        return FakeEmbedder(dimensions=3)

    typed = iter(["When did Copper Falcon Returns come out?"])

    def fake_input(prompt: str) -> str:
        print(prompt, end="")
        line = next(typed, None)
        if line is None:
            raise EOFError
        return line

    monkeypatch.setattr(cli, "build_chat_model", fake_build_chat_model)
    monkeypatch.setattr(cli, "build_embedder", fake_build_embedder)
    monkeypatch.setattr("builtins.input", fake_input)

    assert main(["chat"]) == 0
    out = capsys.readouterr().out
    assert "MCU Guide chat (fake-chat)." in out
    assert '· get_title {"title":"Copper Falcon Returns"} → Copper Falcon Returns' in out
    assert "guide> In 2010." in out
    assert "[title:movie:2]" in out
    # The system prompt carries the real date, from date.today().
    assert "Today's date is " in model.calls[0].messages[0].content


def test_cli_serve_answers_through_the_real_loop(
    monkeypatch: pytest.MonkeyPatch, session_factory: sessionmaker[Session]
) -> None:
    seed_catalog(session_factory)
    monkeypatch.setenv("DATABASE_URL", get_settings().test_database_url)
    model = FakeChatModel(
        [call_tool("get_title", title="Copper Falcon Returns"), FakeReply("In 2010.")]
    )
    monkeypatch.setattr(cli, "build_chat_model", lambda settings: model)
    monkeypatch.setattr(cli, "build_embedder", lambda settings: FakeEmbedder(dimensions=3))
    monkeypatch.setattr(cli, "build_ollama_http", ollama_listing_every_model)
    served: list[tuple[str, int, list[dict[str, Any]], Response, Response]] = []

    def serve_three_requests(app: FastAPI, host: str, port: int) -> None:
        # The requests go while the server "runs": `serve` closes its clients after it.
        with TestClient(app) as http:
            question = {"question": "When did Copper Falcon Returns come out?"}
            events = sse_events(http.post("/api/chat", json=question).text)
            served.append((host, port, events, http.get("/api/health"), http.get("/api/titles")))

    monkeypatch.setattr(cli, "run_server", serve_three_requests)

    assert main(["serve"]) == 0
    [(host, port, events, health, titles)] = served
    assert (host, port) == ("127.0.0.1", 8000)
    assert events[0]["type"] == "step" and events[0]["tool"] == "get_title"
    assert "".join(e["text"] for e in events if e["type"] == "answer_delta") == "In 2010."
    assert events[-1]["type"] == "done"
    assert "title:movie:2" in [source["ref"] for source in events[-1]["sources"]]
    assert health.status_code == 200
    assert health.json()["checks"][0]["message"] == "Connected. 6 titles."
    assert titles.status_code == 200 and titles.json()["total"] == 5  # the MCU's


def test_cli_openapi_prints_the_schema(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["openapi"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert {
        "/api/chat",
        "/api/health",
        "/api/titles",
        "/api/characters",
        "/api/actors",
    } <= set(schema["paths"])


EVAL_QUESTIONS = """\
today: 2026-12-02
questions:
  - id: falcon-year
    question: When did Copper Falcon Returns come out?
    category: lookup
    origin: claude
    facts: ["2010"]
  - id: falcon-again
    question: And in which year did Copper Falcon Returns come out?
    category: multi_step
    origin: claude
    facts: ["2010"]
"""


def use_eval_fakes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    make: Callable[[int | None], FakeChatModel],
) -> list[tuple[str, float | None, int | None]]:
    """The test database, a fake embedder, and `make(seed)` as the chat model. Returns the
    (model name, temperature, seed) of every model the eval asked for."""
    monkeypatch.setenv("DATABASE_URL", get_settings().test_database_url)
    monkeypatch.setattr(cli, "EVAL_RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(cli, "build_embedder", lambda settings: FakeEmbedder(dimensions=3))
    asked: list[tuple[str, float | None, int | None]] = []

    def fake_build_chat_model(
        settings: Settings, temperature: float | None = None, seed: int | None = None
    ) -> FakeChatModel:
        asked.append((settings.chat_model, temperature, seed))
        return make(seed)

    monkeypatch.setattr(cli, "build_chat_model", fake_build_chat_model)
    return asked


def question_file(tmp_path: Path, text: str = EVAL_QUESTIONS) -> str:
    path = tmp_path / "questions.yaml"
    path.write_text(text, encoding="utf-8")
    return str(path)


def saved_runs(tmp_path: Path) -> list[dict[str, Any]]:
    [path] = (tmp_path / "results").glob("*.json")
    runs: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["runs"]
    return runs


def answers_with_a_tool(seed: int | None) -> FakeChatModel:
    """Looks the title up for each of the two questions, then answers."""
    look_up = call_tool("get_title", title="Copper Falcon Returns")
    return FakeChatModel([look_up, FakeReply("In 2010."), look_up, FakeReply("In 2010.")])


def test_cli_eval_runs_questions_prints_report_and_saves_json(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:
    seed_catalog(session_factory)
    asked = use_eval_fakes(monkeypatch, tmp_path, answers_with_a_tool)
    arguments = ["--questions", question_file(tmp_path), "--model", "fake-model"]
    assert main(["eval", *arguments, "--repeat", "2", "--temperature", "0"]) == 0
    assert asked == [("fake-model", 0.0, 1), ("fake-model", 0.0, 2)]
    out = capsys.readouterr().out
    assert "[1/4] falcon-year (seed 1): pass, 1 calls" in out
    assert "MCU Guide eval: fake-model, temperature: 0.0, seeds 1-2" in out
    assert "Categories" in out
    assert "Full results: " in out
    runs = saved_runs(tmp_path)
    assert [(run["id"], run["seed"], run["passed"]) for run in runs] == [
        ("falcon-year", 1, True),
        ("falcon-again", 1, True),
        ("falcon-year", 2, True),
        ("falcon-again", 2, True),
    ]
    assert '"ref":"title:movie:2"' in runs[0]["record"]["steps"][0]["result"]


def test_cli_eval_picks_questions_by_category_and_shows_answers(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:
    seed_catalog(session_factory)
    use_eval_fakes(monkeypatch, tmp_path, answers_with_a_tool)
    arguments = ["--questions", question_file(tmp_path), "--category", "multi_step"]
    assert main(["eval", *arguments, "--show-answers"]) == 0
    out = capsys.readouterr().out
    assert '· get_title {"title":"Copper Falcon Returns"}' in out
    assert "  answer: In 2010." in out
    assert "not judged (only 1 of the file's 2 questions ran)" in out
    assert [run["id"] for run in saved_runs(tmp_path)] == ["falcon-again"]


def test_cli_eval_records_model_errors_and_still_reports(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:
    seed_catalog(session_factory)
    error = ChatModelError("Ollama is not reachable")
    use_eval_fakes(monkeypatch, tmp_path, lambda seed: FakeChatModel([], fail=error))
    assert main(["eval", "--questions", question_file(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "2 runs failed with a model error (counted as fails; see Errors)" in out
    assert "\nErrors\n  falcon-year seed 1: Ollama is not reachable\n" in out
    assert [run["passed"] for run in saved_runs(tmp_path)] == [False, False]


@dataclass
class StoppedModel(FakeChatModel):
    """A model during whose first request Ctrl-C is pressed."""

    def stream_chat(
        self, messages: Sequence[ChatMessage], tools: Sequence[Mapping[str, Any]]
    ) -> Iterator[ModelChunk]:
        raise KeyboardInterrupt


def test_cli_eval_stopped_with_ctrl_c_reports_what_finished(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:
    seed_catalog(session_factory)

    def make(seed: int | None) -> FakeChatModel:
        return answers_with_a_tool(seed) if seed == 1 else StoppedModel([])

    use_eval_fakes(monkeypatch, tmp_path, make)
    assert main(["eval", "--questions", question_file(tmp_path), "--repeat", "2"]) == 0
    out = capsys.readouterr().out
    assert "(stopped: 2 of 4 runs finished)" in out
    assert "2 questions x 2 seeds = 2 of 4 runs (stopped early)" in out
    assert len(saved_runs(tmp_path)) == 2


@dataclass
class BrokenModel(FakeChatModel):
    """A model that fails with an unexpected error (a bug, not a ChatModelError)."""

    def stream_chat(
        self, messages: Sequence[ChatMessage], tools: Sequence[Mapping[str, Any]]
    ) -> Iterator[ModelChunk]:
        raise RuntimeError("something broke")


def test_cli_eval_keeps_finished_runs_when_an_unexpected_error_stops_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    session_factory: sessionmaker[Session],
) -> None:
    seed_catalog(session_factory)

    def make(seed: int | None) -> FakeChatModel:
        return answers_with_a_tool(seed) if seed == 1 else BrokenModel([])

    use_eval_fakes(monkeypatch, tmp_path, make)
    # The error still stops the eval loudly, but only after the report and the JSON.
    with pytest.raises(RuntimeError, match="something broke"):
        main(["eval", "--questions", question_file(tmp_path), "--repeat", "2"])
    captured = capsys.readouterr()
    assert "(stopped by an unexpected error: 2 of 4 runs finished)" in captured.err
    assert "2 questions x 2 seeds = 2 of 4 runs (stopped early)" in captured.out
    assert len(saved_runs(tmp_path)) == 2


@pytest.mark.parametrize(
    ("options", "problem"),
    [
        (
            ["--question", "nope"],
            "Unknown question id: nope. The ids are: falcon-year, falcon-again",
        ),
        (
            ["--question", "falcon-year", "--category", "plot"],
            "No question matches",
        ),
        (["--repeat", "0"], "--repeat must be 1 or more"),
    ],
)
def test_cli_eval_refuses_a_selection_it_cannot_run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    options: list[str],
    problem: str,
) -> None:
    asked = use_eval_fakes(monkeypatch, tmp_path, answers_with_a_tool)
    assert main(["eval", "--questions", question_file(tmp_path), *options]) == 1
    assert problem in capsys.readouterr().err
    assert asked == []


def test_cli_eval_reports_a_broken_question_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    use_eval_fakes(monkeypatch, tmp_path, answers_with_a_tool)
    broken = EVAL_QUESTIONS.replace("category: lookup", "category: trivia")
    assert main(["eval", "--questions", question_file(tmp_path, broken)]) == 1
    assert "falcon-year: category: " in capsys.readouterr().err
