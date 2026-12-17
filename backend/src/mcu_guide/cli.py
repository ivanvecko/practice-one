"""Command line entry point: `uv run mcu-guide <command>` (see `[project.scripts]` in
pyproject.toml).

- `import`: copy all MCUAPI data into the database (stage 1).
- `wiki`: match titles to Wikipedia, store their story text as chunks, and embed them.
- `embed`: only embed the chunks that still need it (for example after Ollama was down,
  or after changing EMBED_MODEL). Doesn't ask Wikipedia anything.
- `chat`: ask the agent questions in the terminal (stage 3). Needs Ollama and CHAT_MODEL.
- `eval`: ask the eval questions (`evals/questions.yaml`) through the same agent loop,
  score the answers, and save the full results (stage 4). Needs Ollama.
- `serve`: serve the chat API for the web app on http://127.0.0.1:8000 (stage 6). The
  same agent loop as `chat`, answering over HTTP. Needs Ollama.
- `openapi`: print the API's OpenAPI schema, which `make types` turns into the
  frontend's TypeScript types.
"""

import argparse
import json
import sys
import time
from collections.abc import Generator, Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import NoReturn

import httpx
import ollama
import uvicorn
from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.agent.events import AgentEvent
from mcu_guide.agent.loop import run_turn
from mcu_guide.agent.model import ChatMessage, ChatModel, OllamaChatModel
from mcu_guide.agent.terminal import TurnRunner, run_chat
from mcu_guide.agent.tools import Toolbox
from mcu_guide.api.app import AppDependencies, create_app
from mcu_guide.api.health import OLLAMA_TIMEOUT_S, health_report
from mcu_guide.config import Settings, get_settings
from mcu_guide.db.base import connection_problem, make_engine, make_session_factory
from mcu_guide.db.schema_version import schema_problem
from mcu_guide.embeddings import Embedder, EmbeddingError, OllamaEmbedder
from mcu_guide.evaluation.names import load_name_index
from mcu_guide.evaluation.questions import (
    CATEGORIES,
    QUESTIONS_PATH,
    Question,
    QuestionFileError,
    load_questions,
)
from mcu_guide.evaluation.report import (
    EvalRun,
    RunResult,
    count,
    progress_line,
    render_report,
    run_details,
    save_results,
)
from mcu_guide.evaluation.run import run_eval
from mcu_guide.importer.mcuapi_client import McuApiClient, McuApiError
from mcu_guide.importer.run import MassDeleteError, run_import
from mcu_guide.wiki.overrides import OVERRIDES_PATH, load_overrides
from mcu_guide.wiki.run import embed_pending_chunks, run_wiki
from mcu_guide.wiki.wikimedia_client import WikimediaClient, WikimediaError

# backend/evals/results: git ignores it, because the results quote Wikipedia text.
EVAL_RESULTS_DIR = QUESTIONS_PATH.parent / "results"

# Only this computer can reach the API: the Vite dev server forwards the page's requests.
SERVE_HOST = "127.0.0.1"
SERVE_PORT = 8000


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
    add_eval_parser(commands)
    commands.add_parser(
        "serve", help="Serve the chat API for the web app on http://127.0.0.1:8000."
    )
    commands.add_parser("openapi", help="Print the API's OpenAPI schema (for `make types`).")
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
        case "eval":
            return eval_command(settings, args)
        case "serve":
            return serve_command(settings)
        case "openapi":
            return openapi_command()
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
    """False (after saying what to do) if the database can't be reached, or needs
    `make migrate` first. This is each command's first use of the database, so a stopped
    Postgres is reported here, with how to start it, instead of as a traceback."""
    try:
        problem = schema_problem(engine)
    except OperationalError as error:
        problem = connection_problem(error)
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
        embedder = build_embedder(settings)
        model = build_chat_model(settings)
        try:
            run_chat(make_turn_runner(make_session_factory(engine), embedder, model), model.name)
        finally:
            model.close()
            embedder.close()
        return 0
    finally:
        engine.dispose()


