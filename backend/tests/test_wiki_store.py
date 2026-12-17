"""The SQL behind the wiki run: articles, chunks, title links and embeddings."""

from datetime import UTC, date, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.models import Title, TitleKind, WikiArticle, WikiChunk, WikiMatch
from mcu_guide.importer.records import TitleKey
from mcu_guide.wiki.chunks import ChunkDraft, content_hash
from mcu_guide.wiki.matching import TitleInfo
from mcu_guide.wiki.store import (
    ChunkSync,
    PendingChunk,
    TitleLink,
    chunks_needing_embedding,
    delete_orphan_articles,
    link_titles,
    load_titles_for_matching,
    save_embeddings,
    sync_chunks,
    upsert_articles,
)
from mcu_guide.wiki.wikimedia_client import ArticleText

FIRST_FETCH = datetime(2026, 12, 1, tzinfo=UTC)
SECOND_FETCH = datetime(2026, 12, 8, tzinfo=UTC)
ARTICLE_TITLE = "Copper Falcon (2008 film)"


def article(
    page_id: int = 101,
    title: str = ARTICLE_TITLE,
    revision_id: int = 1001,
    lead_image_url: str | None = None,
) -> ArticleText:
    url = f"https://wikipedia.test/wiki/{title.replace(' ', '_')}"
    return ArticleText(
        page_id,
        title,
        url,
        revision_id,
        extract="",
        is_disambiguation=False,
        lead_image_url=lead_image_url,
    )


def draft(position: int, text: str, section: str = "Plot") -> ChunkDraft:
    return ChunkDraft(position, section, text, content_hash(ARTICLE_TITLE, section, text))


def add_title(
    session: Session,
    kind: TitleKind,
    source_id: int,
    name: str,
    season: int | None = None,
    release_date: date | None = None,
    imdb_id: str | None = None,
) -> int:
    title = Title(
        kind=kind,
        source_id=source_id,
        title=name,
        season=season,
        release_date=release_date,
        imdb_id=imdb_id,
        continuity="MCU",
        is_mcu=True,
    )
    session.add(title)
    session.flush()
    return title.id


def stored_chunks(session: Session) -> dict[str, tuple[int, int, list[float] | None]]:
    """text -> (id, position, embedding)"""
    rows = session.execute(
        select(WikiChunk.text, WikiChunk.id, WikiChunk.position, WikiChunk.embedding)
    )
    return {row.text: (row.id, row.position, row.embedding) for row in rows}


