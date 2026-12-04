"""Helpers for testing the HTTP API: read a server-sent event body, and fake Ollama's model
list for the health check."""

import json
from typing import Any

import httpx

from mcu_guide.config import Settings


def sse_events(body: str) -> list[dict[str, Any]]:
    """The JSON data of every event in a server-sent event body, in order."""
    return [
        json.loads(line.removeprefix("data:").strip())
        for line in body.splitlines()
        if line.startswith("data:")
    ]


def ollama_listing_every_model(settings: Settings) -> httpx.Client:
    """An HTTP client whose Ollama has the configured chat and embedding models."""
    names = [settings.chat_model, settings.embed_model]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": n, "model": n} for n in names]})

    return httpx.Client(transport=httpx.MockTransport(handler))