def make_turn_runner(
    session_factory: sessionmaker[Session], embedder: Embedder, model: ChatModel
) -> TurnRunner:
    """What answers one chat question, for the terminal chat and the web app alike."""

    def turn(history: Sequence[ChatMessage], question: str) -> Generator[AgentEvent]:
        # Each turn reads through its own session, so it sees the data as it is now
        # (for example after a `make import` in another terminal).
        today = date.today()  # one day for the prompt and the tools' "upcoming"
        with session_factory() as session:
            toolbox = Toolbox(session, embedder, today)
            yield from run_turn(model, toolbox, history, question, today)

    return turn


def serve_command(settings: Settings) -> int:
    engine = make_engine(settings.database_url)
    try:
        if not schema_is_current(engine):
            return 1
        embedder = build_embedder(settings)
        model = build_chat_model(settings)
        http = build_ollama_http(settings)
        try:
            session_factory = make_session_factory(engine)
            app = create_app(
                AppDependencies(
                    run_turn=make_turn_runner(session_factory, embedder, model),
                    check_health=lambda: health_report(engine, http, settings),
                    open_session=session_factory,
                )
            )
            run_server(app, SERVE_HOST, SERVE_PORT)
        finally:
            http.close()
            model.close()
            embedder.close()
        return 0
    finally:
        engine.dispose()


def run_server(app: FastAPI, host: str, port: int) -> None:
    """Serves the app until Ctrl-C. The tests replace this function."""
    uvicorn.run(app, host=host, port=port)


def build_ollama_http(settings: Settings) -> httpx.Client:
    """The HTTP client the health check asks Ollama with. The tests replace this function."""
    return httpx.Client(timeout=OLLAMA_TIMEOUT_S)


def openapi_command() -> int:
    print(openapi_schema(), end="")
    return 0


def openapi_schema() -> str:
    """The API's OpenAPI schema as JSON. It only describes the routes, so the app gets
    stand-ins that fail if anything calls them."""
    stand_ins = AppDependencies(
        run_turn=_not_running, check_health=_not_running, open_session=_not_running
    )
    return json.dumps(create_app(stand_ins).openapi(), indent=2) + "\n"


def _not_running(*args: object) -> NoReturn:
    raise RuntimeError("Only the schema was asked for: nothing serves this app.")


def add_eval_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser(
        "eval",
        help="Ask the eval questions through the agent and score the answers.",
        description="Asks every eval question through the agent (the same loop as `chat`), "
        "scores the answers, prints a report and saves the full results as JSON.",
    )
    parser.add_argument(
        "--questions",
        type=Path,
        default=QUESTIONS_PATH,
        metavar="PATH",
        help="The question file (default: evals/questions.yaml).",
    )
    parser.add_argument(
        "--category", choices=CATEGORIES, help="Only the questions of this category."
    )
    parser.add_argument(
        "--question",
        action="append",
        dest="question_ids",
        metavar="ID",
        help="Only this question. Repeat the option for more than one.",
    )
    parser.add_argument("--model", metavar="NAME", help="The chat model (default: CHAT_MODEL).")
    parser.add_argument(
        "--temperature",
        type=float,
        metavar="T",
        help="Sampling temperature, for example 0 (default: the model's own).",
    )
    parser.add_argument(
        "--seed", type=int, default=1, metavar="S", help="The first run's seed (default: 1)."
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        metavar="N",
        help="Ask every question N times, with seeds S, S+1, ... (default: 1).",
    )
    parser.add_argument(
        "--show-answers",
        action="store_true",
        help="Print each run's tool calls and answer as it finishes.",
    )


