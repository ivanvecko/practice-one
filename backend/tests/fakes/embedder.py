"""A fake embedder for tests: no Ollama, instant, and the same text always gets the same
vector."""

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from mcu_guide.embeddings import EmbeddingError


@dataclass
class FakeEmbedder:
    model: str = "fake-embed"
    dimensions: int = 8
    fail: bool = False  # raise like an unreachable Ollama would
    calls: list[list[str]] = field(default_factory=list)  # the texts of every call
    # A fixed vector for some questions, so a test can choose which chunk is closest.
    query_vectors: dict[str, list[float]] = field(default_factory=dict)
    queries: list[str] = field(default_factory=list)  # every question embedded

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if self.fail:
            raise EmbeddingError("Ollama is not reachable (fake)")
        self.calls.append(list(texts))
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        if self.fail:
            raise EmbeddingError("Ollama is not reachable (fake)")
        self.queries.append(text)
        return self.query_vectors.get(text) or self._vector(text)

    def close(self) -> None:
        pass

    def _vector(self, text: str) -> list[float]:
        """A unit-length vector made from the text's SHA-256 bytes."""
        digest = hashlib.sha256(f"{self.model}:{text}".encode()).digest()
        raw = [byte - 127.5 for byte in digest[: self.dimensions]]
        length = math.sqrt(sum(value * value for value in raw))
        return [value / length for value in raw]
