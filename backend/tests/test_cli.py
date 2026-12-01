"""`mcu-guide import`, run in-process against the test database and the fake MCUAPI."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide import cli
from mcu_guide.cli import main
from mcu_guide.config import Settings, get_settings
from mcu_guide.importer.mcuapi_client import McuApiClient
from tests.fakes.mcuapi import FakeMcuApi, client_for, sample_dataset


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
