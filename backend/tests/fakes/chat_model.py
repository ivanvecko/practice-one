"""A fake chat model for tests: scripted replies, no Ollama, and a record of every call."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from mcu_guide.agent.model import ChatMessage, ChatModelError, ModelChunk, ToolCall


@dataclass(frozen=True)
class FakeReply:
    """What the fake model answers to one call: text, tool calls, or both."""

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    # The prompt size the fake reports for this call; 100 tokens a call when not set.
    prompt_tokens: int | None = None
    cut_off: bool = False  # the reply stopped at the length limit


@dataclass(frozen=True)
class FakeCall:
    """What the loop sent in one call."""

    messages: list[ChatMessage]
    tool_names: list[str]


@dataclass
class FakeChatModel:
    replies: list[FakeReply]  # used in order, one per call
    name: str = "fake-chat"
    fail: ChatModelError | None = None  # raised by every call when set
    context_tokens: int = 12_288
    reply_tokens: int = 1_024
    calls: list[FakeCall] = field(default_factory=list)

    def stream_chat(
        self, messages: Sequence[ChatMessage], tools: Sequence[Mapping[str, Any]]
    ) -> Iterator[ModelChunk]:
        self.calls.append(FakeCall(list(messages), [tool["function"]["name"] for tool in tools]))
        if self.fail is not None:
            raise self.fail
        if not self.replies:
            raise AssertionError(f"FakeChatModel has no reply left for call {len(self.calls)}")
        reply = self.replies.pop(0)
        # Text comes in two pieces, as a real stream would split it.
        for piece in _halves(reply.text):
            yield ModelChunk(text=piece)
        yield ModelChunk(
            tool_calls=reply.tool_calls,
            prompt_tokens=(
                reply.prompt_tokens if reply.prompt_tokens is not None else 100 * len(self.calls)
            ),
            output_tokens=10,
            cut_off=reply.cut_off,
        )

    def close(self) -> None:
        pass


def call_tool(name: str, **arguments: Any) -> FakeReply:
    """A reply that calls one tool, for example `call_tool("get_title", title="X")`."""
    return FakeReply(tool_calls=(ToolCall(name, arguments),))


def _halves(text: str) -> list[str]:
    """`text` split at the space nearest its middle, or whole when it has no space."""
    spaces = [index for index, letter in enumerate(text) if letter == " "]
    if not spaces:
        return [text] if text else []
    middle = min(spaces, key=lambda index: abs(index - len(text) // 2))
    return [text[:middle], text[middle:]]
