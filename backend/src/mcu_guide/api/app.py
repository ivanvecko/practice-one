"""The FastAPI app: the chat, the health check and the three list endpoints.

`create_app` takes what the routes need as one plain object, `AppDependencies`, and the
routes are closures over it, like a Swift view that gets its dependencies through its
initializer. So the tests pass a scripted turn runner, a canned health report or the test
database, and `mcu-guide serve` passes the real ones. FastAPI's own dependency injection
(`Depends`) isn't used: it would hide where the dependencies come from.
"""

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from mcu_guide.agent.model import ChatMessage
from mcu_guide.agent.terminal import TurnRunner
from mcu_guide.api.lists import list_router
from mcu_guide.api.schemas import ChatEvent, ChatRequest, ChatTurn, ErrorDetail, HealthReport
from mcu_guide.api.stream import stream_turn
from mcu_guide.db.base import connection_problem


@dataclass(frozen=True)
class AppDependencies:
    """Everything the routes need from outside, in one place."""

    run_turn: TurnRunner  # answers one chat question (the same runner `make chat` uses)
    check_health: Callable[[], HealthReport]  # the health check's report
    open_session: Callable[[], Session]  # a new database session, for the list endpoints


def history_messages(turns: Sequence[ChatTurn]) -> list[ChatMessage]:
    """The conversation as the loop takes it: a user and an assistant message per turn,
    as the terminal chat keeps it. The loop keeps only the last few turns."""
    messages: list[ChatMessage] = []
    for turn in turns:
        messages += [ChatMessage("user", turn.question), ChatMessage("assistant", turn.answer)]
    return messages


def create_app(deps: AppDependencies) -> FastAPI:
    """The app, with its routes reading from `deps`."""
    app = FastAPI(title="MCU Guide", version="0.1.0")

    @app.exception_handler(OperationalError)
    async def database_down(request: Request, error: OperationalError) -> JSONResponse:
        """Postgres stopped while the backend runs: say so with the health check's own
        advice (HTTP 503), instead of a bare HTTP 500."""
        body = ErrorDetail(detail=connection_problem(error))
        return JSONResponse(status_code=503, content=body.model_dump())

    @app.post("/api/chat", response_class=EventSourceResponse)
    async def chat(request: ChatRequest) -> AsyncIterator[ChatEvent]:
        """Answers the question, streaming the agent's events as server-sent events:
        `step` per tool call, `answer_delta` pieces of the answer, and `done` at the end,
        or `error` if the turn fails. FastAPI sends a keep-alive comment every 15 s while
        nothing else is sent."""
        turn = deps.run_turn(history_messages(request.history), request.question)
        # `aclosing` closes the stream (and so the turn) when this function is stopped,
        # also while it waits at its own `yield`: an `async for` left early doesn't close
        # the generator it reads by itself.
        async with aclosing(stream_turn(turn)) as events:
            async for event in events:
                yield event

    @app.get(
        "/api/health",
        responses={
            503: {"model": HealthReport, "description": "Something the chat needs isn't working."}
        },
    )
    def health(response: Response) -> HealthReport:
        """Whether the database, Ollama and both models are ready. 200 when they all are,
        503 when one isn't, with the same report either way."""
        report = deps.check_health()
        if not report.ok:
            response.status_code = 503
        return report

    app.include_router(list_router(deps.open_session))
    return app
