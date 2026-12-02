"""Matching titles to Wikipedia articles: overrides, then Wikidata, then search."""

from mcu_guide.db.models import TitleKind, WikiMatch
from mcu_guide.importer.records import TitleKey
from mcu_guide.wiki.matching import (
    Matched,
    SkippedByOverride,
    TitleInfo,
    Unmatched,
    WikiMatcher,
    normalize_name,
    pick_search_match,
    search_query,
)
from mcu_guide.wiki.wikimedia_client import SearchHit
from tests.fakes.wikimedia import (
    COPPER_FALCON,
    COPPER_FALCON_RETURNS,
    NIGHT_MARKET,
    QUIET_TOWN_S1,
    QUIET_TOWN_S2,
    SAMPLE_OVERRIDES,
    UNTITLED_FALCON_FILM,
    FakeWikimedia,
    sample_wiki,
    wiki_client_for,
)


def movie(name: str, year: int | None) -> TitleInfo:
    return TitleInfo(90, TitleKey(TitleKind.MOVIE, 90), name, None, year, None)


def show(name: str, season: int, year: int | None) -> TitleInfo:
    return TitleInfo(91, TitleKey(TitleKind.SHOW, 91), name, season, year, None)


def matcher_for(fake: FakeWikimedia, overrides: dict[TitleKey, str | None]) -> WikiMatcher:
    return WikiMatcher(wiki_client_for(fake), overrides)


def article_title(result: object) -> tuple[WikiMatch, str]:
    assert isinstance(result, Matched), result
    return result.method, result.article.title


# --- Pure helpers ------------------------------------------------------------------------


def test_describe_names_kind_id_title_season_and_year() -> None:
    assert UNTITLED_FALCON_FILM.describe() == "movie 4 'Untitled Falcon Film' (2028)"
    assert QUIET_TOWN_S2.describe() == "show 2 'Quiet Town' season 2 (2023)"
    assert movie("Someday", None).describe() == "movie 90 'Someday' (no date)"


def test_search_query_for_movie_and_show_season() -> None:
    assert search_query(COPPER_FALCON_RETURNS) == "Copper Falcon Returns 2010 film"
    assert search_query(movie("Someday", None)) == "Someday film"
    assert search_query(QUIET_TOWN_S2) == "Quiet Town season 2"
    assert search_query(show("Night Special", 0, 2026)) == "Night Special TV series"


def test_normalize_name_ignores_case_and_punctuation() -> None:
    assert normalize_name("She-Hulk: Attorney at Law") == normalize_name(
        "She Hulk: Attorney At Law"
    )
    assert normalize_name("X-Men '97") == "x men 97"


# --- The search rule ---------------------------------------------------------------------


def test_search_prefers_year_qualified_film_over_bare_title() -> None:
    hits = [
        SearchHit("Night Market", "2012 film by Dana Example", False),
        SearchHit("Night Market (2012 film)", "2012 film by Dana Example", False),
    ]
    assert pick_search_match(movie("Night Market", 2012), hits) == "Night Market (2012 film)"


def test_search_accepts_bare_title_when_description_is_a_film_of_that_year() -> None:
    hits = [
        SearchHit("Copper Falcon Returns", "2010 film by Dana Example", False),
        SearchHit("Copper Falcon (2008 film)", "2008 film by Dana Example", False),
    ]
    assert pick_search_match(COPPER_FALCON_RETURNS, hits) == "Copper Falcon Returns"


def test_search_prefers_season_article_for_a_show_season() -> None:
    hits = [
        SearchHit("Quiet Town (TV series)", "2021–2023 Example television series", False),
        SearchHit("Quiet Town season 2", "Season of television series", False),
    ]
    assert pick_search_match(QUIET_TOWN_S2, hits) == "Quiet Town season 2"


def test_search_accepts_show_article_with_matching_year_qualifier() -> None:
    hits = [
        SearchHit("Night Watch (2010 TV series)", "2010 American legal drama", False),
        SearchHit("Night Watch (2017 miniseries)", "2017 Example miniseries", False),
    ]
    assert pick_search_match(show("Night Watch", 1, 2017), hits) == "Night Watch (2017 miniseries)"


