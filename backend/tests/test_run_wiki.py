"""The whole wiki step against the fake Wikimedia APIs and a fake embedder."""

from typing import Any

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.models import Title, WikiArticle, WikiChunk, WikiMatch
from mcu_guide.embeddings import EmbeddingError
from mcu_guide.wiki.run import WikiReport, embed_pending_chunks, run_wiki
from mcu_guide.wiki.wikimedia_client import WikimediaError
from tests.fakes.embedder import FakeEmbedder
from tests.fakes.wikimedia import (
    SAMPLE_OVERRIDES,
    SAMPLE_TITLES,
    FakeWikimedia,
    sample_wiki,
    seed_titles,
    wiki_client_for,
)

NEW_COPPER_FALCON_PLOT = (
    "Mira Vale crashes her plane in the copper hills and builds a flying suit from the wreck.\n"
    "She returns to the city and finds her old rival selling copies of her designs.\n"
    "In a chase over the river, Mira grounds the rival's drones and keeps the suit."
)


def noop(_: str) -> None:
    pass


def run(session_factory: sessionmaker[Session], fake: FakeWikimedia) -> WikiReport:
    return run_wiki(session_factory, wiki_client_for(fake), SAMPLE_OVERRIDES, progress=noop)


def embed(
    session_factory: sessionmaker[Session], embedder: FakeEmbedder, batch_size: int = 32
) -> int:
    return embed_pending_chunks(session_factory, embedder, progress=noop, batch_size=batch_size)


def title_links(
    session_factory: sessionmaker[Session],
) -> dict[int, tuple[str | None, WikiMatch | None]]:
    """Title id -> (article title, match method)."""
    with session_factory() as s:
        rows = s.execute(
            select(Title.id, WikiArticle.title, Title.wiki_match).outerjoin(
                WikiArticle, WikiArticle.id == Title.wiki_article_id
            )
        )
        return {row.id: (row.title, row.wiki_match) for row in rows}


def chunks_of(session_factory: sessionmaker[Session], article_title: str) -> list[tuple[str, str]]:
    """(section, text) of an article's chunks, in order."""
    with session_factory() as s:
        rows = s.execute(
            select(WikiChunk.section, WikiChunk.text)
            .join(WikiArticle, WikiArticle.id == WikiChunk.article_id)
            .where(WikiArticle.title == article_title)
            .order_by(WikiChunk.position)
        )
        return [(row.section, row.text) for row in rows]


def wiki_snapshot(session_factory: sessionmaker[Session]) -> dict[str, list[tuple[Any, ...]]]:
    """Everything the wiki step writes, in a comparable form."""
    with session_factory() as s:
        return {
            "articles": sorted(
                tuple(row)
                for row in s.execute(
                    select(WikiArticle.page_id, WikiArticle.title, WikiArticle.revision_id)
                )
            ),
            "chunks": sorted(
                tuple(row)
                for row in s.execute(
                    select(WikiChunk.id, WikiChunk.content_hash, WikiChunk.embedding_model)
                )
            ),
            "links": sorted(
                tuple(row)
                for row in s.execute(select(Title.id, Title.wiki_article_id, Title.wiki_match))
            ),
        }


