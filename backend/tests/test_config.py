import pytest
from pydantic_settings import SettingsConfigDict

from mcu_guide.config import Settings


def test_env_overrides_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/other")
    monkeypatch.setenv("HTTP_USER_AGENT", "custom-agent/1.0")
    settings = Settings()
    assert settings.database_url == "postgresql+psycopg://localhost/other"
    assert settings.http_user_agent == "custom-agent/1.0"
    assert settings.mcuapi_base_url == "https://mcuapi.up.railway.app/api/v1"


WIKI_AND_OLLAMA_KEYS = [
    "WIKIDATA_API_URL",
    "WIKIPEDIA_API_URL",
    "WIKIMEDIA_MIN_REQUEST_INTERVAL_S",
    "OLLAMA_BASE_URL",
    "EMBED_MODEL",
]


class SettingsWithoutEnvFile(Settings):
    """Ignores the local `.env`, so a test sees only the defaults and real env vars."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore")


def test_wiki_and_ollama_settings_have_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in WIKI_AND_OLLAMA_KEYS:
        monkeypatch.delenv(key, raising=False)
    settings = SettingsWithoutEnvFile()
    assert settings.wikidata_api_url == "https://www.wikidata.org/w/api.php"
    assert settings.wikipedia_api_url == "https://en.wikipedia.org/w/api.php"
    assert settings.wikimedia_min_request_interval_s == 6.5
    assert settings.ollama_base_url == "http://localhost:11434"
    assert settings.embed_model == "nomic-embed-text:v1.5"

    monkeypatch.setenv("EMBED_MODEL", "other-model")
    assert SettingsWithoutEnvFile().embed_model == "other-model"


CHAT_KEYS = ["CHAT_MODEL", "CHAT_NUM_CTX", "CHAT_THINK"]


def test_chat_settings_have_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in CHAT_KEYS:
        monkeypatch.delenv(key, raising=False)
    settings = SettingsWithoutEnvFile()
    assert settings.chat_model == "qwen3:8b"
    assert settings.chat_num_ctx == 12288
    assert settings.chat_think is False

    monkeypatch.setenv("CHAT_MODEL", "other:1b")
    assert SettingsWithoutEnvFile().chat_model == "other:1b"
