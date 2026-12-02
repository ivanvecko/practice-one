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

    # Wikidata finds a title's Wikipedia article by its IMDb id; Wikipedia gives the text.
    wikidata_api_url: str = "https://www.wikidata.org/w/api.php"
    wikipedia_api_url: str = "https://en.wikipedia.org/w/api.php"
    # Wikimedia limits API clients per minute (new in 2026): 10 requests/min for a
    # User-Agent without contact information, like the generic default above, and 200/min
    # for one with contact information (a website or email). 6.5 s stays under 10/min.
    # With contact information in HTTP_USER_AGENT, 0.35 s stays under 200/min.
    wikimedia_min_request_interval_s: float = 6.5

    # Ollama runs natively (a Homebrew service) and makes the embeddings.
    ollama_base_url: str = "http://localhost:11434"
    # Stored next to every embedding, so changing it re-embeds every chunk. An exact tag
    # (not "latest") means the stored name always identifies the exact model build.
    embed_model: str = "nomic-embed-text:v1.5"

    # The agent's chat model (`mcu-guide chat`). Pull it first: `ollama pull qwen3:8b`.
    chat_model: str = "qwen3:8b"
    # How many tokens the model sees at once: system prompt, tools, history and tool
    # results. Ollama's own default is much smaller, so it is always sent explicitly.
    chat_num_ctx: int = 12288
    # qwen3 "thinks" (writes hidden reasoning) before answering unless told not to. Off,
    # because on an M1 Pro that adds a long wait before every tool call.
    chat_think: bool = False


def get_settings() -> Settings:
    """Returns fresh settings on every call (no cache), so tests can change env vars."""
    return Settings()