def test_wiki_run_matches_fetches_chunks_and_links_titles(
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    report = run(session_factory, sample_wiki())

    assert report.titles == 6
    assert (report.matched_by_override, report.matched_by_wikidata, report.matched_by_search) == (
        1,
        3,
        1,
    )
    assert report.unmatched == [
        "movie 4 'Untitled Falcon Film' (2028): search found no acceptable article "
        "(top hits: 'Copper Falcon (2008 film)')"
    ]
    assert report.articles == 5 and report.warnings == []
    assert title_links(session_factory) == {
        1: ("Copper Falcon (2008 film)", WikiMatch.WIKIDATA),
        2: ("Copper Falcon Returns", WikiMatch.SEARCH),
        3: ("Night Market (heist film)", WikiMatch.OVERRIDE),
        4: (None, None),
        5: ("Quiet Town season 1", WikiMatch.WIKIDATA),
        6: ("Quiet Town (TV series)", WikiMatch.WIKIDATA),
    }
    # The lead and the Plot are kept; Production and References are not.
    sections = [section for section, _ in chunks_of(session_factory, "Copper Falcon (2008 film)")]
    assert sections == ["Introduction", "Plot"]
    with session_factory() as s:
        all_text = " ".join(s.scalars(select(WikiChunk.text)))
    assert "Filming took place" not in all_text and "Invented critics" not in all_text
    assert report.chunks_added == 10 and report.chunks_kept == 0


def test_wiki_run_stores_episode_summaries_for_season_articles(
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())
    assert chunks_of(session_factory, "Quiet Town season 1") == [
        ("Introduction", "The first season of the invented series Quiet Town."),
        (
            "Episodes",
            '"Paper Lanterns": Mira returns to Quiet Town and finds the bridge gone.\n'
            '"Low Tide": The mayor hides the flood maps.',
        ),
    ]
    # The series article's episode table has no summaries, so it has no Episodes chunk.
    sections = [section for section, _ in chunks_of(session_factory, "Quiet Town (TV series)")]
    assert sections == ["Introduction", "Premise"]


def test_titles_sharing_an_article_store_it_once(
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    fake = sample_wiki()
    del fake.articles["Quiet Town season 1"]  # now both seasons share the series article
    report = run(session_factory, fake)

    links = title_links(session_factory)
    assert links[5] == links[6] == ("Quiet Town (TV series)", WikiMatch.WIKIDATA)
    assert report.articles == 4
    with session_factory() as s:
        count = s.scalar(
            select(func.count())
            .select_from(WikiArticle)
            .where(WikiArticle.title == "Quiet Town (TV series)")
        )
    assert count == 1
    assert len(chunks_of(session_factory, "Quiet Town (TV series)")) == 2


def test_wiki_run_stores_each_articles_lead_image(session_factory: sessionmaker[Session]) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    fake = sample_wiki()
    fake.articles["Copper Falcon (2008 film)"].lead_image = "Copper_Falcon_poster.jpg"
    run(session_factory, fake)
    with session_factory() as s:
        rows = s.execute(select(WikiArticle.title, WikiArticle.lead_image_url))
        images = {row.title: row.lead_image_url for row in rows}
    assert images.pop("Copper Falcon (2008 film)") == (
        "https://upload.wikimedia.test/thumb/Copper_Falcon_poster.jpg/200px-Copper_Falcon_poster.jpg"
    )
    assert images and set(images.values()) == {None}  # the other articles have none


def test_failed_fetch_leaves_wiki_data_unchanged(
    session_factory: sessionmaker[Session],
) -> None:  # Review Focus 2
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())
    embed(session_factory, FakeEmbedder())
    before = wiki_snapshot(session_factory)

    # The next run would change a plot, but Wikimedia starts failing partway through
    # matching (after 8 requests) and keeps failing through every retry.
    broken = sample_wiki()
    broken.replace_plot("Copper Falcon (2008 film)", NEW_COPPER_FALCON_PLOT)
    broken.fail_after_requests = 8
    with pytest.raises(WikimediaError):
        run(session_factory, broken)
    assert wiki_snapshot(session_factory) == before


def test_rerun_with_one_changed_paragraph_reembeds_only_that_chunk(
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())
    assert embed(session_factory, FakeEmbedder()) == 10

    unchanged = run(session_factory, sample_wiki())
    assert (unchanged.chunks_kept, unchanged.chunks_added, unchanged.chunks_removed) == (10, 0, 0)
    assert embed(session_factory, FakeEmbedder()) == 0

    edited = sample_wiki()
    edited.replace_plot("Copper Falcon (2008 film)", NEW_COPPER_FALCON_PLOT)
    report = run(session_factory, edited)
    assert (report.chunks_kept, report.chunks_added, report.chunks_removed) == (9, 1, 1)
    embedder = FakeEmbedder()
    assert embed(session_factory, embedder) == 1
    # What was embedded names the article and section above the text.
    assert embedder.calls == [[f"Copper Falcon (2008 film) — Plot\n\n{NEW_COPPER_FALCON_PLOT}"]]
    with session_factory() as s:
        assert s.scalar(select(WikiArticle.revision_id).where(WikiArticle.page_id == 101)) == 1002


def test_model_change_reembeds_every_chunk(session_factory: sessionmaker[Session]) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())
    assert embed(session_factory, FakeEmbedder("fake-embed")) == 10
    assert embed(session_factory, FakeEmbedder("other-embed")) == 10
    with session_factory() as s:
        assert set(s.scalars(select(WikiChunk.embedding_model))) == {"other-embed"}