def test_load_titles_for_matching_reads_year_season_and_imdb_id(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory.begin() as s:
        show_id = add_title(s, TitleKind.SHOW, 1, "Quiet Town", season=2)
        movie_id = add_title(
            s, TitleKind.MOVIE, 1, "Copper Falcon", release_date=date(2008, 5, 2), imdb_id="tt1"
        )
    with session_factory() as s:
        assert load_titles_for_matching(s) == [
            TitleInfo(movie_id, TitleKey(TitleKind.MOVIE, 1), "Copper Falcon", None, 2008, "tt1"),
            TitleInfo(show_id, TitleKey(TitleKind.SHOW, 1), "Quiet Town", 2, None, None),
        ]


def test_upsert_articles_twice_updates_title_and_revision_by_page_id(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory.begin() as s:
        first_ids = upsert_articles(s, [article(title="Old Name")], FIRST_FETCH)
    with session_factory.begin() as s:
        second_ids = upsert_articles(s, [article(revision_id=1002)], SECOND_FETCH)
    assert first_ids == second_ids and list(second_ids) == [101]
    with session_factory() as s:
        row = s.execute(
            select(WikiArticle.title, WikiArticle.revision_id, WikiArticle.fetched_at)
        ).one()
        assert tuple(row) == (ARTICLE_TITLE, 1002, SECOND_FETCH)


def test_upsert_articles_stores_the_lead_image_and_clears_it_when_it_is_gone(
    session_factory: sessionmaker[Session],
) -> None:
    poster = "https://upload.wikimedia.test/thumb/Poster.jpg/200px-Poster.jpg"
    with session_factory.begin() as s:
        upsert_articles(s, [article(lead_image_url=poster)], FIRST_FETCH)
    with session_factory() as s:
        assert s.scalar(select(WikiArticle.lead_image_url)) == poster
    with session_factory.begin() as s:
        upsert_articles(s, [article()], SECOND_FETCH)
    with session_factory() as s:
        assert s.scalar(select(WikiArticle.lead_image_url)) is None


def test_sync_chunks_keeps_unchanged_rows_with_their_id_and_embedding(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory.begin() as s:
        article_id = upsert_articles(s, [article()], FIRST_FETCH)[101]
        first = sync_chunks(s, article_id, [draft(0, "A."), draft(1, "B."), draft(2, "C.")])
    assert first == ChunkSync(kept=0, added=3, removed=0)
    with session_factory.begin() as s:
        before = stored_chunks(s)
        save_embeddings(
            s, "fake-embed", {chunk_id: [1.0, 0.0] for chunk_id, _, _ in before.values()}
        )

    # A new first paragraph, and "B." rewritten.
    new_drafts = [draft(0, "Intro."), draft(1, "A."), draft(2, "B, rewritten."), draft(3, "C.")]
    with session_factory.begin() as s:
        second = sync_chunks(s, article_id, new_drafts)
    assert second == ChunkSync(kept=2, added=2, removed=1)

    with session_factory() as s:
        after = stored_chunks(s)
    assert set(after) == {"Intro.", "A.", "B, rewritten.", "C."}
    assert after["A."] == (before["A."][0], 1, [1.0, 0.0])
    assert after["C."] == (before["C."][0], 3, [1.0, 0.0])
    assert after["Intro."][1:] == (0, None)
    assert after["B, rewritten."][1:] == (2, None)


def test_link_titles_sets_and_clears_links(session_factory: sessionmaker[Session]) -> None:
    with session_factory.begin() as s:
        article_id = upsert_articles(s, [article()], FIRST_FETCH)[101]
        linked = add_title(s, TitleKind.MOVIE, 1, "Copper Falcon")
        cleared = add_title(s, TitleKind.MOVIE, 2, "Night Market")
        s.get_one(Title, cleared).wiki_article_id = article_id
    with session_factory.begin() as s:
        link_titles(s, {linked: TitleLink(article_id, WikiMatch.SEARCH), cleared: None})
    with session_factory() as s:
        links = s.execute(select(Title.id, Title.wiki_article_id, Title.wiki_match)).all()
        assert sorted(tuple(row) for row in links) == [
            (linked, article_id, WikiMatch.SEARCH),
            (cleared, None, None),
        ]


def test_link_titles_skips_and_returns_titles_that_no_longer_exist(
    session_factory: sessionmaker[Session],
) -> None:
    # `make import` may delete a title while `mcu-guide wiki` is still fetching.
    with session_factory.begin() as s:
        article_id = upsert_articles(s, [article()], FIRST_FETCH)[101]
        kept = add_title(s, TitleKind.MOVIE, 1, "Copper Falcon")
        deleted = add_title(s, TitleKind.MOVIE, 2, "Night Market")
    with session_factory.begin() as s:
        s.execute(delete(Title).where(Title.id == deleted))
    with session_factory.begin() as s:
        skipped = link_titles(
            s,
            {
                kept: TitleLink(article_id, WikiMatch.SEARCH),
                deleted: TitleLink(article_id, WikiMatch.SEARCH),
            },
        )
    assert skipped == [deleted]
    with session_factory() as s:
        links = s.execute(select(Title.id, Title.wiki_article_id, Title.wiki_match)).all()
        assert [tuple(row) for row in links] == [(kept, article_id, WikiMatch.SEARCH)]


def test_delete_orphan_articles_removes_unreferenced_articles_and_their_chunks(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory.begin() as s:
        ids = upsert_articles(s, [article(101), article(102, "Night Market")], FIRST_FETCH)
        sync_chunks(s, ids[102], [draft(0, "Orphan text.")])
        title_id = add_title(s, TitleKind.MOVIE, 1, "Copper Falcon")
        link_titles(s, {title_id: TitleLink(ids[101], WikiMatch.WIKIDATA)})
    with session_factory.begin() as s:
        assert delete_orphan_articles(s) == 1
    with session_factory() as s:
        assert s.scalars(select(WikiArticle.page_id)).all() == [101]
        assert s.scalars(select(WikiChunk)).all() == []


def test_chunks_needing_embedding_selects_missing_and_other_model(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory.begin() as s:
        article_id = upsert_articles(s, [article()], FIRST_FETCH)[101]
        sync_chunks(s, article_id, [draft(0, "A."), draft(1, "B."), draft(2, "C.")])
        ids = {text: chunk_id for text, (chunk_id, _, _) in stored_chunks(s).items()}
        save_embeddings(s, "fake-embed", {ids["B."]: [0.0, 1.0]})
        save_embeddings(s, "old-model", {ids["C."]: [1.0, 0.0]})

    with session_factory() as s:
        pending = chunks_needing_embedding(s, "fake-embed", limit=10)
        assert pending == [
            PendingChunk(ids["A."], ARTICLE_TITLE, "Plot", "A."),
            PendingChunk(ids["C."], ARTICLE_TITLE, "Plot", "C."),
        ]
        assert [c.id for c in chunks_needing_embedding(s, "fake-embed", limit=1)] == [ids["A."]]


def test_save_embeddings_sets_vector_and_model(session_factory: sessionmaker[Session]) -> None:
    with session_factory.begin() as s:
        article_id = upsert_articles(s, [article()], FIRST_FETCH)[101]
        sync_chunks(s, article_id, [draft(0, "A.")])
        chunk_id = s.scalars(select(WikiChunk.id)).one()
        save_embeddings(s, "fake-embed", {chunk_id: [0.6, 0.8]})
    with session_factory() as s:
        row = s.execute(select(WikiChunk.embedding, WikiChunk.embedding_model)).one()
        assert tuple(row) == ([0.6, 0.8], "fake-embed")


def test_save_embeddings_skips_chunks_that_no_longer_exist(
    session_factory: sessionmaker[Session],
) -> None:
    # A `wiki` run may delete a chunk while `embed` is still waiting for its vector.
    with session_factory.begin() as s:
        article_id = upsert_articles(s, [article()], FIRST_FETCH)[101]
        sync_chunks(s, article_id, [draft(0, "A."), draft(1, "B.")])
        ids = {text: chunk_id for text, (chunk_id, _, _) in stored_chunks(s).items()}
    with session_factory.begin() as s:
        s.execute(delete(WikiChunk).where(WikiChunk.id == ids["B."]))
    with session_factory.begin() as s:
        saved = save_embeddings(s, "fake-embed", {ids["A."]: [0.6, 0.8], ids["B."]: [0.8, 0.6]})
    assert saved == 1
    with session_factory() as s:
        rows = s.execute(select(WikiChunk.text, WikiChunk.embedding)).all()
        assert [tuple(row) for row in rows] == [("A.", [0.6, 0.8])]