def eval_command(settings: Settings, args: argparse.Namespace) -> int:
    try:
        question_set = load_questions(args.questions)
    except QuestionFileError as error:
        print(f"Can't use the question file. {error}", file=sys.stderr)
        return 1
    questions = choose_questions(question_set.questions, args.question_ids, args.category)
    if questions is None:
        return 1
    if args.repeat < 1:
        print("--repeat must be 1 or more.", file=sys.stderr)
        return 1
    seeds = tuple(range(args.seed, args.seed + args.repeat))
    model_settings = settings.model_copy(update={"chat_model": args.model or settings.chat_model})

    engine = make_engine(settings.database_url)
    try:
        if not schema_is_current(engine):
            return 1
        session_factory = make_session_factory(engine)
        with session_factory() as session:
            names = load_name_index(session)
        embedder = build_embedder(settings)

        def make_model(seed: int) -> ChatModel:
            return build_chat_model(model_settings, temperature=args.temperature, seed=seed)

        @contextmanager
        def open_tools() -> Iterator[Toolbox]:
            # Each question reads through its own session, as each chat turn does.
            with session_factory() as session:
                yield Toolbox(session, embedder, question_set.today)

        started_at = datetime.now()
        total = len(questions) * len(seeds)
        print(
            f"Asking {count(len(questions), 'question')} x {count(len(seeds), 'seed')} with "
            f"{model_settings.chat_model}. Ctrl-C stops and reports what finished.",
            flush=True,
        )
        results: list[RunResult] = []
        unexpected: Exception | None = None
        try:
            for result in run_eval(
                questions, question_set.today, seeds, make_model, open_tools, names
            ):
                results.append(result)
                print(progress_line(result, len(results), total), flush=True)
                if args.show_answers:
                    print(run_details(result), flush=True)
        except KeyboardInterrupt:
            print(f"(stopped: {len(results)} of {total} runs finished)")
        except Exception as error:
            # A bug or a database error (a model error is recorded on its run instead).
            # Keep what finished, then raise it again below, after the report.
            unexpected = error
            print(
                f"(stopped by an unexpected error: {len(results)} of {total} runs finished)",
                file=sys.stderr,
            )
        finally:
            embedder.close()
    finally:
        engine.dispose()

    run = EvalRun(
        model=model_settings.chat_model,
        temperature=args.temperature,
        seeds=seeds,
        today=question_set.today,
        started_at=started_at,
        questions_file=str(args.questions),
        question_count=len(questions),
        questions_in_file=len(question_set.questions),
        results=tuple(results),
    )
    print()
    print(render_report(run), end="")
    print(f"Full results: {save_results(run, EVAL_RESULTS_DIR)}")
    if unexpected is not None:
        raise unexpected  # stop loudly, with the full traceback
    return 0


def choose_questions(
    questions: Sequence[Question], ids: Sequence[str] | None, category: str | None
) -> list[Question] | None:
    """The questions `--question` and `--category` pick (all when neither is given), or
    None after saying on stderr why there are none."""
    known = [question.id for question in questions]
    unknown = [question_id for question_id in ids or () if question_id not in known]
    if unknown:
        print(
            f"Unknown question id: {', '.join(unknown)}. The ids are: {', '.join(known)}",
            file=sys.stderr,
        )
        return None
    chosen = [
        question
        for question in questions
        if (not ids or question.id in ids) and (category is None or question.category == category)
    ]
    if not chosen:
        print("No question matches both --question and --category.", file=sys.stderr)
        return None
    return chosen


def build_chat_model(
    settings: Settings, temperature: float | None = None, seed: int | None = None
) -> ChatModel:
    """The real Ollama chat model. The tests replace this function. The long timeout is
    for the first question, which waits while Ollama loads the model (about 5 GB) into
    memory. The chat leaves `temperature` and `seed` to the model; the eval sets them."""
    client = ollama.Client(host=settings.ollama_base_url, timeout=300.0)
    return OllamaChatModel(
        client,
        settings.chat_model,
        num_ctx=settings.chat_num_ctx,
        think=settings.chat_think,
        temperature=temperature,
        seed=seed,
    )


def build_embedder(settings: Settings) -> Embedder:
    """The real Ollama embedder. The tests replace this function. The long timeout is for
    the first request, which waits while Ollama loads the model into memory."""
    return OllamaEmbedder(
        httpx.Client(timeout=120.0), base_url=settings.ollama_base_url, model=settings.embed_model
    )
