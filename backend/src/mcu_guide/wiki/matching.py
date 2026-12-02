"""Finds each title's English Wikipedia article. Three steps, first answer wins:

1. **Override:** our own choice in backend/data/wikipedia_overrides.yaml.
2. **Wikidata:** the item with the title's IMDb id, and that item's English article. For a
   TV season, the season's own article ("Loki season 1") is preferred when it exists,
   because MCUAPI gives every season the series' IMDb id.
3. **Wikipedia search,** accepted only when exactly one result clearly is the title (see
   `pick_search_match`). A wrong article would feed the agent the wrong plot, so when in
   doubt the title stays unmatched and is listed in the report instead.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from mcu_guide.db.models import TitleKind, WikiMatch
from mcu_guide.importer.records import TitleKey
from mcu_guide.wiki.wikimedia_client import ArticleText, SearchHit, WikimediaClient

# How a search result's title ends in a qualifier: "Iron Man (2008 film)".
QUALIFIED_TITLE = re.compile(r"^(?P<base>.*?)\s*\((?P<qualifier>[^()]*)\)$")

# Words a TV article's short description contains, for example "Season of television
# series" or "2022 Marvel Studios television special".
SHOW_DESCRIPTION_WORDS = ("series", "season", "television", "special")

# Words that mean a page about something else. Many Marvel shows share their name with a
# comic ("Runaways": "American comic book series"), and "series" alone would accept it.
NOT_SHOW_DESCRIPTION_WORDS = ("comic", "book", "novel", "video game")

# Qualifiers Wikipedia uses for TV articles: "Hawkeye (miniseries)", "Loki (TV series)".
SHOW_QUALIFIERS = ("tv series", "miniseries", "tv special")


@dataclass(frozen=True)
class TitleInfo:
    """What matching needs to know about one title (read from the `titles` table)."""

    id: int  # our database id
    key: TitleKey
    name: str
    season: int | None
    year: int | None  # the release year
    imdb_id: str | None

    def describe(self) -> str:
        """For example "movie 4 'Untitled Falcon Film' (2028)", as shown in the report."""
        season = f" season {self.season}" if self.season is not None else ""
        year = self.year if self.year is not None else "no date"
        return f"{self.key.kind} {self.key.source_id} '{self.name}'{season} ({year})"


# The three possible results of matching one title. Together they work like a Swift enum
# with associated values: `match` returns exactly one of them.
@dataclass(frozen=True)
class Matched:
    method: WikiMatch
    article: ArticleText


@dataclass(frozen=True)
class Unmatched:
    reason: str


@dataclass(frozen=True)
class SkippedByOverride:
    """The override file says this title has no article yet."""


MatchResult = Matched | Unmatched | SkippedByOverride


def normalize_name(text: str) -> str:
    """Lower case, with punctuation turned into spaces, so "She-Hulk: Attorney at Law" and
    "She Hulk: Attorney At Law" compare equal."""
    return " ".join(re.findall(r"[0-9a-z]+", text.casefold()))


def search_query(title: TitleInfo) -> str:
    """For example "Iron Man 2008 film" or "Loki season 2"."""
    if title.key.kind is TitleKind.MOVIE:
        return f"{title.name} {title.year} film" if title.year is not None else f"{title.name} film"
    if title.season is not None and title.season >= 1:
        return f"{title.name} season {title.season}"
    return f"{title.name} TV series"


def pick_search_match(title: TitleInfo, hits: Sequence[SearchHit]) -> str | Unmatched:
    """The search result that clearly is `title`, or why there is none.

    Each result that could be the title gets a rank (1 is the most specific name, see
    `_rank`). The best rank wins, but only if exactly one result has it; two results of
    the same best rank are ambiguous.
    """
    ranked = [(rank, hit) for hit in hits if (rank := _rank(title, hit)) is not None]
    if not ranked:
        if not hits:
            return Unmatched("search found nothing")
        return Unmatched(f"search found no acceptable article (top hits: {_quoted(hits)})")
    best_rank = min(rank for rank, _ in ranked)
    best = [hit for rank, hit in ranked if rank == best_rank]
    if len(best) > 1:
        return Unmatched(f"search was ambiguous: {_quoted(best)}")
    return best[0].title


def _rank(title: TitleInfo, hit: SearchHit) -> int | None:
    """How well a search result's name fits the title (1 is best), or None if the result
    can't be the title at all.

    Movies:  1 "<name> (<year> film)"   2 "<name> (film)"   3 "<name>"
    Shows:   1 "<name> season <n>"      2 "<name> (<year> TV series)" (or miniseries, TV special)
             3 "<name> (TV series)"     4 "<name>"

    The short description must also fit: a movie's mentions "film" and, when we know the
    year, the year must appear in the name or the description; a show's mentions "series",
    "season", "television" or "special", and not "comic" or "book". That keeps out
    character and comic pages and other films of the same name.
    """
    if hit.is_disambiguation or not hit.description:
        return None
    description = hit.description.casefold()
    qualified = QUALIFIED_TITLE.match(hit.title)
    base = qualified["base"] if qualified else hit.title
    qualifier = qualified["qualifier"].casefold() if qualified else None
    year = str(title.year) if title.year is not None else None

    if title.key.kind is TitleKind.MOVIE:
        if "film" not in description:
            return None
        if year is not None and year not in f"{qualifier or ''} {description}":
            return None
        if normalize_name(base) != normalize_name(title.name):
            return None
        if qualifier is None:
            return 3
        if year is not None and qualifier == f"{year} film":
            return 1
        return 2 if qualifier == "film" else None

    if not any(word in description for word in SHOW_DESCRIPTION_WORDS):
        return None
    if any(word in description for word in NOT_SHOW_DESCRIPTION_WORDS):
        return None
    if title.season is not None and title.season >= 1 and qualifier is None:
        season_article = normalize_name(f"{title.name} season {title.season}")
        if normalize_name(base) == season_article:
            return 1
    if normalize_name(base) != normalize_name(title.name):
        return None
    if qualifier is None:
        return 4
    if year is not None and qualifier in {f"{year} {kind}" for kind in SHOW_QUALIFIERS}:
        return 2
    return 3 if qualifier in SHOW_QUALIFIERS else None


def _quoted(hits: Sequence[SearchHit]) -> str:
    return ", ".join(f"'{hit.title}'" for hit in hits[:3])


def _without_qualifier(article_title: str) -> str:
    """ "Loki (TV series)" -> "Loki"."""
    qualified = QUALIFIED_TITLE.match(article_title)
    return qualified["base"] if qualified else article_title


class WikiMatcher:
    """Matches titles one at a time, remembering what it already asked Wikimedia.

    Seasons of one show share an IMDb id and often an article, so without the two caches
    below the same questions would be sent several times in one run.
    """

    def __init__(self, client: WikimediaClient, overrides: Mapping[TitleKey, str | None]) -> None:
        self._client = client
        self._overrides = overrides
        self._articles_by_name: dict[str, ArticleText | None] = {}
        self._enwiki_titles_by_imdb_id: dict[str, list[str]] = {}

    def match(self, title: TitleInfo) -> MatchResult:
        if title.key in self._overrides:
            return self._match_override(self._overrides[title.key])
        if title.imdb_id is not None:
            found = self._match_wikidata(title, title.imdb_id)
            if found is not None:
                return found
        return self._match_search(title)

    def _match_override(self, name: str | None) -> MatchResult:
        if name is None:
            return SkippedByOverride()
        article = self._article(name)
        if article is None:
            return Unmatched(f"override article '{name}' was not found on Wikipedia")
        if article.is_disambiguation:
            return Unmatched(f"override article '{name}' is a disambiguation page")
        if article.redirect_section is not None:
            return Unmatched(
                f"override article '{name}' only redirects to the section "
                f"'{article.redirect_section}' of '{article.title}'"
            )
        return Matched(WikiMatch.OVERRIDE, article)

    def _match_wikidata(self, title: TitleInfo, imdb_id: str) -> Matched | None:
        """None when Wikidata has no single usable article; matching then tries search."""
        if imdb_id not in self._enwiki_titles_by_imdb_id:
            items = self._client.wikidata_items_with_imdb_id(imdb_id)
            self._enwiki_titles_by_imdb_id[imdb_id] = self._client.enwiki_titles(items)
        names = self._enwiki_titles_by_imdb_id[imdb_id]
        if len(names) != 1:
            return None
        article = self._usable_article(names[0])
        if article is None:
            return None
        if title.key.kind is TitleKind.SHOW and title.season is not None and title.season >= 1:
            season_name = f"{_without_qualifier(article.title)} season {title.season}"
            season_article = self._usable_article(season_name)
            if season_article is not None:
                article = season_article
        return Matched(WikiMatch.WIKIDATA, article)

    def _match_search(self, title: TitleInfo) -> MatchResult:
        picked = pick_search_match(title, self._client.search(search_query(title)))
        if isinstance(picked, Unmatched):
            return picked
        article = self._usable_article(picked)
        if article is None:
            return Unmatched(f"search result '{picked}' could not be fetched")
        return Matched(WikiMatch.SEARCH, article)

    def _usable_article(self, name: str) -> ArticleText | None:
        """The article, unless it's missing, a disambiguation page, or `name` only
        redirects to a section of an article about something else."""
        article = self._article(name)
        if article is None or article.is_disambiguation or article.redirect_section is not None:
            return None
        return article

    def _article(self, name: str) -> ArticleText | None:
        if name not in self._articles_by_name:
            self._articles_by_name[name] = self._client.article(name)
        return self._articles_by_name[name]
