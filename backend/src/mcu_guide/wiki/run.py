"""The wiki step, `mcu-guide wiki`, in three phases, then the embedding:

1. **Read** the titles from the database.
2. **Network, no database:** match every title to an article, fetch each article's text
   (and its episode table, for TV), and cut the story sections into chunks.
3. **Write:** one transaction that stores articles and chunks and links the titles.

If anything fails in phase 2 (Wikimedia down, too many errors), phase 3 never starts, so
the database stays exactly as it was, as in the stage 1 import.

**Embedding** comes after that commit, in small batches that each commit on their own. If
Ollama is down the text is already saved, and `mcu-guide embed` finishes the job later
without asking Wikipedia again.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.models import WikiMatch
from mcu_guide.embeddings import Embedder, EmbeddingError
from mcu_guide.importer.records import TitleKey
from mcu_guide.wiki.chunks import ChunkDraft, chunk_article, embedding_input
from mcu_guide.wiki.episodes import episodes_text, parse_episode_summaries
from mcu_guide.wiki.matching import Matched, MatchResult, SkippedByOverride, Unmatched, WikiMatcher
from mcu_guide.wiki.sections import split_sections, story_sections
from mcu_guide.wiki.store import (
    TitleLink,
    chunks_needing_embedding,
    delete_orphan_articles,
    link_titles,
    load_titles_for_matching,
    save_embeddings,
    stored_vector_size,
    sync_chunks,
    upsert_articles,
)
from mcu_guide.wiki.wikimedia_client import ArticleText, WikimediaClient

# Chunks per request to Ollama, and per database commit while embedding.
EMBED_BATCH_SIZE = 32

METHOD_LABELS = {
    WikiMatch.OVERRIDE: "override",
    WikiMatch.WIKIDATA: "Wikidata",
    WikiMatch.SEARCH: "search",
}


@dataclass
class WikiReport:
    titles: int = 0
    matched_by_override: int = 0
    matched_by_wikidata: int = 0
    matched_by_search: int = 0
    skipped_by_override: int = 0  # the override file says "no article yet"
    articles: int = 0
    articles_removed: int = 0  # articles no title points to any more
    chunks_kept: int = 0  # same text as last run, so the embedding is kept
    chunks_added: int = 0  # new or changed text, to be embedded
    chunks_removed: int = 0
    unmatched: list[str] = field(default_factory=list)  # "<title>: <reason>"
    warnings: list[str] = field(default_factory=list)
    duration_s: float = 0.0

    def summary(self) -> str:
        matched = self.matched_by_override + self.matched_by_wikidata + self.matched_by_search
        chunks = self.chunks_kept + self.chunks_added
        lines = [
            f"Titles: {self.titles}",
            f"Matched: {matched} (override {self.matched_by_override}, "
            f"Wikidata {self.matched_by_wikidata}, search {self.matched_by_search})",
            f"No article (override): {self.skipped_by_override}",
            f"Articles: {self.articles} (removed {self.articles_removed})",
            f"Chunks: {chunks} (unchanged {self.chunks_kept}, new {self.chunks_added}, "
            f"removed {self.chunks_removed})",
            f"Duration: {self.duration_s:.1f}s",
            f"Unmatched titles ({len(self.unmatched)}), "
            "add them to backend/data/wikipedia_overrides.yaml:",
        ]
        lines += [f"  - {line}" for line in self.unmatched]
        lines.append(f"Warnings ({len(self.warnings)}):")
        lines += [f"  - {warning}" for warning in self.warnings]
        return "\n".join(lines)


def run_wiki(
    session_factory: sessionmaker[Session],
    client: WikimediaClient,
    overrides: Mapping[TitleKey, str | None],
    progress: Callable[[str], None] = print,
) -> WikiReport:
    """Phases 1-3 (not the embedding). Raises WikimediaError if Wikimedia keeps failing;
    the database is then unchanged. With no titles in the database, does nothing and
    returns a report with `titles == 0`."""
    started_at = time.monotonic()
    report = WikiReport()

    # Phase 1: read
    with session_factory() as session:
        titles = load_titles_for_matching(session)
    report.titles = len(titles)
    if not titles:
        return report

    # Phase 2: network
    progress(f"Matching {len(titles)} titles to Wikipedia articles...")
    matcher = WikiMatcher(client, overrides)
    results: dict[int, MatchResult] = {}
    for number, title in enumerate(titles, start=1):
        result = matcher.match(title)
        results[title.id] = result
        # `match` works like a Swift `switch` over an enum with associated values.
        match result:
            case Matched(method=WikiMatch.OVERRIDE):
                report.matched_by_override += 1
            case Matched(method=WikiMatch.WIKIDATA):
                report.matched_by_wikidata += 1
            case Matched(method=WikiMatch.SEARCH):
                report.matched_by_search += 1
            case Unmatched(reason=reason):
                report.unmatched.append(f"{title.describe()}: {reason}")
            case SkippedByOverride():
                report.skipped_by_override += 1
        # One line per title: at Wikimedia's pace a run is long, so show it's alive.
        progress(f"  {number}/{len(titles)} {title.describe()}: {_outcome(result)}")

    # Seasons may share an article: keep each Wikipedia page once.
    articles = {
        result.article.page_id: result.article
        for result in results.values()
        if isinstance(result, Matched)
    }
    progress(f"Reading the story text of {len(articles)} articles...")
    chunks_by_page_id: dict[int, list[ChunkDraft]] = {}
    for number, (page_id, article) in enumerate(articles.items(), start=1):
        progress(f"  {number}/{len(articles)} {article.title}")
        chunks_by_page_id[page_id] = _story_chunks(client, article, report.warnings)

    # Phase 3: write
    progress("Writing to the database (one transaction)...")
    # `begin()` commits when the block ends normally and rolls back if it raises.
    with session_factory.begin() as session:
        article_ids = upsert_articles(session, list(articles.values()), datetime.now(UTC))
        for page_id, chunks in chunks_by_page_id.items():
            sync = sync_chunks(session, article_ids[page_id], chunks)
            report.chunks_kept += sync.kept
            report.chunks_added += sync.added
            report.chunks_removed += sync.removed
        removed_title_ids = link_titles(
            session,
            {
                title_id: (
                    TitleLink(article_ids[result.article.page_id], result.method)
                    if isinstance(result, Matched)
                    else None
                )
                for title_id, result in results.items()
            },
        )
        for title in titles:
            if title.id in removed_title_ids:
                report.warnings.append(
                    f"{title.describe()} was removed from the database during the run, "
                    "so it was not linked"
                )
        report.articles_removed = delete_orphan_articles(session)

    report.articles = len(articles)
    report.duration_s = time.monotonic() - started_at
    return report


def _outcome(result: MatchResult) -> str:
    """For the progress line, for example "Wikidata -> Iron Man (2008 film)"."""
    match result:
        case Matched(method=method, article=article):
            return f"{METHOD_LABELS[method]} -> {article.title}"
        case Unmatched():
            return "unmatched"
        case SkippedByOverride():
            return "no article (override)"


def _story_chunks(
    client: WikimediaClient, article: ArticleText, warnings: list[str]
) -> list[ChunkDraft]:
    """The chunks of an article's lead and story sections.

    The plain text leaves a TV article's "Episodes" section empty (it's a table), so for
    that section the episode summaries are read from the HTML and added to it.
    """
    sections = story_sections(split_sections(article.extract))
    if any(section.name.casefold() == "episodes" for section in sections):
        html = client.episodes_html(article.revision_id)
        summaries = episodes_text(parse_episode_summaries(html)) if html is not None else ""
        sections = [
            replace(section, text="\n".join(part for part in (section.text, summaries) if part))
            if section.name.casefold() == "episodes"
            else section
            for section in sections
        ]
    chunks = chunk_article(article.title, sections)
    if not chunks:
        warnings.append(f"Article '{article.title}' has no lead or story text")
    return chunks


def embed_pending_chunks(
    session_factory: sessionmaker[Session],
    embedder: Embedder,
    progress: Callable[[str], None] = print,
    batch_size: int = EMBED_BATCH_SIZE,
) -> int:
    """Embeds every chunk that has no embedding from `embedder.model` yet, a batch at a
    time, each batch committed on its own. Returns how many chunks were embedded.

    Raises EmbeddingError if Ollama fails, or returns vectors of the wrong size; batches
    embedded before that stay saved, and calling this again continues where it stopped.
    """
    progress(f"Embedding chunks with {embedder.model}...")
    embedded = 0
    with session_factory() as session:
        size = stored_vector_size(session, embedder.model)
    while True:
        with session_factory() as session:
            pending = chunks_needing_embedding(session, embedder.model, batch_size)
        if not pending:
            return embedded
        vectors = embedder.embed_documents(
            [embedding_input(chunk.article_title, chunk.section, chunk.text) for chunk in pending]
        )
        vectors_by_id = {chunk.id: vector for chunk, vector in zip(pending, vectors, strict=True)}
        size = _checked_vector_size(embedder.model, list(vectors_by_id.values()), size)
        with session_factory.begin() as session:
            embedded += save_embeddings(session, embedder.model, vectors_by_id)
        progress(f"  {embedded} chunks embedded")


def _checked_vector_size(model: str, vectors: Sequence[list[float]], expected: int | None) -> int:
    """The size (how many numbers) all `vectors` have. Raises EmbeddingError unless they
    all have the same size, and the same as the vectors already stored for `model`
    (`expected`; None when none are stored yet).

    Why: pgvector can't compare vectors of different sizes, so one vector of another size
    would make every similarity search over these chunks fail.
    """
    sizes = sorted({len(vector) for vector in vectors})
    if 0 in sizes:
        raise EmbeddingError(f"{model} returned an empty vector")
    if len(sizes) > 1:
        numbers = " and ".join(str(size) for size in sizes)
        raise EmbeddingError(f"{model} returned vectors of different sizes ({numbers} numbers)")
    if expected is not None and sizes[0] != expected:
        raise EmbeddingError(
            f"{model} returned vectors of {sizes[0]} numbers, but the stored ones have "
            f"{expected}. If the model really changed, give it a new EMBED_MODEL name, so "
            "every chunk is embedded again"
        )
    return sizes[0]
