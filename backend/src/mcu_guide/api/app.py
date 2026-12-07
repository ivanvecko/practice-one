"""The FastAPI app: `POST /api/chat` and `GET /api/health`.

`create_app` takes what the routes need as plain arguments, and the routes are closures
over them, like a Swift view that gets its dependencies through its initializer. So the
tests pass a scripted turn runner and a canned health report, and `mcu-guide serve`
passes the real ones. FastAPI's own dependency injection (`Depends`) isn't used: it would
hide where the dependencies come from.
"""

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import aclosing

from fastapi import FastAPI, Response
from fastapi.sse import EventSourceResponse

from mcu_guide.agent.model import ChatMessage
from mcu_guide.agent.terminal import TurnRunner
from mcu_guide.api.schemas import ChatEvent, ChatRequest, ChatTurn, HealthReport
from mcu_guide.api.stream import stream_turn


def history_messages(turns: Sequence[ChatTurn]) -> list[ChatMessage]:
    """The conversation as the loop takes it: a user and an assistant message per turn,
    as the terminal chat keeps it. The loop keeps only the last few turns."""
    messages: list[ChatMessage] = []
    for turn in turns:
        messages += [ChatMessage("user", turn.question), ChatMessage("assistant", turn.answer)]
    return messages


def create_app(run_turn: TurnRunner, check_health: Callable[[], HealthReport]) -> FastAPI:
    """The app, with `run_turn` answering chat questions (the same runner `make chat`
    uses) and `check_health` behind the health check."""
    app = FastAPI(title="MCU Guide", version="0.1.0")

    @app.post("/api/chat", response_class=EventSourceResponse)
    async def chat(request: ChatRequest) -> AsyncIterator[ChatEvent]:
        """Answers the question, streaming the agent's events as server-sent events:
        `step` per tool call, `answer_delta` pieces of the answer, and `done` at the end,
        or `error` if the turn fails. FastAPI sends a keep-alive comment every 15 s while
        nothing else is sent."""
        turn = run_turn(history_messages(request.history), request.question)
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
        report = check_health()
        if not report.ok:
            response.status_code = 503
        return report

    return app
