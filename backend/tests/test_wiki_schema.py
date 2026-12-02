"""The Wikipedia tables: articles, chunks with pgvector embeddings, and title links."""

from datetime import UTC, datetime

from sqlalchemy import Engine, delete, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.models import Title, TitleKind, WikiArticle, WikiChunk, WikiMatch
from mcu_guide.importer.run import run_import
from tests.fakes.mcuapi import client_for, sample_dataset

FETCHED_AT = datetime(2026, 12, 1, tzinfo=UTC)


def noop(_: str) -> None:
    pass


def new_article(page_id: int = 101, title: str = "Copper Falcon (2008 film)") -> WikiArticle:
    return WikiArticle(
        page_id=page_id,
        title=title,
        url=f"https://wikipedia.test/wiki/{title.replace(' ', '_')}",
        revision_id=1001,
        fetched_at=FETCHED_AT,
    )


def new_chunk(position: int, text: str, embedding: list[float] | None = None) -> WikiChunk:
    return WikiChunk(
        position=position,
        section="Plot",
        text=text,
        content_hash=f"hash-{text}",
        embedding=embedding,
        embedding_model="fake-embed" if embedding is not None else None,
    )


def new_title(source_id: int = 1) -> Title:
    return Title(
        kind=TitleKind.MOVIE,
        source_id=source_id,
        title="Copper Falcon",
        continuity="MCU",
        is_mcu=True,
    )


def test_wiki_tables_and_title_columns_exist(engine: Engine) -> None:
    inspector = inspect(engine)
    assert {"wiki_articles", "wiki_chunks"} <= set(inspector.get_table_names())
    title_columns = {column["name"] for column in inspector.get_columns("titles")}
    assert {"wiki_article_id", "wiki_match"} <= title_columns


def test_embedding_round_trips_and_orders_by_cosine_distance(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory.begin() as s:
        article = new_article()
        s.add(article)
        s.flush()
        vectors = {
            "east": [1.0, 0.0, 0.0],
            "north": [0.0, 1.0, 0.0],
            "almost east": [0.9, 0.1, 0.0],
        }
        for position, (text, vector) in enumerate(vectors.items()):
            chunk = new_chunk(position, text, vector)
            chunk.article_id = article.id
            s.add(chunk)

    with session_factory() as s:
        ordered = s.scalars(
            select(WikiChunk.text).order_by(WikiChunk.embedding.cosine_distance([1.0, 0.0, 0.0]))
        ).all()
        assert ordered == ["east", "almost east", "north"]
        embedding = s.scalar(select(WikiChunk.embedding).where(WikiChunk.text == "north"))
        assert embedding == [0.0, 1.0, 0.0]


def test_deleting_article_deletes_chunks_and_unlinks_titles(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory.begin() as s:
        article = new_article()
        s.add(article)
        s.flush()
        for position in range(2):
            chunk = new_chunk(position, f"text {position}")
            chunk.article_id = article.id
            s.add(chunk)
        title = new_title()
        title.wiki_article_id = article.id
        title.wiki_match = WikiMatch.WIKIDATA
        s.add(title)

    with session_factory.begin() as s:
        s.execute(delete(WikiArticle))

    with session_factory() as s:
        assert s.scalars(select(WikiChunk)).all() == []
        assert s.scalar(select(Title.wiki_article_id)) is None
        assert s.scalar(select(Title.title)) == "Copper Falcon"


def test_deleting_title_keeps_its_article(session_factory: sessionmaker[Session]) -> None:
    with session_factory.begin() as s:
        article = new_article()
        s.add(article)
        s.flush()
        title = new_title()
        title.wiki_article_id = article.id
        s.add(title)

    with session_factory.begin() as s:
        s.execute(delete(Title))

    with session_factory() as s:
        assert s.scalar(select(WikiArticle.title)) == "Copper Falcon (2008 film)"


def test_mcuapi_reimport_keeps_wiki_link(
    session_factory: sessionmaker[Session],
) -> None:  # Review Focus 1
    run_import(session_factory, client_for(sample_dataset()), progress=noop)
    with session_factory.begin() as s:
        article = new_article()
        s.add(article)
        s.flush()
        chunk = new_chunk(0, "A plot.", [0.5, 0.5])
        chunk.article_id = article.id
        s.add(chunk)
        movie = s.scalars(
            select(Title).where(Title.kind == TitleKind.MOVIE, Title.source_id == 1)
        ).one()
        movie.wiki_article_id = article.id
        movie.wiki_match = WikiMatch.WIKIDATA
        article_id = article.id

    run_import(session_factory, client_for(sample_dataset()), progress=noop)

    with session_factory() as s:
        link = s.execute(
            select(Title.wiki_article_id, Title.wiki_match).where(
                Title.kind == TitleKind.MOVIE, Title.source_id == 1
            )
        ).one()
        assert tuple(link) == (article_id, WikiMatch.WIKIDATA)
        assert s.scalar(select(WikiChunk.embedding)) == [0.5, 0.5]
