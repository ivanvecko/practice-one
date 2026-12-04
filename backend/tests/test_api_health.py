"""The health checks: the test database for the database check, a faked Ollama for the rest."""

from collections.abc import Callable

import httpx
import pytest
from pydantic_settings import SettingsConfigDict
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.api import health
from mcu_guide.api.health import check_database, check_ollama, health_report
from mcu_guide.api.schemas import HealthCheck
from mcu_guide.config import Settings
from mcu_guide.db.base import make_engine
from tests.fakes.catalog import seed_catalog

URL = "http://ollama.test:11434"
CHAT = "qwen3:8b"
EMBED = "nomic-embed-text:v1.5"


class SettingsWithoutEnvFile(Settings):
    """Ignores the local `.env`, so only the values a test passes count."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore")


def client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def tags(*names: str) -> Callable[[httpx.Request], httpx.Response]:
    """An Ollama whose /api/tags lists these models."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == f"{URL}/api/tags"
        return httpx.Response(200, json={"models": [{"name": n, "model": n} for n in names]})

    return handler


def refusing(request: httpx.Request) -> httpx.Response:
    """An Ollama that isn't running."""
    raise httpx.ConnectError("Connection refused", request=request)


def test_database_check_counts_titles(
    session_factory: sessionmaker[Session], engine: Engine
) -> None:
    seed_catalog(session_factory)
    assert check_database(engine) == HealthCheck(
        name="Database", ok=True, message="Connected. 6 titles."
    )


def test_database_check_reports_an_empty_database(
    session_factory: sessionmaker[Session], engine: Engine
) -> None:
    check = check_database(engine)
    assert not check.ok
    assert check.message == "The database has no titles yet. Run `make import wiki`."


def test_database_check_says_how_to_start_postgres_when_unreachable() -> None:
    unreachable = make_engine("postgresql+psycopg://localhost:1/nothing")
    check = check_database(unreachable)
    unreachable.dispose()
    assert not check.ok
    assert check.message.startswith("Can't connect (")
    assert "Start it with `brew services start postgresql@18`." in check.message


def test_database_check_reports_an_outdated_schema(
    session_factory: sessionmaker[Session], engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_catalog(session_factory)
    monkeypatch.setattr(health, "schema_problem", lambda engine: "… Run `make migrate` first.")
    assert check_database(engine) == HealthCheck(
        name="Database", ok=False, message="… Run `make migrate` first."
    )


def test_ollama_checks_find_both_models() -> None:
    checks = check_ollama(client(tags(CHAT, EMBED)), URL, CHAT, EMBED)
    assert checks == [
        HealthCheck(name="Ollama", ok=True, message=f"Running at {URL}."),
        HealthCheck(name="Chat model", ok=True, message="qwen3:8b is pulled."),
        HealthCheck(name="Embedding model", ok=True, message="nomic-embed-text:v1.5 is pulled."),
    ]


def test_ollama_checks_name_a_missing_model_and_how_to_pull_it() -> None:
    _, chat, embed = check_ollama(client(tags(EMBED)), URL, CHAT, EMBED)
    assert chat == HealthCheck(
        name="Chat model", ok=False, message="qwen3:8b isn't pulled. Run `ollama pull qwen3:8b`."
    )
    assert embed.ok


def test_ollama_checks_say_how_to_start_ollama_when_unreachable() -> None:
    ollama, chat, embed = check_ollama(client(refusing), URL, CHAT, EMBED)
    assert ollama.message == f"Not reachable at {URL}. Start it with `brew services start ollama`."
    assert chat.message == embed.message == "Can't check while Ollama is down."
    assert not (ollama.ok or chat.ok or embed.ok)


def test_ollama_checks_report_another_status() -> None:
    ollama, chat, _ = check_ollama(client(lambda request: httpx.Response(500)), URL, CHAT, EMBED)
    assert ollama == HealthCheck(name="Ollama", ok=False, message=f"Answered HTTP 500 at {URL}.")
    assert chat.message == "Can't check while Ollama is down."


def test_a_model_without_a_tag_matches_latest() -> None:
    _, chat, _ = check_ollama(client(tags("qwen3:latest")), URL, "qwen3", "qwen3:latest")
    assert chat.ok


def test_health_report_is_ok_only_when_every_check_passes(
    session_factory: sessionmaker[Session], engine: Engine
) -> None:
    seed_catalog(session_factory)
    settings = SettingsWithoutEnvFile(chat_model=CHAT, embed_model=EMBED, ollama_base_url=URL)
    good = health_report(engine, client(tags(CHAT, EMBED)), settings)
    assert good.ok and good.chat_model == CHAT
    assert [check.name for check in good.checks] == [
        "Database",
        "Ollama",
        "Chat model",
        "Embedding model",
    ]
    assert not health_report(engine, client(tags(CHAT)), settings).ok
