"""The chat model: the small interface the agent loop uses, and its Ollama implementation.

The loop only knows the `ChatModel` protocol (the same idea as a Swift protocol), so
tests drive it with a fake that returns scripted replies, and the eval can compare
models later without touching the loop.
"""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx
import ollama

Role = Literal["system", "user", "assistant", "tool"]

# The longest reply the model may write, in tokens: about 750 words. The loop keeps this
# much of the context free for it. Without a limit, a model that starts repeating itself
# writes past the context, and Ollama then drops the start of the prompt to make room.
MAX_ANSWER_TOKENS = 1_024
# With thinking on, the thinking counts toward the same limit, so it gets room of its own.
# qwen3:8b thought for 191 to 1,352 tokens before its first tool call (measured).
MAX_THINKING_TOKENS = 2_048


@dataclass(frozen=True)
class ToolCall:
    """The model asking to run one tool."""

    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str
    tool_calls: tuple[ToolCall, ...] = ()  # an assistant message that calls tools
    tool_name: str | None = None  # a tool message: which tool's result this is


@dataclass(frozen=True)
class ModelChunk:
    """One piece of a streamed reply. The token counts and `cut_off` are set on the last
    piece only."""

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    prompt_tokens: int | None = None  # how many tokens the model read
    output_tokens: int | None = None  # how many tokens it wrote
    cut_off: bool = False  # the reply stopped at its length limit, not where the model ended it


class ChatModelError(Exception):
    """The chat model failed. The message says what to do about it."""


class ChatModel(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def context_tokens(self) -> int:
        """How many tokens the model reads at once: the prompt and its answer together."""
        ...

    @property
    def reply_tokens(self) -> int:
        """The most tokens one reply may take, thinking included."""
        ...

    def stream_chat(
        self, messages: Sequence[ChatMessage], tools: Sequence[Mapping[str, Any]]
    ) -> Iterator[ModelChunk]: ...

    def close(self) -> None: ...


def to_ollama_message(message: ChatMessage) -> dict[str, Any]:
    """The message as Ollama's chat API expects it, with only the fields in use."""
    result: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        result["tool_calls"] = [
            {"function": {"name": call.name, "arguments": call.arguments}}
            for call in message.tool_calls
        ]
    if message.tool_name is not None:
        result["tool_name"] = message.tool_name
    return result


class OllamaChatModel:
    """A model served by the local Ollama, streamed through the `ollama` library."""

    def __init__(
        self,
        client: ollama.Client,
        model: str,
        num_ctx: int,
        think: bool,
        temperature: float | None = None,
        seed: int | None = None,
    ) -> None:
        self._client = client
        self._model = model
        self._num_ctx = num_ctx  # the context window, in tokens (Ollama's default is smaller)
        self._think = think  # qwen3's "thinking" mode: slower, and not needed for lookups
        # For the eval, which pins them to make runs repeatable. The chat leaves both to
        # the model (None), so its requests don't carry them at all.
        self._temperature = temperature
        self._seed = seed

    @property
    def name(self) -> str:
        return self._model

    @property
    def context_tokens(self) -> int:
        return self._num_ctx

    @property
    def reply_tokens(self) -> int:
        return MAX_ANSWER_TOKENS + (MAX_THINKING_TOKENS if self._think else 0)

    def stream_chat(
        self, messages: Sequence[ChatMessage], tools: Sequence[Mapping[str, Any]]
    ) -> Iterator[ModelChunk]:
        try:
            parts = self._client.chat(
                model=self._model,
                messages=[to_ollama_message(message) for message in messages],
                tools=list(tools),
                stream=True,
                think=self._think,
                options=self._options(),
            )
            for part in parts:
                yield _chunk(part)
        # Both are caught because the library turns httpx's ConnectError into the built-in
        # ConnectionError only on its non-streaming path; a stream lets httpx's through.
        except (httpx.ConnectError, ConnectionError) as error:
            raise ChatModelError(
                f"Ollama is not reachable{_where(error)}. "
                "Start it with `brew services start ollama`."
            ) from error
        except ollama.ResponseError as error:
            if error.status_code == 404:
                raise ChatModelError(
                    f"Ollama says: {error.error}. "
                    f"Download the model with `ollama pull {self._model}`."
                ) from error
            if error.status_code == -1:  # an error line in the middle of the stream
                raise ChatModelError(f"Ollama failed while answering: {error.error}") from error
            raise ChatModelError(
                f"Ollama answered with status {error.status_code}: {error.error}"
            ) from error
        except httpx.TransportError as error:  # for example a read timeout
            raise ChatModelError(f"The connection to Ollama failed: {error!r}") from error

    def _options(self) -> dict[str, Any]:
        options: dict[str, Any] = {"num_ctx": self._num_ctx, "num_predict": self.reply_tokens}
        # `is not None`, not truthiness: temperature 0.0 is a setting, not "unset".
        if self._temperature is not None:
            options["temperature"] = self._temperature
        if self._seed is not None:
            options["seed"] = self._seed
        return options

    def close(self) -> None:
        # The library leaves close() without type hints, which strict mypy flags.
        self._client.close()  # type: ignore[no-untyped-call]


def _chunk(part: ollama.ChatResponse) -> ModelChunk:
    calls = tuple(
        ToolCall(call.function.name, dict(call.function.arguments))
        for call in part.message.tool_calls or ()
    )
    return ModelChunk(
        text=part.message.content or "",
        tool_calls=calls,
        prompt_tokens=part.prompt_eval_count if part.done else None,
        output_tokens=part.eval_count if part.done else None,
        cut_off=part.done is True and part.done_reason == "length",
    )


def _where(error: Exception) -> str:
    """ " at http://localhost:11434", from the request that failed, when there is one."""
    if isinstance(error, httpx.ConnectError):
        url = error.request.url
        return f" at {url.scheme}://{url.netloc.decode()}"
    return ""
