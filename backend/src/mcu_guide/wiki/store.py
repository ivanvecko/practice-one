"""The database side of the wiki run: explicit SQL for articles, chunks, links and
embeddings.

Like the stage 1 loader, every function works inside a Session the caller owns and never
commits. `run_wiki` calls them all in one transaction, so a failure leaves the database as
it was.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from sqlalchemy import delete, exists, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import InstrumentedAttribute, Session

from mcu_guide.db.models import Title, WikiArticle, WikiChunk, WikiMatch
from mcu_guide.importer.records import TitleKey
from mcu_guide.wiki.chunks import ChunkDraft
from mcu_guide.wiki.matching import TitleInfo
from mcu_guide.wiki.wikimedia_client import ArticleText


@dataclass(frozen=True)
class ChunkSync:
    """What `sync_chunks` did to one article's chunks."""

    kept: int  # same text as before: same row, same id, embedding kept
    added: int  # new or changed text: a new row that still needs an embedding
    removed: int  # text that is no longer in the article


class TitleLink(NamedTuple):
    article_id: int
    method: WikiMatch


@dataclass(frozen=True)
class PendingChunk:
    """A chunk that needs an embedding, with what goes into it."""

    id: int
    article_title: str
    section: str
    text: str


def load_titles_for_matching(session: Session) -> list[TitleInfo]:
    """Every title, movies first, each kind by MCUAPI id."""
    rows = session.execute(
        select(
            Title.id,
            Title.kind,
            Title.source_id,
            Title.title,
            Title.season,
            Title.release_date,
            Title.imdb_id,
        ).order_by(Title.kind, Title.source_id)
    )
    return [
        TitleInfo(
            id=row.id,
            key=TitleKey(row.kind, row.source_id),
            name=row.title,
            season=row.season,
            year=row.release_date.year if row.release_date is not None else None,
            imdb_id=row.imdb_id or None,  # treat "" like a missing id
        )
        for row in rows
    ]


def upsert_articles(
    session: Session, articles: Sequence[ArticleText], fetched_at: datetime
) -> dict[int, int]:
    """Inserts or updates articles by Wikipedia page id. Returns page id -> database id."""
    # One row per page: Postgres refuses to update the same row twice in one statement.
    unique = {article.page_id: article for article in articles}
    if not unique:
        return {}
    rows = [
        {
            "page_id": article.page_id,
            "title": article.title,
            "url": article.url,
            "revision_id": article.revision_id,
            "fetched_at": fetched_at,
            "lead_image_url": article.lead_image_url,
        }
        for article in unique.values()
    ]
    statement = pg_insert(WikiArticle).values(rows)
    # INSERT ... ON CONFLICT (page_id) DO UPDATE: a renamed article keeps its row.
    statement = statement.on_conflict_do_update(
        index_elements=[WikiArticle.page_id],
        set_={
            name: statement.excluded[name]
            for name in ("title", "url", "revision_id", "fetched_at", "lead_image_url")
        },
    )
    session.execute(statement)
    ids = session.execute(
        select(WikiArticle.page_id, WikiArticle.id).where(WikiArticle.page_id.in_(unique))
    )
    return {row.page_id: row.id for row in ids}


def sync_chunks(session: Session, article_id: int, drafts: Sequence[ChunkDraft]) -> ChunkSync:
    """Makes the article's stored chunks match `drafts`, matching them by content hash.

    A chunk whose text didn't change keeps its row (and so its id and embedding) and only
    gets its new position. That is what makes a re-run cheap: only new or changed text
    needs embedding again.
    """
    existing: dict[str, int] = {
        row.content_hash: row.id
        for row in session.execute(
            select(WikiChunk.content_hash, WikiChunk.id).where(WikiChunk.article_id == article_id)
        )
    }
    wanted = {chunk.content_hash for chunk in drafts}

    removed_ids = [
        chunk_id for chunk_hash, chunk_id in existing.items() if chunk_hash not in wanted
    ]
    new_positions = [
        {"id": existing[chunk.content_hash], "position": chunk.position}
        for chunk in drafts
        if chunk.content_hash in existing
    ]
    new_rows = [
        {
            "article_id": article_id,
            "position": chunk.position,
            "section": chunk.section,
            "text": chunk.text,
            "content_hash": chunk.content_hash,
        }
        for chunk in drafts
        if chunk.content_hash not in existing
    ]

    if removed_ids:
        session.execute(delete(WikiChunk).where(WikiChunk.id.in_(removed_ids)))
    if new_positions:
        # A list of dicts that each include the primary key runs one UPDATE per row.
        session.execute(update(WikiChunk), new_positions)
    if new_rows:
        session.execute(insert(WikiChunk), new_rows)
    return ChunkSync(kept=len(new_positions), added=len(new_rows), removed=len(removed_ids))


