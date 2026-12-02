"""Command line entry point: `uv run mcu-guide <command>` (see `[project.scripts]` in
pyproject.toml).

- `import`: copy all MCUAPI data into the database (stage 1).
- `wiki`: match titles to Wikipedia, store their story text as chunks, and embed them.
- `embed`: only embed the chunks that still need it (for example after Ollama was down,
  or after changing EMBED_MODEL). Doesn't ask Wikipedia anything.
- `chat`: ask the agent questions in the terminal (stage 3). Needs Ollama and CHAT_MODEL.
"""

import argparse
import sys
import time
from collections.abc import Generator, Sequence
from datetime import date

import httpx
import ollama
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.agent.events import AgentEvent
from mcu_guide.agent.loop import run_turn
from mcu_guide.agent.model import ChatMessage, ChatModel, OllamaChatModel
from mcu_guide.agent.terminal import run_chat
from mcu_guide.agent.tools import Toolbox
from mcu_guide.config import Settings, get_settings
from mcu_guide.db.base import make_engine, make_session_factory
from mcu_guide.db.schema_version import schema_problem
from mcu_guide.embeddings import Embedder, EmbeddingError, OllamaEmbedder
from mcu_guide.importer.mcuapi_client import McuApiClient, McuApiError
from mcu_guide.importer.run import MassDeleteError, run_import
from mcu_guide.wiki.overrides import OVERRIDES_PATH, load_overrides
from mcu_guide.wiki.run import embed_pending_chunks, run_wiki
from mcu_guide.wiki.wikimedia_client import WikimediaClient, WikimediaError


def main(argv: Sequence[str] | None = None) -> int:
    """Returns the process exit code: 0 on success, 1 on failure."""
    parser = argparse.ArgumentParser(prog="mcu-guide", description="MCU Guide backend commands.")
    commands = parser.add_subparsers(dest="command", required=True)
    import_parser = commands.add_parser("import", help="Copy all MCUAPI data into the database.")
    import_parser.add_argument(
        "--allow-mass-delete",
        action="store_true",
        help="Let the import delete a large part of a table (for when MCUAPI really did "
        "remove that many records).",
    )
    commands.add_parser(
        "wiki", help="Match titles to Wikipedia, store their story text, and embed it."
    )
    commands.add_parser("embed", help="Embed the stored Wikipedia text that still needs it.")
    commands.add_parser("chat", help="Ask the MCU Guide agent questions in the terminal.")
    args = parser.parse_args(argv)

    settings = get_settings()
    match args.command:
        case "import":
            return import_command(settings, allow_mass_delete=args.allow_mass_delete)
        case "wiki":
            return wiki_command(settings)
        case "embed":
            return embed_command(settings)
        case "chat":
            return chat_command(settings)
        case _:
            parser.error(f"unknown command {args.command}")


def import_command(settings: Settings, allow_mass_delete: bool = False) -> int:
    engine = make_engine(settings.database_url)
    if not schema_is_current(engine):
        engine.dispose()
        return 1
    client = build_client(settings)
    try:
        report = run_import(
            make_session_factory(engine), client, allow_mass_delete=allow_mass_delete
        )
    except McuApiError as error:
        print(f"Import failed: {error}. The database was not changed.", file=sys.stderr)
        return 1
    except MassDeleteError as error:
        print(
            f"Import stopped: {error}. The database was not changed.\n"
            "MCUAPI may have sent incomplete data. If it really removed these records, run "
            "`uv run mcu-guide import --allow-mass-delete` in backend/.",
            file=sys.stderr,
        )
        return 1
    finally:
        client.close()
        engine.dispose()
    print(report.summary())
    return 0


def build_client(settings: Settings) -> McuApiClient:
    """The real MCUAPI client. The tests replace this function with one that returns a
    client for the fake MCUAPI."""
    http = httpx.Client(headers={"User-Agent": settings.http_user_agent}, timeout=30.0)
    return McuApiClient(
        http,
        base_url=settings.mcuapi_base_url,
        min_interval_s=settings.mcuapi_min_request_interval_s,
    )


