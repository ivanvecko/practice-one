"""The Wikidata/Wikipedia client against the fake Wikimedia APIs (no network)."""

import pytest

from mcu_guide.wiki.wikimedia_client import SearchHit, WikimediaError
from tests.fakes.wikimedia import FakeArticle, FakeWikimedia, sample_wiki, wiki_client_for


def test_wikidata_items_with_imdb_id_uses_haswbstatement() -> None:
    fake = sample_wiki()
    client = wiki_client_for(fake)
    assert client.wikidata_items_with_imdb_id("tt9000001") == ["Q901"]
    assert fake.requests[-1] == "wikidata.test query haswbstatement:P345=tt9000001"


def test_wikidata_items_with_unknown_imdb_id_is_empty() -> None:
    assert wiki_client_for(sample_wiki()).wikidata_items_with_imdb_id("tt0000000") == []


def test_enwiki_titles_reads_sitelinks_and_skips_items_without_one() -> None:
    fake = sample_wiki()
    fake.imdb_items["tt9000009"] = ["Q909", "Q901"]  # Q909 has no English article
    client = wiki_client_for(fake)
    assert client.enwiki_titles(["Q909", "Q901"]) == ["Copper Falcon (2008 film)"]


def test_enwiki_titles_without_items_makes_no_request() -> None:
    fake = sample_wiki()
    assert wiki_client_for(fake).enwiki_titles([]) == []
    assert fake.requests == []


def test_search_returns_hits_in_rank_order_with_description_and_disambiguation() -> None:
    fake = sample_wiki()
    fake.add(
        FakeArticle(
            page_id=199,
            title="Copper Falcon",
            revision_id=1999,
            extract="Copper Falcon may refer to:",
            description="Topics referred to by the same term",
            is_disambiguation=True,
        )
    )
    fake.search_results["copper falcon"] = ["Copper Falcon", "Copper Falcon (2008 film)"]
    hits = wiki_client_for(fake).search("copper falcon")
    assert hits == [
        SearchHit("Copper Falcon", "Topics referred to by the same term", True),
        SearchHit("Copper Falcon (2008 film)", "2008 film by Dana Example", False),
    ]


def test_search_without_results_is_empty() -> None:
    assert wiki_client_for(sample_wiki()).search("nothing like this") == []


def test_article_follows_redirects_and_returns_revision_and_url() -> None:
    fake = sample_wiki()
    fake.redirects["Copper Falcon (film)"] = "Copper Falcon (2008 film)"
    article = wiki_client_for(fake).article("Copper Falcon (film)")
    assert article is not None
    assert (article.title, article.page_id, article.revision_id) == (
        "Copper Falcon (2008 film)",
        101,
        1001,
    )
    assert article.url == "https://wikipedia.test/wiki/Copper_Falcon_(2008_film)"
    assert "== Plot ==" in article.extract
    assert not article.is_disambiguation
    assert article.redirect_section is None  # a redirect to the whole article


def test_article_reports_a_redirect_into_a_section() -> None:
    # Like "Avengers: Secret Wars", which leads to a section of the Phase Six article.
    fake = sample_wiki()
    fake.redirects["Copper Falcon 3"] = "Copper Falcon (2008 film)#Sequels"
    article = wiki_client_for(fake).article("Copper Falcon 3")
    assert article is not None
    assert (article.title, article.redirect_section) == ("Copper Falcon (2008 film)", "Sequels")


def test_article_returns_its_lead_image_even_when_it_is_not_free() -> None:
    # Film and series posters on Wikipedia are non-free (used under fair use), and
    # Wikipedia leaves those out of the lead image unless asked for them.
    fake = sample_wiki()
    fake.articles["Copper Falcon (2008 film)"].lead_image = "Copper_Falcon_poster.jpg"
    article = wiki_client_for(fake).article("Copper Falcon (2008 film)")
    assert article is not None
    assert article.lead_image_url == (
        "https://upload.wikimedia.test/thumb/Copper_Falcon_poster.jpg/200px-Copper_Falcon_poster.jpg"
    )