def link_titles(session: Session, links: Mapping[int, TitleLink | None]) -> list[int]:
    """Sets each title's article and match method; None clears both.

    Returns the ids of titles that no longer exist, which are skipped. A title can
    disappear while `mcu-guide wiki` is fetching, if `make import` runs at the same time.
    Updating it anyway would fail the whole transaction.
    """
    existing = _existing_ids(session, Title.id, list(links))
    rows = [
        {
            "id": title_id,
            "wiki_article_id": link.article_id if link is not None else None,
            "wiki_match": link.method if link is not None else None,
        }
        for title_id, link in links.items()
        if title_id in existing
    ]
    if rows:
        session.execute(update(Title), rows)
    return sorted(set(links) - existing)


def delete_orphan_articles(session: Session) -> int:
    """Deletes articles that no title points to (their chunks go too, by cascade).

    Happens when a title was matched differently this run, or was removed by the MCUAPI
    import. Returns how many articles were deleted.
    """
    is_linked = exists().where(Title.wiki_article_id == WikiArticle.id)
    orphan_ids = list(session.scalars(select(WikiArticle.id).where(~is_linked)))
    if orphan_ids:
        session.execute(delete(WikiArticle).where(WikiArticle.id.in_(orphan_ids)))
    return len(orphan_ids)


def chunks_needing_embedding(session: Session, model: str, limit: int) -> list[PendingChunk]:
    """Up to `limit` chunks that have no embedding yet, or one made by another model."""
    rows = session.execute(
        select(WikiChunk.id, WikiArticle.title, WikiChunk.section, WikiChunk.text)
        .join(WikiArticle, WikiArticle.id == WikiChunk.article_id)
        .where(
            or_(
                WikiChunk.embedding.is_(None),
                # IS DISTINCT FROM is "!=" that also treats NULL as a different value.
                WikiChunk.embedding_model.is_distinct_from(model),
            )
        )
        .order_by(WikiChunk.id)
        .limit(limit)
    )
    return [PendingChunk(row.id, row.title, row.section, row.text) for row in rows]


def stored_vector_size(session: Session, model: str) -> int | None:
    """How many numbers the vectors already stored for `model` have, or None if there are
    none yet. (`vector_dims` is a pgvector SQL function.)"""
    size: int | None = session.scalar(
        select(func.vector_dims(WikiChunk.embedding))
        .where(WikiChunk.embedding_model == model)
        .limit(1)
    )
    return size


def save_embeddings(session: Session, model: str, vectors: Mapping[int, list[float]]) -> int:
    """Stores each chunk's vector (by chunk id) together with the model that made it.

    Returns how many were stored. A chunk that a `wiki` run deleted in the meantime (its
    text changed) is skipped, instead of failing the whole batch.
    """
    existing = _existing_ids(session, WikiChunk.id, list(vectors))
    rows = [
        {"id": chunk_id, "embedding": vector, "embedding_model": model}
        for chunk_id, vector in vectors.items()
        if chunk_id in existing
    ]
    if rows:
        session.execute(update(WikiChunk), rows)
    return len(rows)


def _existing_ids(
    session: Session, id_column: InstrumentedAttribute[int], ids: Sequence[int]
) -> set[int]:
    """Which of `ids` still exist.

    `FOR UPDATE` locks those rows until the transaction ends, so no other run can delete
    one of them between this check and our UPDATE.
    """
    return set(session.scalars(select(id_column).where(id_column.in_(ids)).with_for_update()))
