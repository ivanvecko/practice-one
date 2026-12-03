"""A small chat in the terminal: `make chat`.

It reads a question, runs one agent turn, and prints the turn's events as they come:

    you> When did Copper Falcon come out?
      · search {"query":"Copper Falcon"} → 2 matches: Copper Falcon (2008 movie, MCU), …
      · get_title {"title":"title:movie:1"} → Copper Falcon (2008 movie, MCU)
    guide> Copper Falcon came out on 2 May 2008.
      Sources:
       - Copper Falcon (2008 movie, MCU) [title:movie:1]
      (2 tool rounds, 3.1s, prompt 2210 tokens)
"""

import json
import sys
from collections.abc import Callable, Generator, Sequence
from contextlib import closing
from typing import TextIO

from mcu_guide.agent.events import AgentEvent, AnswerDelta, ToolStep, TurnDone
from mcu_guide.agent.model import ChatMessage, ChatModelError

# One agent turn: the conversation so far and the new question in, events out.
# A generator (not just an iterator), so a turn stopped with Ctrl-C can be closed at once,
# which also closes its database session.
TurnRunner = Callable[[Sequence[ChatMessage], str], Generator[AgentEvent]]

GREETING = (
    "MCU Guide chat ({model}). Ask about Marvel movies and shows. "
    "/new starts over, /quit or Ctrl-D leaves."
)


def run_chat(
    run: TurnRunner,
    model_name: str,
    read_line: Callable[[str], str] | None = None,
    out: TextIO | None = None,
) -> None:
    """Chats until /quit, Ctrl-D or Ctrl-C at the prompt.

    `read_line` and `out` default to `input` and `sys.stdout`, looked up when the chat
    starts (a default written in the signature would be fixed at import, before tests or
    a caller could redirect them).
    """
    read = read_line or input
    output = out or sys.stdout
    print(GREETING.format(model=model_name), file=output)
    history: list[ChatMessage] = []
    while True:
        try:
            question = read("you> ").strip()
        # Either error (Python 3.14 allows the list without parentheses): Ctrl-D, Ctrl-C.
        except EOFError, KeyboardInterrupt:
            print(file=output)  # end the prompt's line before the shell prompt comes back
            return
        if not question:
            continue
        if question == "/quit":
            return
        if question == "/new":
            history.clear()
            print("Started a new chat.", file=output)
            continue
        done = _show_turn(run, history, question, output)
        if done is not None:
            # Only finished turns join the history: a failed or stopped one is forgotten.
            history += [ChatMessage("user", question), ChatMessage("assistant", done.answer)]


def _show_turn(
    run: TurnRunner, history: Sequence[ChatMessage], question: str, out: TextIO
) -> TurnDone | None:
    """Prints one turn as it happens. Returns its TurnDone, or None if it failed or was
    stopped."""
    answering = False  # "guide> " is printed and the answer's text is on the line
    last_text = ""

    def end_answer_line() -> None:
        nonlocal answering
        if answering and not last_text.endswith("\n"):
            print(file=out)
        answering = False

    try:
        with closing(run(history, question)) as events:
            for event in events:
                match event:
                    case ToolStep():
                        end_answer_line()
                        print(_step_line(event), file=out)
                    case AnswerDelta(text=text):
                        if not answering:
                            text = text.lstrip("\n")  # no blank lines right after "guide> "
                            if not text:
                                continue
                            out.write("guide> ")
                            answering = True
                        out.write(text)
                        out.flush()
                        last_text = text
                    case TurnDone():
                        end_answer_line()
                        _print_done(event, out)
                        return event
    except ChatModelError as error:
        end_answer_line()
        print(f"Chat model error: {error}", file=out)
    except KeyboardInterrupt:
        end_answer_line()
        print("(stopped)", file=out)
    return None


def _step_line(step: ToolStep) -> str:
    """For example `  · get_title {"title":"title:movie:1"} → Copper Falcon (…)`."""
    mark = "·" if step.ok else "✗"
    arguments = json.dumps(step.arguments, separators=(",", ":"), ensure_ascii=False)
    return f"  {mark} {step.tool} {arguments} → {step.summary}"


def _print_done(done: TurnDone, out: TextIO) -> None:
    if done.sources:
        print("  Sources:", file=out)
        for source in done.sources:
            print(f"   - {source.label} [{source.ref}]", file=out)
        if any(source.ref.startswith("wiki:") for source in done.sources):
            print("   Wikipedia text is CC BY-SA.", file=out)

    if done.tool_calls:
        rounds = "round" if done.tool_rounds == 1 else "rounds"
        stats = [f"{done.tool_rounds} tool {rounds}"]
    else:
        stats = ["no tools used"]
    stats.append(f"{done.duration_s:.1f}s")
    if done.prompt_tokens is not None:
        stats.append(f"prompt {done.prompt_tokens} tokens")
    print(f"  ({', '.join(stats)})", file=out)
    print(file=out)  # a blank line between turns
