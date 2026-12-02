"""Cuts story sections into chunks: pieces small enough to embed and to show the agent.

Each chunk is a few whole paragraphs of one section. A chunk never mixes two sections, so
every chunk can say which section it came from.

These are pure functions: no network and no database.
"""

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass

from mcu_guide.wiki.sections import Section

# About 300 tokens: well inside the embedding model's context of 2,048 tokens, and small
# enough that several chunks fit an 8B chat model's context in stage 3.
MAX_CHUNK_CHARS = 1200

# The space after a sentence end (".", "!" or "?").
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class ChunkDraft:
    """A chunk as cut from the article, before it's stored."""

    position: int  # order within the article, from 0
    section: str
    text: str
    content_hash: str


def embedding_input(article_title: str, section: str, text: str) -> str:
    """The exact text that is embedded for a chunk.

    The article title and section go first so that the vector also "knows" which film
    and which part of the article the text is from.
    """
    return f"{article_title} — {section}\n\n{text}"


def content_hash(article_title: str, section: str, text: str) -> str:
    """SHA-256 of the embedding input. Same hash means same embedding input, so a chunk
    whose hash didn't change never needs embedding again (with the same model)."""
    return hashlib.sha256(embedding_input(article_title, section, text).encode()).hexdigest()


def chunk_article(
    article_title: str, sections: Sequence[Section], max_chars: int = MAX_CHUNK_CHARS
) -> list[ChunkDraft]:
    """Every chunk of the article, in order. Empty sections make no chunks, and a chunk
    that repeats an earlier one exactly is dropped."""
    drafts: list[ChunkDraft] = []
    seen_hashes: set[str] = set()
    for section in sections:
        for text in _section_chunks(section.text, max_chars):
            chunk_hash = content_hash(article_title, section.name, text)
            if chunk_hash in seen_hashes:
                continue
            seen_hashes.add(chunk_hash)
            drafts.append(ChunkDraft(len(drafts), section.name, text, chunk_hash))
    return drafts


def _section_chunks(text: str, max_chars: int) -> list[str]:
    """Packs whole paragraphs into chunks of at most `max_chars`, joined by newlines.
    A paragraph that is too long on its own is split by `_split_long_paragraph`."""
    paragraphs = [line.strip() for line in text.split("\n") if line.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks += _split_long_paragraph(paragraph, max_chars)
            continue
        candidate = f"{current}\n{paragraph}" if current else paragraph
        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current)
            current = paragraph
    if current:
        chunks.append(current)
    return chunks


def _split_long_paragraph(paragraph: str, max_chars: int) -> list[str]:
    """Packs a paragraph's sentences into pieces of at most `max_chars`, joined by spaces."""
    pieces: list[str] = []
    current = ""
    for sentence in SENTENCE_END.split(paragraph):
        for part in _split_at_spaces(sentence, max_chars):
            candidate = f"{current} {part}" if current else part
            if len(candidate) <= max_chars:
                current = candidate
            else:
                pieces.append(current)
                current = part
    if current:
        pieces.append(current)
    return pieces


def _split_at_spaces(text: str, max_chars: int) -> list[str]:
    """Splits a sentence that is too long at the last space before the limit."""
    parts: list[str] = []
    while len(text) > max_chars:
        cut = text.rfind(" ", 0, max_chars + 1)
        if cut <= 0:
            cut = max_chars  # a single "word" longer than the limit: cut it anywhere
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        parts.append(text)
    return parts
