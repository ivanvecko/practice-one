import pytest

from mcu_guide.config import Settings


def test_env_overrides_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/other")
    monkeypatch.setenv("HTTP_USER_AGENT", "custom-agent/1.0")
    settings = Settings()
    assert settings.database_url == "postgresql+psycopg://localhost/other"
    assert settings.http_user_agent == "custom-agent/1.0"
    assert settings.mcuapi_base_url == "https://mcuapi.up.railway.app/api/v1"
