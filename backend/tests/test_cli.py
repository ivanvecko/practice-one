"""The `mcu-guide` commands, run in-process against the test database and the fakes."""

from pathlib import Path

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide import cli
from mcu_guide.cli import main
from mcu_guide.config import Settings, get_settings
from mcu_guide.db.models import WikiChunk
from mcu_guide.importer.mcuapi_client import McuApiClient
from mcu_guide.wiki.wikimedia_client import WikimediaClient
from tests.fakes.catalog import seed_catalog
from tests.fakes.chat_model import FakeChatModel, FakeReply, call_tool
from tests.fakes.embedder import FakeEmbedder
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


@pytest.mark.parametrize("command", ["import", "wiki", "embed"])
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
