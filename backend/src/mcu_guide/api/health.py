"""The health check behind `GET /api/health`: is everything the chat needs running?

Four checks, each with a message a person can act on:

1. Database: it connects, its schema is current, and it has titles.
2. Ollama: it answers.
3. Chat model and 4. Embedding model: Ollama has each one pulled.

Each check catches only the failures it expects (Postgres down, Ollama down). Anything
else is a bug, and is raised, so it shows up as an error with a traceback instead of
looking like a failed check.
"""

import httpx
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import OperationalError

from mcu_guide.api.schemas import HealthCheck, HealthReport
from mcu_guide.config import Settings
from mcu_guide.db.models import Title
from mcu_guide.db.schema_version import schema_problem

# Ollama answers its model list at once when it runs. Waiting longer would only make the
# page wait when it doesn't.
OLLAMA_TIMEOUT_S = 3.0

OLLAMA_DOWN = "Can't check while Ollama is down."


def check_database(engine: Engine) -> HealthCheck:
    name = "Database"
    try:
        problem = schema_problem(engine)
        if problem is not None:
            return HealthCheck(name=name, ok=False, message=problem)
        with engine.connect() as connection:
            count = connection.scalar(select(func.count()).select_from(Title)) or 0
    except OperationalError as error:
        # psycopg's message runs over several lines; the first says what failed.
        reason = str(error.orig or error).splitlines()[0]
        return HealthCheck(
            name=name,
            ok=False,
            message=f"Can't connect ({reason}). Is Postgres running? "
            "Start it with `brew services start postgresql@18`.",
        )
    if count == 0:
        return HealthCheck(
            name=name, ok=False, message="The database has no titles yet. Run `make import wiki`."
        )
    return HealthCheck(name=name, ok=True, message=f"Connected. {count} titles.")


def check_ollama(
    http: httpx.Client, base_url: str, chat_model: str, embed_model: str
) -> list[HealthCheck]:
    """Three checks from one request: Ollama itself, then each model."""
    pulled: set[str] | None = None  # None: Ollama didn't answer, so the models are unknown
    try:
        response = http.get(f"{base_url.rstrip('/')}/api/tags")
    except httpx.TransportError:
        ollama = HealthCheck(
            name="Ollama",
            ok=False,
            message=f"Not reachable at {base_url}. Start it with `brew services start ollama`.",
        )
    else:
        if response.status_code == 200:
            ollama = HealthCheck(name="Ollama", ok=True, message=f"Running at {base_url}.")
            pulled = {_with_tag(model["name"]) for model in response.json()["models"]}
        else:
            message = f"Answered HTTP {response.status_code} at {base_url}."
            ollama = HealthCheck(name="Ollama", ok=False, message=message)
    return [
        ollama,
        _model_check("Chat model", chat_model, pulled),
        _model_check("Embedding model", embed_model, pulled),
    ]


def health_report(engine: Engine, http: httpx.Client, settings: Settings) -> HealthReport:
    checks = [
        check_database(engine),
        *check_ollama(http, settings.ollama_base_url, settings.chat_model, settings.embed_model),
    ]
    return HealthReport(
        ok=all(check.ok for check in checks), chat_model=settings.chat_model, checks=checks
    )


def _model_check(name: str, model: str, pulled: set[str] | None) -> HealthCheck:
    if pulled is None:
        return HealthCheck(name=name, ok=False, message=OLLAMA_DOWN)
    if _with_tag(model) in pulled:
        return HealthCheck(name=name, ok=True, message=f"{model} is pulled.")
    return HealthCheck(
        name=name, ok=False, message=f"{model} isn't pulled. Run `ollama pull {model}`."
    )


def _with_tag(model: str) -> str:
    """The name with its tag, the way Ollama reads it: "qwen3" means "qwen3:latest". Only
    the part after the last "/" can have a tag (a registry address may have a port)."""
    return model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"