class FailsOnSecondCall(FakeEmbedder):
    def embed_documents(self, texts: Any) -> list[list[float]]:
        if self.calls:
            raise EmbeddingError("Ollama stopped (fake)")
        return super().embed_documents(texts)


def test_embedding_failure_keeps_earlier_batches(session_factory: sessionmaker[Session]) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())
    with pytest.raises(EmbeddingError):
        embed(session_factory, FailsOnSecondCall(), batch_size=2)
    with session_factory() as s:
        models = list(s.scalars(select(WikiChunk.embedding_model)))
    assert models.count("fake-embed") == 2 and models.count(None) == 8


def embedded_count(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as s:
        return s.scalar(select(func.count(WikiChunk.embedding))) or 0


def test_empty_vector_raises_and_saves_nothing(session_factory: sessionmaker[Session]) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())
    with pytest.raises(EmbeddingError, match="empty"):
        embed(session_factory, FakeEmbedder(dimensions=0))
    assert embedded_count(session_factory) == 0


class OneShortVector(FakeEmbedder):
    """Returns one vector with a number missing, as a broken model might."""

    def embed_documents(self, texts: Any) -> list[list[float]]:
        vectors = super().embed_documents(texts)
        return [vectors[0][:-1], *vectors[1:]]


def test_vectors_of_different_sizes_raise_and_save_nothing(
    session_factory: sessionmaker[Session],
) -> None:
    # One vector of another size would make every similarity search over the chunks fail.
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())
    with pytest.raises(EmbeddingError, match="different sizes"):
        embed(session_factory, OneShortVector())
    assert embedded_count(session_factory) == 0


def test_vector_size_must_match_stored_vectors_of_the_same_model(
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())
    assert embed(session_factory, FakeEmbedder(dimensions=8)) == 10

    edited = sample_wiki()
    edited.replace_plot("Copper Falcon (2008 film)", NEW_COPPER_FALCON_PLOT)
    run(session_factory, edited)  # one new chunk to embed
    # Same model name, but its vectors now have 4 numbers instead of 8.
    with pytest.raises(EmbeddingError, match="4 numbers, but the stored ones have 8"):
        embed(session_factory, FakeEmbedder(dimensions=4))
    assert embedded_count(session_factory) == 9


def test_title_removed_upstream_orphans_article_removed_next_run(
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())
    with session_factory.begin() as s:
        s.execute(delete(Title).where(Title.id == 2))  # as the MCUAPI import would

    report = run(session_factory, sample_wiki())
    assert report.articles_removed == 1
    assert chunks_of(session_factory, "Copper Falcon Returns") == []
    with session_factory() as s:
        assert "Copper Falcon Returns" not in s.scalars(select(WikiArticle.title)).all()


