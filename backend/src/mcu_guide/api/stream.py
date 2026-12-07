"""One agent turn as an async stream of chat events, for the server-sent event response.

The agent loop is blocking code: it waits on Ollama and on the database. The server is
async: one event loop serves every request, so blocking it would freeze them all. So each
turn runs in a worker thread of its own, which hands every event back to the event loop
through a queue. In Swift terms: a blocking job on a background queue that posts each
result back to the main actor.

When the browser goes away (the tab closes, or Stop or New chat is pressed), the server
closes this stream. Its `finally` sets a stop flag; the worker sees it after the turn's
current step and closes the turn, which ends the model call and closes the database
session, the way Ctrl-C does in `make chat`. The flag is needed: measured with FastAPI
0.165, a turn left to the framework either kept running after the browser left, or stayed
open until garbage collection happened to run.
"""

import asyncio
import logging
import threading
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import closing

from mcu_guide.agent.events import AgentEvent
from mcu_guide.agent.model import ChatModelError
from mcu_guide.api.schemas import ChatEvent, ErrorEvent, to_chat_event

logger = logging.getLogger(__name__)

UNEXPECTED_ERROR = "The backend failed while answering ({name}). Its terminal shows the details."


class _End:
    """Handed over after a turn's last event."""


# What the worker hands over: an event, the exception that ended the turn, or the end.
_Item = AgentEvent | Exception | _End


async def stream_turn(turn: Generator[AgentEvent]) -> AsyncGenerator[ChatEvent]:
    """The turn's events as chat events, in order.

    A ChatModelError (for example Ollama not running) becomes an `error` event with the
    error's own message, and ends the stream. Any other exception (a bug, the database
    gone) is logged with its traceback, and becomes an `error` event that says so.
    """
    loop = asyncio.get_running_loop()
    inbox: asyncio.Queue[_Item] = asyncio.Queue()
    stop = threading.Event()

    def hand_over(item: _Item) -> None:
        """Called in the worker thread: queues `item` for the event loop."""
        try:
            loop.call_soon_threadsafe(inbox.put_nowait, item)
        except RuntimeError:  # the event loop is closed: the server is shutting down
            stop.set()

    worker = threading.Thread(
        target=_run_turn, args=(turn, hand_over, stop), name="chat-turn", daemon=True
    )
    worker.start()
    try:
        while True:
            item = await inbox.get()
            match item:
                case _End():
                    return
                case ChatModelError():
                    yield ErrorEvent(type="error", message=str(item))
                    return
                case Exception():
                    logger.error("The chat turn failed.", exc_info=item)
                    name = type(item).__name__
                    yield ErrorEvent(type="error", message=UNEXPECTED_ERROR.format(name=name))
                    return
                case _:
                    yield to_chat_event(item)
    finally:
        # No `await` here: when the browser has gone, this runs while the server is
        # cancelling the request, and an await could be cancelled too. Setting a flag
        # can't be.
        stop.set()


def _run_turn(
    turn: Generator[AgentEvent], hand_over: Callable[[_Item], None], stop: threading.Event
) -> None:
    """Runs in the worker thread: steps through the turn and hands over each event, until
    the turn ends or `stop` is set. Leaving the `with` block closes the turn either way."""
    try:
        with closing(turn):
            for event in turn:
                if stop.is_set():
                    return
                hand_over(event)
    except Exception as error:
        hand_over(error)
    else:
        hand_over(_End())
