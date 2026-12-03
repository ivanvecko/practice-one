"""The Ollama chat model, against a fake HTTP server (httpx.MockTransport), so no Ollama."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import ollama
import pytest

from mcu_guide.agent.model import (
    MAX_ANSWER_TOKENS,
    MAX_THINKING_TOKENS,
    ChatMessage,
    ChatModelError,
    ModelChunk,
    OllamaChatModel,
    ToolCall,
    to_ollama_message,
)
from mcu_guide.agent.tools import TOOL_DEFINITIONS

Handler = Callable[[httpx.Request], httpx.Response]

HISTORY = [
    ChatMessage("system", "You are a guide."),
    ChatMessage("user", "Tell me about Copper Falcon"),
    ChatMessage("assistant", "", tool_calls=(ToolCall("get_title", {"title": "Copper Falcon"}),)),
    ChatMessage("tool", '{"ref":"title:movie:1"}', tool_name="get_title"),
]
TEXT = {"role": "assistant", "content": ""}
DONE = {"message": TEXT, "done": True, "prompt_eval_count": 812, "eval_count": 40}


def ndjson(*parts: dict[str, Any]) -> httpx.Response:
    """A streamed Ollama answer: one JSON object per line."""
    lines = "".join(json.dumps(part) + "\n" for part in parts)
    return httpx.Response(200, text=lines, headers={"content-type": "application/x-ndjson"})


def make_model(handler: Handler, think: bool = False) -> OllamaChatModel:
    client = ollama.Client(host="http://ollama.test", transport=httpx.MockTransport(handler))
    return OllamaChatModel(client, "qwen3:8b", num_ctx=12288, think=think)


def stream(handler: Handler, messages: list[ChatMessage] | None = None) -> list[ModelChunk]:
    model = make_model(handler)
    return list(model.stream_chat(messages or [ChatMessage("user", "Hi")], []))


def test_to_ollama_message_has_role_content_and_only_the_fields_in_use() -> None:
    assert to_ollama_message(HISTORY[1]) == {
        "role": "user",
        "content": "Tell me about Copper Falcon",
    }
    assert to_ollama_message(HISTORY[2]) == {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {"function": {"name": "get_title", "arguments": {"title": "Copper Falcon"}}}
        ],
    }
    assert to_ollama_message(HISTORY[3]) == {
        "role": "tool",
        "content": '{"ref":"title:movie:1"}',
        "tool_name": "get_title",
    }


def test_stream_chat_sends_model_messages_tools_think_and_options() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return ndjson(DONE)

    model = make_model(handler)
    list(model.stream_chat(HISTORY, TOOL_DEFINITIONS))
    [body] = bodies
    assert (body["model"], body["stream"], body["think"]) == ("qwen3:8b", True, False)
    # num_predict: a reply stops at MAX_ANSWER_TOKENS, so it can't write past the context.
    assert body["options"] == {"num_ctx": 12288, "num_predict": MAX_ANSWER_TOKENS}
    # The library leaves empty values out, so the tool-call turn goes without "content";
    # Ollama reads a missing content as "".
    assert body["messages"][2] == {
        "role": "assistant",
        "tool_calls": [
            {"function": {"name": "get_title", "arguments": {"title": "Copper Falcon"}}}
        ],
    }
    assert body["messages"][3] == {
        "role": "tool",
        "content": '{"ref":"title:movie:1"}',
        "tool_name": "get_title",
    }
    # The library re-parses tool definitions before sending; ours must arrive unchanged.
    assert body["tools"] == TOOL_DEFINITIONS
    assert model.name == "qwen3:8b"


def test_sampling_options_are_sent_only_when_set() -> None:
    # The eval pins sampling to make runs repeatable. Temperature 0.0 is a real setting,
    # so it must be sent, not dropped as "empty". The chat sets neither (test above).
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return ndjson(DONE)

    client = ollama.Client(host="http://ollama.test", transport=httpx.MockTransport(handler))
    model = OllamaChatModel(client, "qwen3:8b", num_ctx=12288, think=False, temperature=0.0, seed=7)
    list(model.stream_chat(HISTORY, []))
    [body] = bodies
    assert body["options"] == {
        "num_ctx": 12288,
        "num_predict": MAX_ANSWER_TOKENS,
        "temperature": 0.0,
        "seed": 7,
    }


def test_with_thinking_on_a_reply_may_also_hold_the_thinking() -> None:
    limits: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        limits.append(json.loads(request.content)["options"]["num_predict"])
        return ndjson(DONE)

    for think in (False, True):
        model = make_model(handler, think=think)
        list(model.stream_chat(HISTORY, []))
        assert model.reply_tokens == limits[-1]  # the loop keeps room for what is sent
    assert limits == [MAX_ANSWER_TOKENS, MAX_ANSWER_TOKENS + MAX_THINKING_TOKENS]


def test_stream_chat_yields_text_tool_calls_and_token_counts() -> None:
    search = {"function": {"name": "search", "arguments": {"query": "x"}}}

    def handler(request: httpx.Request) -> httpx.Response:
        return ndjson(
            {"message": {**TEXT, "content": "Copper "}, "done": False},
            {"message": {**TEXT, "content": "Falcon"}, "done": False},
            {"message": {**TEXT, "tool_calls": [search]}, "done": False},
            DONE,
        )

    chunks = stream(handler)
    assert "".join(chunk.text for chunk in chunks) == "Copper Falcon"
    assert [chunk.tool_calls for chunk in chunks if chunk.tool_calls] == [
        (ToolCall("search", {"query": "x"}),)
    ]
    assert (chunks[0].prompt_tokens, chunks[0].output_tokens) == (None, None)
    assert (chunks[-1].prompt_tokens, chunks[-1].output_tokens) == (812, 40)


def test_stream_chat_reports_a_reply_cut_off_at_the_length_limit() -> None:
    # Ollama ends a reply that reached num_predict with done_reason "length", and one the
    # model finished itself with "stop" (both seen from the real Ollama).
    def ended_by(reason: str) -> list[ModelChunk]:
        return stream(lambda request: ndjson({**DONE, "done_reason": reason}))

    assert [chunk.cut_off for chunk in ended_by("length")] == [True]
    assert [chunk.cut_off for chunk in ended_by("stop")] == [False]


# --- Failures (Review Focus 5) ---------------------------------------------------------


def test_unreachable_ollama_says_how_to_start_it() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    with pytest.raises(ChatModelError) as error:
        stream(handler)
    assert str(error.value) == (
        "Ollama is not reachable at http://ollama.test. Start it with `brew services start ollama`."
    )


def test_missing_model_says_how_to_pull_it() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model 'qwen3:8b' not found"})

    with pytest.raises(ChatModelError) as error:
        stream(handler)
    assert str(error.value) == (
        "Ollama says: model 'qwen3:8b' not found. Download the model with `ollama pull qwen3:8b`."
    )


def test_other_http_error_has_status_and_text() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "model requires more system memory"})

    with pytest.raises(ChatModelError, match="^Ollama answered with status 500: model requires"):
        stream(handler)


def test_error_line_in_the_stream_becomes_chat_model_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return ndjson(
            {"message": {**TEXT, "content": "Cop"}, "done": False},
            {"error": "model runner has unexpectedly stopped"},
        )

    model = make_model(handler)
    received = []
    with pytest.raises(
        ChatModelError, match="^Ollama failed while answering: model runner has unexpectedly"
    ):
        for chunk in model.stream_chat([ChatMessage("user", "Hi")], []):
            received.append(chunk.text)
    assert received == ["Cop"]


def test_lost_connection_is_a_chat_model_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with pytest.raises(ChatModelError, match="^The connection to Ollama failed"):
        stream(handler)
