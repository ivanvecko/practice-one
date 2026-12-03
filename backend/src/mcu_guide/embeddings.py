"""Turns text into embedding vectors with a local Ollama model.

An embedding is a list of numbers (768 for nomic-embed-text) that places a text in a
"meaning space": texts about similar things get vectors that point in similar
directions. The agent's plot search embeds the question with `embed_query` and looks for
the stored chunks whose vectors are closest.

This module sits outside `wiki/` because stage 3 embeds questions with the same model.
"""

from collections.abc import Sequence
from typing import Protocol

import httpx

# Some embedding models are trained with a short task prefix in front of the text, and
# work noticeably worse without it. nomic-embed-text's model card asks for
# "search_document: " on stored text and "search_query: " on questions. Keyed by the
# model's name without its tag, so any tag of the model gets the same prefix.
DOCUMENT_PREFIXES: dict[str, str] = {"nomic-embed-text": "search_document: "}
QUERY_PREFIXES: dict[str, str] = {"nomic-embed-text": "search_query: "}


class EmbeddingError(Exception):
    """Ollama couldn't embed the texts. The message says what to do about it."""


class Embedder(Protocol):
    """Anything that can embed documents. Like a Swift protocol: a class fits it by
    having these members, without inheriting from it. Tests use a fake that fits."""

    @property
    def model(self) -> str: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...

    def close(self) -> None: ...


def document_prefix(model: str) -> str:
    """The prefix to put in front of stored text for `model` ("" if none is needed)."""
    return DOCUMENT_PREFIXES.get(model.split(":")[0], "")


def query_prefix(model: str) -> str:
    """The prefix to put in front of a question for `model` ("" if none is needed)."""
    return QUERY_PREFIXES.get(model.split(":")[0], "")


class OllamaEmbedder:
    def __init__(self, http: httpx.Client, base_url: str, model: str) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._model = model

    @property
    def model(self) -> str:
        return self._model

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in the same order. One request for all of them."""
        prefix = document_prefix(self._model)
        return self._embed([prefix + text for text in texts])

    def embed_query(self, text: str) -> list[float]:
        """The vector of a question, to compare with the stored documents' vectors."""
        [vector] = self._embed([query_prefix(self._model) + text])
        return vector

    def _embed(self, inputs: list[str]) -> list[list[float]]:
        payload = {
            "model": self._model,
            "input": inputs,
            # By default Ollama silently cuts text that is longer than the model's context.
            # Our chunks are far shorter, so if one ever isn't, fail loudly instead.
            "truncate": False,
        }
        url = f"{self._base_url}/api/embed"
        try:
            response = self._http.post(url, json=payload)
        except httpx.ConnectError as error:
            raise EmbeddingError(
                f"Ollama is not reachable at {self._base_url} ({error}). "
                "Start it with `brew services start ollama`"
            ) from error
        except httpx.TransportError as error:
            raise EmbeddingError(f"Request to Ollama failed: {error}") from error

        if response.status_code == 404:
            raise EmbeddingError(
                f"Ollama says: {_error_text(response)}. "
                f"Download the model with `ollama pull {self._model}`"
            )
        if not response.is_success:
            raise EmbeddingError(
                f"Ollama answered HTTP {response.status_code}: {_error_text(response)}"
            )

        vectors: list[list[float]] = response.json()["embeddings"]
        if len(vectors) != len(inputs):
            raise EmbeddingError(f"Ollama returned {len(vectors)} vectors for {len(inputs)} texts")
        return vectors

    def close(self) -> None:
        """Closes the underlying HTTP connections."""
        self._http.close()


def _error_text(response: httpx.Response) -> str:
    """Ollama explains errors in a JSON `error` field; fall back to the raw text."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict) and "error" in body:
        return str(body["error"])
    return response.text[:200]
