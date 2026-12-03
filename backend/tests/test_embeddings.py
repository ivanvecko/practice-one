"""The Ollama embedder, against handlers that stand in for Ollama (no real Ollama)."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from mcu_guide.embeddings import EmbeddingError, OllamaEmbedder, document_prefix, query_prefix

Handler = Callable[[httpx.Request], httpx.Response]


def embedder_with(handler: Handler, model: str = "nomic-embed-text:v1.5") -> OllamaEmbedder:
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return OllamaEmbedder(http, base_url="http://ollama.test", model=model)


def test_document_prefix_for_nomic_any_tag_and_unknown_model() -> None:
    assert document_prefix("nomic-embed-text:v1.5") == "search_document: "
    assert document_prefix("nomic-embed-text") == "search_document: "
    assert document_prefix("other-embed:latest") == ""


def test_embed_documents_sends_model_prefixed_inputs_and_no_truncation() -> None:
    received: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"model": "x", "embeddings": [[0.1, 0.2], [0.3, 0.4]]})

    embedder = embedder_with(handler)
    vectors = embedder.embed_documents(["A.", "B."])

    assert received == [
        (
            "http://ollama.test/api/embed",
            {
                "model": "nomic-embed-text:v1.5",
                "input": ["search_document: A.", "search_document: B."],
                "truncate": False,
            },
        )
    ]
    assert vectors == [[0.1, 0.2], [0.3, 0.4]]
    assert embedder.model == "nomic-embed-text:v1.5"


def test_unreachable_ollama_says_how_to_start_it() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    with pytest.raises(EmbeddingError, match="brew services start ollama"):
        embedder_with(handler).embed_documents(["A."])


def test_missing_model_says_how_to_pull_it() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": 'model "nomic-embed-text:v1.5" not found'})

    with pytest.raises(EmbeddingError, match="ollama pull nomic-embed-text:v1.5"):
        embedder_with(handler).embed_documents(["A."])


def test_other_http_error_raises_with_status_and_message() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "input length exceeds the context length"})

    with pytest.raises(EmbeddingError, match="400.*context length"):
        embedder_with(handler).embed_documents(["A."])


def test_wrong_number_of_vectors_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"embeddings": [[0.1, 0.2]]})

    with pytest.raises(EmbeddingError, match="1 vectors for 2 texts"):
        embedder_with(handler).embed_documents(["A.", "B."])


def test_query_prefix_for_nomic_and_unknown_model() -> None:
    assert query_prefix("nomic-embed-text:v1.5") == "search_query: "
    assert query_prefix("other-embed:latest") == ""


def test_embed_query_sends_one_prefixed_input() -> None:
    received: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(json.loads(request.content))
        return httpx.Response(200, json={"embeddings": [[0.5, 0.6]]})

    assert embedder_with(handler).embed_query("Who?") == [0.5, 0.6]
    assert received == [
        {"model": "nomic-embed-text:v1.5", "input": ["search_query: Who?"], "truncate": False}
    ]


def test_embed_query_reports_an_unreachable_ollama_too() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    with pytest.raises(EmbeddingError, match="brew services start ollama"):
        embedder_with(handler).embed_query("Who?")
