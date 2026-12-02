"""Plot search: the Wikipedia chunks whose meaning is closest to a question (RAG).

The caller embeds the question with the same model as the stored chunks
(`Embedder.embed_query`). nomic-embed-text was trained with two prefixes: stored text gets
"search_document: " and questions get "search_query: ", so a question and the passage
that answers it end up close together even though they are worded differently.

Vectors from different models can't be compared (they may not even be the same length),
so every query here filters on `embedding_model`.
"""

from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mcu_guide.db.models import Title, WikiArticle, WikiChunk
from mcu_guide.services.refs import TitleRef

# How many passages one plot search returns. Each is up to 1,200 characters (about 300
# tokens), so 5 passages cost about 1,500 tokens of the chat model's context.
PLOT_RESULTS = 5


@dataclass(frozen=True)
class PlotPassage:
    chunk_id: int
    article_title: str  # for example "Iron Man (2008 film)"
    article_url: str
    section: str  # "Introduction", "Plot", "Premise", "Synopsis" or "Episodes"
    text: str
    similarity: float  # 1 = same direction as the question, 0 = unrelated
    titles: tuple[TitleRef, ...]  # every title linked to the article (seasons may share one)


def search_plots(
    session: Session,
    query_vector: Sequence[float],
    model: str,
    title_ids: Collection[int] | None = None,
    limit: int = PLOT_RESULTS,
) -> list[PlotPassage]:
    """The `limit` chunks closest to `query_vector`, closest first.

    Only chunks embedded with `model` count. With `title_ids`, only the articles those
    titles link to are searched.
    """
    # Cosine distance is 0 for vectors pointing the same way and 1 for unrelated ones.
    distance = WikiChunk.embedding.cosine_distance(query_vector)
    statement = (
        select(
            WikiChunk.id,
            WikiChunk.article_id,
            WikiChunk.section,
            WikiChunk.text,
            WikiArticle.title,
            WikiArticle.url,
            distance.label("distance"),
        )
        .join(WikiArticle, WikiArticle.id == WikiChunk.article_id)
        .where(WikiChunk.embedding_model == model, WikiChunk.embedding.is_not(None))
        .order_by(distance, WikiChunk.id)
        .limit(limit)
    )
    if title_ids is not None:
        linked_articles = select(Title.wiki_article_id).where(Title.id.in_(title_ids))
        statement = statement.where(WikiChunk.article_id.in_(linked_articles))
    rows = session.execute(statement).all()

    titles_by_article = _titles_by_article(session, {row.article_id for row in rows})
    return [
        PlotPassage(
            chunk_id=row.id,
            article_title=row.title,
            article_url=row.url,
            section=row.section,
            text=row.text,
            similarity=1.0 - row.distance,
            titles=titles_by_article[row.article_id],
        )
        for row in rows
    ]


def titles_without_article(session: Session, title_ids: Collection[int]) -> list[int]:
    """Which of `title_ids` have no Wikipedia article (so no plot text), in id order."""
    return list(
        session.scalars(
            select(Title.id)
            .where(Title.id.in_(title_ids), Title.wiki_article_id.is_(None))
            .order_by(Title.id)
        )
    )


def embedded_chunk_count(session: Session, model: str) -> int:
    """How many chunks have an embedding made by `model`."""
    count: int = (
        session.scalar(
            select(func.count())
            .select_from(WikiChunk)
            .where(WikiChunk.embedding_model == model, WikiChunk.embedding.is_not(None))
        )
        or 0
    )
    return count


def _titles_by_article(
    session: Session, article_ids: Collection[int]
) -> dict[int, tuple[TitleRef, ...]]:
    rows = session.execute(
        select(Title.wiki_article_id, Title.kind, Title.source_id)
        .where(Title.wiki_article_id.in_(article_ids))
        .order_by(Title.kind, Title.source_id)
    )
    found: dict[int, list[TitleRef]] = defaultdict(list)
    for row in rows:
        found[row.wiki_article_id].append(TitleRef(row.kind, row.source_id))
    return {article_id: tuple(found[article_id]) for article_id in article_ids}