def test_article_without_a_lead_image() -> None:
    article = wiki_client_for(sample_wiki()).article("Copper Falcon (2008 film)")
    assert article is not None
    assert article.lead_image_url is None


def test_article_returns_none_when_missing() -> None:
    assert wiki_client_for(sample_wiki()).article("Quiet Town season 2") is None


def test_episodes_html_reads_the_episodes_section_of_that_revision() -> None:
    fake = sample_wiki()
    html = wiki_client_for(fake).episodes_html(1006)  # "Quiet Town season 1"
    assert html is not None and 'class="description"' in html
    assert fake.requests[-2:] == ["wikipedia.test parse 1006", "wikipedia.test parse 1006"]


def test_episodes_html_is_none_without_episodes_section() -> None:
    assert wiki_client_for(sample_wiki()).episodes_html(1001) is None  # a film


def test_throttle_waits_between_requests() -> None:
    sleeps: list[float] = []
    client = wiki_client_for(sample_wiki(), sleeps=sleeps, min_interval_s=0.2)
    client.search("first")
    client.search("second")
    assert sleeps == [0.2]


def test_retries_after_429_using_retry_after_header() -> None:
    fake = sample_wiki()
    fake.rate_limit_first = 2
    sleeps: list[float] = []
    assert wiki_client_for(fake, sleeps=sleeps).wikidata_items_with_imdb_id("tt9000001") == ["Q901"]
    assert sleeps == [3.0, 3.0]
    assert len(fake.requests) == 3


def test_429_without_retry_after_waits_at_least_five_seconds() -> None:
    # Wikimedia's rate-limit policy: without a Retry-After header, wait at least 5 s.
    fake = sample_wiki()
    fake.rate_limit_first = 2
    fake.rate_limit_retry_after = None
    sleeps: list[float] = []
    wiki_client_for(fake, sleeps=sleeps).wikidata_items_with_imdb_id("tt9000001")
    assert sleeps == [5.0, 5.0]


def test_gives_up_after_max_attempts_on_5xx() -> None:
    fake = sample_wiki()
    fake.fail_after_requests = 0
    sleeps: list[float] = []
    with pytest.raises(WikimediaError, match="503"):
        wiki_client_for(fake, sleeps=sleeps).search("anything")
    assert len(fake.requests) == 5
    assert sleeps == [1.0, 2.0, 4.0, 8.0]


def test_api_error_in_body_raises_immediately() -> None:
    fake = sample_wiki()
    fake.api_error = "badvalue"
    with pytest.raises(WikimediaError, match="badvalue"):
        wiki_client_for(fake).search("anything")
    assert len(fake.requests) == 1


def test_retries_when_search_is_too_busy() -> None:
    # Seen in a real run: Wikidata answered HTTP 200 with the API error
    # "cirrussearch-too-busy-error". That goes away by itself, so it's retried.
    fake = sample_wiki()
    fake.busy_first = 2
    sleeps: list[float] = []
    client = wiki_client_for(fake, sleeps=sleeps)
    assert client.wikidata_items_with_imdb_id("tt9000001") == ["Q901"]
    assert sleeps == [5.0, 10.0]


def test_internal_api_errors_are_retried_then_raised() -> None:
    fake = sample_wiki()
    fake.api_error = "internal_api_error_DBQueryError"
    with pytest.raises(WikimediaError, match="internal_api_error_DBQueryError"):
        wiki_client_for(fake).search("anything")
    assert len(fake.requests) == 5


def test_fake_requires_json_format_version_2() -> None:
    # Every request must ask for formatversion=2; the fake answers anything else with an
    # API error, so this test proves the client adds it.
    fake = FakeWikimedia()
    assert wiki_client_for(fake).search("anything") == []