def test_search_rejects_other_year_disambiguation_and_character_pages() -> None:
    # Review Focus 4
    hits = [
        SearchHit("Ghost Moth (2007 film)", "2007 film by Dana Example", False),
        SearchHit("Ghost Moth", "Topics referred to by the same term", True),
        SearchHit("Ghost Moth (film)", "2007 film by Dana Example", False),
        SearchHit("Ghost Moth", "Fictional character", False),
    ]
    result = pick_search_match(movie("Ghost Moth", 2028), hits)
    assert result == Unmatched(
        "search found no acceptable article "
        "(top hits: 'Ghost Moth (2007 film)', 'Ghost Moth', 'Ghost Moth (film)')"
    )


def test_search_rejects_comic_pages_for_shows() -> None:  # Review Focus 4
    # Marvel shows often share their name with a comic; "series" alone isn't enough.
    runaways = [SearchHit("Runaways", "American comic book series", False)]
    zombies = [SearchHit("Marvel Zombies", "Five-issue comic book miniseries", False)]
    assert isinstance(pick_search_match(show("Runaways", 1, 2017), runaways), Unmatched)
    assert isinstance(pick_search_match(show("Marvel Zombies", 1, 2025), zombies), Unmatched)


def test_search_two_hits_of_equal_rank_is_ambiguous() -> None:  # Review Focus 4
    hits = [
        SearchHit("Quiet Town (TV series)", "Example television series", False),
        SearchHit("Quiet Town (miniseries)", "Example television miniseries", False),
    ]
    result = pick_search_match(show("Quiet Town", 0, 2021), hits)
    assert result == Unmatched(
        "search was ambiguous: 'Quiet Town (TV series)', 'Quiet Town (miniseries)'"
    )


def test_search_rejects_hits_without_description() -> None:
    hits = [SearchHit("Night Market", None, False), SearchHit("Night Market (film)", "", False)]
    assert isinstance(pick_search_match(movie("Night Market", 2012), hits), Unmatched)


def test_search_with_no_hits_says_so() -> None:
    assert pick_search_match(movie("Night Market", 2012), []) == Unmatched("search found nothing")


# --- The matcher, against the fake Wikimedia ---------------------------------------------


def test_override_wins_over_wikidata() -> None:
    result = matcher_for(sample_wiki(), SAMPLE_OVERRIDES).match(NIGHT_MARKET)
    assert article_title(result) == (WikiMatch.OVERRIDE, "Night Market (heist film)")


def test_null_override_skips_title_without_requests() -> None:
    fake = sample_wiki()
    result = matcher_for(fake, {COPPER_FALCON.key: None}).match(COPPER_FALCON)
    assert result == SkippedByOverride()
    assert fake.requests == []


def test_override_naming_missing_article_is_unmatched_with_reason() -> None:
    # Review Focus 5
    overrides: dict[TitleKey, str | None] = {NIGHT_MARKET.key: "Night Market (renamed)"}
    result = matcher_for(sample_wiki(), overrides).match(NIGHT_MARKET)
    assert result == Unmatched(
        "override article 'Night Market (renamed)' was not found on Wikipedia"
    )


def test_override_naming_disambiguation_page_is_unmatched() -> None:
    fake = sample_wiki()
    fake.articles["Night Market (2012 film)"].is_disambiguation = True
    overrides: dict[TitleKey, str | None] = {NIGHT_MARKET.key: "Night Market (2012 film)"}
    result = matcher_for(fake, overrides).match(NIGHT_MARKET)
    assert isinstance(result, Unmatched) and "disambiguation" in result.reason


