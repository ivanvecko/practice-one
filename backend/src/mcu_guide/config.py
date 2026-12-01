"""Settings, read from environment variables and the repo-root `.env` file."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> mcu_guide -> src -> backend -> repo root. Built from __file__ so the
# `.env` file is found no matter which folder a command is run from.
REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Each field can be overridden by an environment variable of the same name in
    upper case (for example `DATABASE_URL`). Real environment variables win over `.env`.
    """

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        # Later stages add more keys to `.env` (for example CHAT_MODEL); don't fail on them.
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://localhost/mcu_guide"
    test_database_url: str = "postgresql+psycopg://localhost/mcu_guide_test"
    mcuapi_base_url: str = "https://mcuapi.up.railway.app/api/v1"
    # Generic on purpose: never the owner's name or email.
    http_user_agent: str = "mcu-guide-practice/0.1"
    # 0.7 s between requests is about 85 requests/min, under MCUAPI's limit of 100.
    mcuapi_min_request_interval_s: float = 0.7


def get_settings() -> Settings:
    """Returns fresh settings on every call (no cache), so tests can change env vars."""
    return Settings()
