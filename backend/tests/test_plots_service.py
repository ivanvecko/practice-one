"""Plot search over the Wikipedia chunks, against the invented catalog."""

from sqlalchemy.orm import Session

from mcu_guide.db.models import TitleKind
from mcu_guide.services.plots import embedded_chunk_count, search_plots, titles_without_article
from mcu_guide.services.refs import TitleRef
from tests.fakes.catalog import (
    FAKE_EMBED_MODEL,
    FALCON_2008,
    FALCON_ARTICLE_URL,
    FALCON_RETURNS,
    OLD_MODEL_CHUNK,
    PLOT_CHUNK,
    PREMISE_CHUNK,
    QUIET_TOWN_S1,
)


def test_closest_chunks_first_and_only_from_the_same_model(catalog_session: Session) -> None:
    passages = search_plots(catalog_session, [0.0, 1.0, 0.1], FAKE_EMBED_MODEL)
    assert passages[0].chunk_id == PLOT_CHUNK
    assert OLD_MODEL_CHUNK not in [p.chunk_id for p in passages]
    best = passages[0]
    assert (best.article_title, best.article_url, best.section) == (
        "Copper Falcon (2008 film)",
        FALCON_ARTICLE_URL,
        "Plot",
    )
    assert best.text == "Mira Vale escapes the cave in a copper suit."
    assert best.titles == (TitleRef(TitleKind.MOVIE, 1),)
    assert 0.99 < best.similarity <= 1.0


def test_limit_caps_the_number_of_passages(catalog_session: Session) -> None:
    assert len(search_plots(catalog_session, [1.0, 1.0, 1.0], FAKE_EMBED_MODEL, limit=2)) == 2


def test_title_filter_limits_to_their_articles_and_shared_articles_list_every_title(
    catalog_session: Session,
) -> None:
    passages = search_plots(
        catalog_session, [1.0, 0.0, 0.0], FAKE_EMBED_MODEL, title_ids=[QUIET_TOWN_S1]
    )
    assert [p.chunk_id for p in passages] == [PREMISE_CHUNK]
    assert passages[0].titles == (TitleRef(TitleKind.SHOW, 1), TitleRef(TitleKind.SHOW, 2))


def test_title_filter_with_no_article_finds_nothing(catalog_session: Session) -> None:
    assert search_plots(catalog_session, [1.0, 0.0, 0.0], FAKE_EMBED_MODEL, [FALCON_RETURNS]) == []


def test_titles_without_article_and_embedded_chunk_count(catalog_session: Session) -> None:
    assert titles_without_article(catalog_session, [FALCON_2008, FALCON_RETURNS]) == [
        FALCON_RETURNS
    ]
    assert embedded_chunk_count(catalog_session, FAKE_EMBED_MODEL) == 3
    assert embedded_chunk_count(catalog_session, "other") == 0