def wiki_command(settings: Settings) -> int:
    engine = make_engine(settings.database_url)
    try:
        if not schema_is_current(engine):
            return 1
        session_factory = make_session_factory(engine)
        client = build_wikimedia_client(settings)
        try:
            report = run_wiki(session_factory, client, load_overrides(OVERRIDES_PATH))
        except WikimediaError as error:
            print(f"Wikipedia step failed: {error}. The database was not changed.", file=sys.stderr)
            return 1
        finally:
            client.close()
        if report.titles == 0:
            print("No titles in the database. Run `make import` first.", file=sys.stderr)
            return 1
        print(report.summary())
        return embed_and_report(session_factory, settings)
    finally:
        engine.dispose()


def embed_command(settings: Settings) -> int:
    engine = make_engine(settings.database_url)
    try:
        if not schema_is_current(engine):
            return 1
        return embed_and_report(make_session_factory(engine), settings)
    finally:
        engine.dispose()


def schema_is_current(engine: Engine) -> bool:
    """False (after saying what to do) if the database needs `make migrate` first."""
    problem = schema_problem(engine)
    if problem is not None:
        print(problem, file=sys.stderr)
    return problem is None


def embed_and_report(session_factory: sessionmaker[Session], settings: Settings) -> int:
    embedder = build_embedder(settings)
    started_at = time.monotonic()
    try:
        count = embed_pending_chunks(session_factory, embedder)
    except EmbeddingError as error:
        print(
            f"Embedding failed: {error}. The Wikipedia text was saved; "
            "run `make embed` once that is fixed.",
            file=sys.stderr,
        )
        return 1
    finally:
        embedder.close()
    print(f"Embedded {count} chunks with {embedder.model} in {time.monotonic() - started_at:.1f}s")
    return 0


def build_wikimedia_client(settings: Settings) -> WikimediaClient:
    """The real Wikidata/Wikipedia client. The tests replace this function."""
    http = httpx.Client(headers={"User-Agent": settings.http_user_agent}, timeout=30.0)
    return WikimediaClient(
        http,
        wikidata_url=settings.wikidata_api_url,
        wikipedia_url=settings.wikipedia_api_url,
        min_interval_s=settings.wikimedia_min_request_interval_s,
    )


def chat_command(settings: Settings) -> int:
    engine = make_engine(settings.database_url)
    try:
        if not schema_is_current(engine):
            return 1
        session_factory = make_session_factory(engine)
        embedder = build_embedder(settings)
        model = build_chat_model(settings)

        def turn(history: Sequence[ChatMessage], question: str) -> Generator[AgentEvent]:
            # Each turn reads through its own session, so it sees the data as it is now
            # (for example after a `make import` in another terminal).
            today = date.today()  # one day for the prompt and the tools' "upcoming"
            with session_factory() as session:
                toolbox = Toolbox(session, embedder, today)
                yield from run_turn(model, toolbox, history, question, today)

        try:
            run_chat(turn, model.name)
        finally:
            model.close()
            embedder.close()
        return 0
    finally:
        engine.dispose()


def build_chat_model(settings: Settings) -> ChatModel:
    """The real Ollama chat model. The tests replace this function. The long timeout is
    for the first question, which waits while Ollama loads the model (about 5 GB) into
    memory."""
    client = ollama.Client(host=settings.ollama_base_url, timeout=300.0)
    return OllamaChatModel(
        client, settings.chat_model, num_ctx=settings.chat_num_ctx, think=settings.chat_think
    )


def build_embedder(settings: Settings) -> Embedder:
    """The real Ollama embedder. The tests replace this function. The long timeout is for
    the first request, which waits while Ollama loads the model into memory."""
    return OllamaEmbedder(
        httpx.Client(timeout=120.0), base_url=settings.ollama_base_url, model=settings.embed_model
    )
