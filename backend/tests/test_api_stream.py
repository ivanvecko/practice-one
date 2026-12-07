"""stream_turn: a turn's events as an async stream, with errors and stopping early.

The tests drive the stream with `asyncio.run`, without HTTP. The turns are plain
generators, so no model or database is involved.
"""

import asyncio
import threading
import time
from collections.abc import Generator

import pytest

from mcu_guide.agent.events import AgentEvent, AnswerDelta, Source, ToolStep, TurnDone
from mcu_guide.agent.model import ChatModelError
from mcu_guide.api.schemas import ChatEvent, ErrorEvent
from mcu_guide.api.stream import UNEXPECTED_ERROR, stream_turn

STEP = ToolStep(
    1, "get_title", {"title": "title:movie:1"}, "Copper Falcon (2008 movie, MCU)", True, 9
)
DONE = TurnDone(
    "In 2008.", (Source("title:movie:1", "Copper Falcon (2008 movie, MCU)"),), False, 1, 1, 812, 2.3
)


def collect(turn: Generator[AgentEvent]) -> list[ChatEvent]:
    """Every event the stream yields, until it ends."""

    async def run() -> list[ChatEvent]:
        return [event async for event in stream_turn(turn)]

    return asyncio.run(run())


def scripted_turn(
    items: list[AgentEvent | Exception], closed: threading.Event
) -> Generator[AgentEvent]:
    """Yields the events in order, raises an exception where the script has one, and
    sets `closed` when the generator is closed (or finishes)."""
    try:
        for item in items:
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        closed.set()


def test_events_stream_in_order_and_end_after_done() -> None:
    closed = threading.Event()
    events = collect(scripted_turn([STEP, AnswerDelta("In 2008."), DONE], closed))
    assert [event.type for event in events] == ["step", "answer_delta", "done"]
    assert closed.wait(1)


def test_a_model_error_becomes_an_error_event() -> None:
    error = ChatModelError(
        "Ollama is not reachable at http://localhost:11434. "
        "Start it with `brew services start ollama`."
    )
    events = collect(scripted_turn([AnswerDelta("Partly"), error], threading.Event()))
    assert [event.type for event in events] == ["answer_delta", "error"]
    assert events[-1] == ErrorEvent(type="error", message=str(error))


def test_an_unexpected_error_becomes_a_generic_error_event_and_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    events = collect(scripted_turn([RuntimeError("boom")], threading.Event()))
    message = UNEXPECTED_ERROR.format(name="RuntimeError")
    assert events == [ErrorEvent(type="error", message=message)]
    assert any(
        record.exc_info is not None and "boom" in str(record.exc_info[1])
        for record in caplog.records
    )


def test_closing_the_stream_early_closes_the_turn() -> None:
    closed = threading.Event()
    produced = 0

    def endless() -> Generator[AgentEvent]:
        nonlocal produced
        try:
            while True:
                time.sleep(0.01)
                produced += 1
                yield AnswerDelta("more ")
        finally:
            closed.set()

    async def first_then_leave() -> bool:
        stream = stream_turn(endless())
        await anext(stream)
        await stream.aclose()  # what the server does when the browser goes away
        # Wait while the event loop still runs, as a server's does: a loop that has
        # closed stops the worker by itself, which would hide a missing stop.
        return await asyncio.to_thread(closed.wait, 1)

    assert asyncio.run(first_then_leave())
    assert produced < 10  # stopped after its current step, not left running


def test_the_turn_runs_outside_the_event_loop_thread() -> None:
    threads: list[int] = []

    def turn() -> Generator[AgentEvent]:
        threads.append(threading.get_ident())
        yield DONE

    collect(turn())
    assert threads and threads[0] != threading.get_ident()