def test_title_removed_during_the_run_is_skipped_with_a_warning(
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)

    def remove_title_2_before_writing(line: str) -> None:
        # As if `make import` ran in another terminal, and MCUAPI no longer had title 2.
        if line.startswith("Writing to the database"):
            with session_factory.begin() as s:
                s.execute(delete(Title).where(Title.id == 2))

    report = run_wiki(
        session_factory,
        wiki_client_for(sample_wiki()),
        SAMPLE_OVERRIDES,
        remove_title_2_before_writing,
    )
    assert report.warnings == [
        "movie 2 'Copper Falcon Returns' (2010) was removed from the database during the "
        "run, so it was not linked"
    ]
    links = title_links(session_factory)
    assert 2 not in links
    assert links[1] == ("Copper Falcon (2008 film)", WikiMatch.WIKIDATA)
    assert chunks_of(session_factory, "Copper Falcon Returns") == []


def test_chunk_removed_while_embedding_is_skipped(
    session_factory: sessionmaker[Session],
) -> None:
    seed_titles(session_factory, SAMPLE_TITLES)
    run(session_factory, sample_wiki())

    class RemovesAChunkWhileEmbedding(FakeEmbedder):
        """Deletes one chunk of its first batch, as a `wiki` run in another terminal
        might while Ollama is working on that batch."""

        def embed_documents(self, texts: Any) -> list[list[float]]:
            if not self.calls:
                with session_factory.begin() as s:
                    first_id = s.scalars(select(WikiChunk.id).order_by(WikiChunk.id)).first()
                    s.execute(delete(WikiChunk).where(WikiChunk.id == first_id))
            return super().embed_documents(texts)

    assert embed(session_factory, RemovesAChunkWhileEmbedding()) == 9
    with session_factory() as s:
        models = list(s.scalars(select(WikiChunk.embedding_model)))
    assert models == ["fake-embed"] * 9


def test_run_without_titles_does_nothing(session_factory: sessionmaker[Session]) -> None:
    fake = sample_wiki()
    report = run(session_factory, fake)
    assert report.titles == 0
    assert fake.requests == []


def test_summary_lists_counts_unmatched_and_warnings() -> None:
    report = WikiReport(
        titles=6,
        matched_by_override=1,
        matched_by_wikidata=3,
        matched_by_search=1,
        skipped_by_override=0,
        articles=5,
        articles_removed=1,
        chunks_kept=7,
        chunks_added=3,
        chunks_removed=2,
        unmatched=["movie 4 'Untitled Falcon Film' (2028): search found nothing"],
        warnings=["Article 'X' has no lead or story text"],
        duration_s=12.34,
    )
    assert report.summary().splitlines() == [
        "Titles: 6",
        "Matched: 5 (override 1, Wikidata 3, search 1)",
        "No article (override): 0",
        "Articles: 5 (removed 1)",
        "Chunks: 10 (unchanged 7, new 3, removed 2)",
        "Duration: 12.3s",
        "Unmatched titles (1), add them to backend/data/wikipedia_overrides.yaml:",
        "  - movie 4 'Untitled Falcon Film' (2028): search found nothing",
        "Warnings (1):",
        "  - Article 'X' has no lead or story text",
    ]


def test_progress_reports_each_title_and_each_article(
    session_factory: sessionmaker[Session],
) -> None:
    # A real run takes about 50 minutes at Wikimedia's pace, so it must show it's alive.
    seed_titles(session_factory, SAMPLE_TITLES)
    lines: list[str] = []
    run_wiki(session_factory, wiki_client_for(sample_wiki()), SAMPLE_OVERRIDES, lines.append)
    assert "  1/6 movie 1 'Copper Falcon' (2008): Wikidata -> Copper Falcon (2008 film)" in lines
    assert "  2/6 movie 2 'Copper Falcon Returns' (2010): search -> Copper Falcon Returns" in lines
    assert "  3/6 movie 3 'Night Market' (2012): override -> Night Market (heist film)" in lines
    assert "  4/6 movie 4 'Untitled Falcon Film' (2028): unmatched" in lines
    assert "  1/5 Copper Falcon (2008 film)" in lines
    assert "  5/5 Quiet Town (TV series)" in lines
