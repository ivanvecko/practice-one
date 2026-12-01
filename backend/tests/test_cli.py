"""`mcu-guide import`, run in-process against the test database and the fake MCUAPI."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide import cli
from mcu_guide.cli import main
from mcu_guide.config import Settings, get_settings
from mcu_guide.importer.mcuapi_client import McuApiClient
from tests.fakes.mcuapi import (
    FakeMcuApi,
    client_for,
    sample_dataset,
    sample_dataset_with_many_people,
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