def test_override_redirecting_into_a_section_is_unmatched_with_reason() -> None:
    fake = sample_wiki()
    fake.redirects["Night Market heist"] = "Night Market (heist film)#Synopsis"
    overrides: dict[TitleKey, str | None] = {NIGHT_MARKET.key: "Night Market heist"}
    result = matcher_for(fake, overrides).match(NIGHT_MARKET)
    assert result == Unmatched(
        "override article 'Night Market heist' only redirects to the section 'Synopsis' "
        "of 'Night Market (heist film)'"
    )


def test_wikidata_link_into_a_section_of_another_article_is_not_used() -> None:
    # An announced film whose Wikidata link leads to a section of another article (the
    # "Avengers: Secret Wars" case) must not get that article's text as its own.
    copper_falcon_3 = TitleInfo(
        7, TitleKey(TitleKind.MOVIE, 7), "Copper Falcon 3", None, 2014, "tt9000007"
    )
    fake = sample_wiki()
    fake.imdb_items["tt9000007"] = ["Q907"]
    fake.sitelinks["Q907"] = "Copper Falcon 3"
    fake.redirects["Copper Falcon 3"] = "Copper Falcon (2008 film)#Sequels"
    fake.search_results["Copper Falcon 3 2014 film"] = ["Copper Falcon (2008 film)"]
    result = matcher_for(fake, {}).match(copper_falcon_3)
    assert result == Unmatched(
        "search found no acceptable article (top hits: 'Copper Falcon (2008 film)')"
    )


def test_wikidata_show_season_redirecting_into_series_section_uses_series_article() -> None:
    # "<series> season 2" often redirects to the series article's "Season 2" section. The
    # season then shares the series article, as when the season page doesn't exist.
    fake = sample_wiki()
    fake.redirects["Quiet Town season 2"] = "Quiet Town (TV series)#Season 2"
    result = matcher_for(fake, {}).match(QUIET_TOWN_S2)
    assert article_title(result) == (WikiMatch.WIKIDATA, "Quiet Town (TV series)")


def test_wikidata_match_via_imdb_id() -> None:
    result = matcher_for(sample_wiki(), {}).match(COPPER_FALCON)
    assert article_title(result) == (WikiMatch.WIKIDATA, "Copper Falcon (2008 film)")


def test_wikidata_show_season_uses_season_article_when_it_exists() -> None:
    result = matcher_for(sample_wiki(), {}).match(QUIET_TOWN_S1)
    assert article_title(result) == (WikiMatch.WIKIDATA, "Quiet Town season 1")


def test_wikidata_show_season_shares_series_article_otherwise() -> None:
    result = matcher_for(sample_wiki(), {}).match(QUIET_TOWN_S2)
    assert article_title(result) == (WikiMatch.WIKIDATA, "Quiet Town (TV series)")


def test_wikidata_without_enwiki_sitelink_falls_back_to_search() -> None:
    fake = sample_wiki()
    del fake.sitelinks["Q901"]
    fake.search_results["Copper Falcon 2008 film"] = ["Copper Falcon (2008 film)"]
    result = matcher_for(fake, {}).match(COPPER_FALCON)
    assert article_title(result) == (WikiMatch.SEARCH, "Copper Falcon (2008 film)")


def test_search_match_for_title_without_imdb_id() -> None:
    result = matcher_for(sample_wiki(), {}).match(COPPER_FALCON_RETURNS)
    assert article_title(result) == (WikiMatch.SEARCH, "Copper Falcon Returns")


def test_unmatched_title_reason_lists_top_hits() -> None:
    result = matcher_for(sample_wiki(), {}).match(UNTITLED_FALCON_FILM)
    assert result == Unmatched(
        "search found no acceptable article (top hits: 'Copper Falcon (2008 film)')"
    )


def test_seasons_sharing_an_imdb_id_ask_wikidata_once() -> None:
    fake = sample_wiki()
    matcher = matcher_for(fake, {})
    matcher.match(QUIET_TOWN_S1)
    matcher.match(QUIET_TOWN_S2)
    assert len([r for r in fake.requests if "haswbstatement" in r]) == 1
    # The series article was also fetched only once, though both seasons needed it.
    assert fake.requests.count("wikipedia.test query Quiet Town (TV series)") == 1
