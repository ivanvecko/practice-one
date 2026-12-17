"""Fake Wikidata and Wikipedia APIs that run inside the test process, plus invented data.

Like `fakes/mcuapi.py`, this answers an `httpx.Client` through `httpx.MockTransport`. The
response shapes copy the real MediaWiki API with `formatversion=2` (checked 2026-12-01);
every article name, page id and sentence is invented. Wikipedia text is CC BY-SA, so no
real text may ever be copied in here.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import httpx
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.models import Title, TitleKind
from mcu_guide.importer.records import TitleKey
from mcu_guide.wiki.matching import TitleInfo
from mcu_guide.wiki.wikimedia_client import WikimediaClient

FAKE_WIKIDATA_URL = "https://wikidata.test/w/api.php"
FAKE_WIKIPEDIA_URL = "https://wikipedia.test/w/api.php"

Json = dict[str, Any]


@dataclass
class FakeArticle:
    page_id: int
    title: str
    revision_id: int
    extract: str  # TextExtracts-style plain text with "== Heading ==" lines
    description: str | None = None  # the short description search results show
    is_disambiguation: bool = False
    # When set, the article has an "Episodes" section (index 1) with this HTML.
    episodes_html: str | None = None
    # The lead image's file name, such as "Copper_Falcon_poster.jpg". Like a real poster,
    # it is non-free: the fake only shows it to a request with `pilicense=any`.
    lead_image: str | None = None


@dataclass
class FakeWikimedia:
    imdb_items: dict[str, list[str]] = field(default_factory=dict)  # IMDb id -> Q-ids
    sitelinks: dict[str, str] = field(default_factory=dict)  # Q-id -> enwiki title
    articles: dict[str, FakeArticle] = field(default_factory=dict)  # by title
    # name -> article title, or "<article title>#<section>" for a redirect into a section
    redirects: dict[str, str] = field(default_factory=dict)
    search_results: dict[str, list[str]] = field(default_factory=dict)  # query -> titles

    # Test controls
    fail_after_requests: int | None = None  # answer 503 to every request after this many
    rate_limit_first: int = 0  # answer 429 to the first N requests
    rate_limit_retry_after: str | None = "3"  # the 429's Retry-After header (None: no header)
    api_error: str | None = None  # answer every request with this API error code
    busy_first: int = 0  # answer the first N requests with "Search is currently too busy"
    # One entry per request: "<host> <action> <main parameter>".
    requests: list[str] = field(default_factory=list)

    def add(self, article: FakeArticle) -> None:
        self.articles[article.title] = article

    def replace_plot(self, title: str, plot: str) -> None:
        """Gives an article a new Plot section, as a new revision, like an edit would."""
        article = self.articles[title]
        lines = article.extract.split("\n")
        start = lines.index("== Plot ==") + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("== ")), len(lines))
        article.extract = "\n".join([*lines[:start], plot, "", *lines[end:]])
        article.revision_id += 1

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        main = next(
            (
                params[name]
                for name in ("srsearch", "ids", "gsrsearch", "titles", "oldid")
                if name in params
            ),
            "",
        )
        self.requests.append(f"{request.url.host} {params.get('action')} {main}")
        count = len(self.requests)

        if count <= self.rate_limit_first:
            headers = {}
            if self.rate_limit_retry_after is not None:
                headers["Retry-After"] = self.rate_limit_retry_after
            return httpx.Response(429, headers=headers, text="Too many requests")
        if self.fail_after_requests is not None and count > self.fail_after_requests:
            return httpx.Response(503, text="Service unavailable")
        if count <= self.busy_first:
            return _api_error("cirrussearch-too-busy-error", "Search is currently too busy.")
        if self.api_error is not None:
            return _api_error(self.api_error, "The fake was told to fail.")
        if params.get("format") != "json" or params.get("formatversion") != "2":
            return _api_error("badformat", "Ask for format=json and formatversion=2.")

        if request.url.host == "wikidata.test":
            return httpx.Response(200, json=self._wikidata(params))
        if request.url.host == "wikipedia.test":
            return httpx.Response(200, json=self._wikipedia(params))
        return httpx.Response(404, text="Unknown host")

    def _wikidata(self, params: httpx.QueryParams) -> Json:
        if params.get("action") == "query" and params.get("list") == "search":
            imdb_id = params["srsearch"].removeprefix("haswbstatement:P345=")
            return {"query": {"search": [{"title": q} for q in self.imdb_items.get(imdb_id, [])]}}
        if params.get("action") == "wbgetentities":
            entities: Json = {}
            for item_id in params["ids"].split("|"):
                title = self.sitelinks.get(item_id)
                sitelinks = {"enwiki": {"site": "enwiki", "title": title}} if title else {}
                entities[item_id] = {"type": "item", "id": item_id, "sitelinks": sitelinks}
            return {"entities": entities, "success": 1}
        return _error_body("unknown_action", "The fake Wikidata can't answer this.")

    def _wikipedia(self, params: httpx.QueryParams) -> Json:
        action = params.get("action")
        if action == "query" and params.get("generator") == "search":
            return self._search(params["gsrsearch"], int(params.get("gsrlimit", "10")))
        if action == "query" and "titles" in params:
            return self._query_title(params["titles"], params)
        if action == "parse":
            return self._parse(int(params["oldid"]), params.get("prop", ""), params.get("section"))
        return _error_body("unknown_action", "The fake Wikipedia can't answer this.")

    def _search(self, query: str, limit: int) -> Json:
        titles = self.search_results.get(query, [])[:limit]
        if not titles:
            return {"batchcomplete": True}  # the real API leaves out "query" when nothing matches
        pages = []
        for rank, title in enumerate(titles, start=1):
            article = self.articles[title]
            page: Json = {"pageid": article.page_id, "ns": 0, "title": title, "index": rank}
            if article.description is not None:
                page["description"] = article.description
            if article.is_disambiguation:
                page["pageprops"] = {"disambiguation": ""}
            pages.append(page)
        return {"batchcomplete": True, "query": {"pages": pages}}

    def _query_title(self, name: str, params: httpx.QueryParams) -> Json:
        query: Json = {}
        title = name
        if name in self.redirects:
            title, _, section = self.redirects[name].partition("#")
            redirect: Json = {"from": name, "to": title}
            if section:
                # The real API's shape for a redirect into a section (checked 2026-12-02).
                redirect["tofragment"] = section
            query["redirects"] = [redirect]
        article = self.articles.get(title)
        if article is None:
            query["pages"] = [{"ns": 0, "title": title, "missing": True}]
            return {"batchcomplete": True, "query": query}
        url = f"https://wikipedia.test/wiki/{title.replace(' ', '_')}"
        page: Json = {
            "pageid": article.page_id,
            "ns": 0,
            "title": title,
            "extract": article.extract,
            "revisions": [{"revid": article.revision_id, "parentid": article.revision_id - 1}],
            "fullurl": url,
            "canonicalurl": url,
        }
        if article.is_disambiguation:
            page["pageprops"] = {"disambiguation": ""}
        wants_image = "pageimages" in params.get("prop", "").split("|")
        if article.lead_image is not None and wants_image and params.get("pilicense") == "any":
            # The real API's shape (checked 2026-12-07); its default size is 50.
            size = int(params.get("pithumbsize", "50"))
            name = article.lead_image
            page["thumbnail"] = {
                "source": f"https://upload.wikimedia.test/thumb/{name}/{size}px-{name}",
                "width": size * 2 // 3,
                "height": size,
            }
            page["pageimage"] = name
        query["pages"] = [page]
        return {"batchcomplete": True, "query": query}

    def _parse(self, revision_id: int, prop: str, section: str | None) -> Json:
        article = next((a for a in self.articles.values() if a.revision_id == revision_id), None)
        if article is None:
            return _error_body("nosuchrevid", f"There is no revision with ID {revision_id}.")
        if prop == "sections":
            sections = []
            if article.episodes_html is not None:
                sections.append({"toclevel": 1, "level": "2", "line": "Episodes", "index": "1"})
            return {
                "parse": {"title": article.title, "pageid": article.page_id, "sections": sections}
            }
        if prop == "text" and section == "1" and article.episodes_html is not None:
            return {"parse": {"title": article.title, "text": article.episodes_html}}
        return _error_body("nosuchsection", f"There is no section {section}.")


def _error_body(code: str, info: str) -> Json:
    return {"error": {"code": code, "info": info}}


def _api_error(code: str, info: str) -> httpx.Response:
    # MediaWiki reports API errors with HTTP 200 and an "error" object in the body.
    return httpx.Response(200, json=_error_body(code, info))


def wiki_client_for(
    fake: FakeWikimedia, sleeps: list[float] | None = None, min_interval_s: float = 0.0
) -> WikimediaClient:
    """A real WikimediaClient wired to the fake. Waits are recorded in `sleeps` instead of
    slept, and the clock is frozen at 0.0, so tests run instantly."""
    recorded = sleeps if sleeps is not None else []
    return WikimediaClient(
        httpx.Client(transport=fake.transport()),
        wikidata_url=FAKE_WIKIDATA_URL,
        wikipedia_url=FAKE_WIKIPEDIA_URL,
        min_interval_s=min_interval_s,
        sleep=recorded.append,
        clock=lambda: 0.0,
    )


# --- Invented sample data, shared by the matching, store and run tests ------------------


def episode_table(*episodes: tuple[str, str]) -> str:
    """HTML shaped like Wikipedia's episode table: a title row, then a summary row."""
    rows = []
    for number, (title, summary) in enumerate(episodes, start=1):
        rows.append(
            f'<tr class="vevent"><th scope="row">{number}</th>'
            f'<td class="summary">"{title}"</td></tr>'
            f'<tr class="expand-child"><td class="description" colspan="3">'
            f'<div class="shortSummaryText">{summary}<sup class="reference">[{number}]</sup>'
            f"</div></td></tr>"
        )
    return f'<table class="wikitable wikiepisodetable"><tbody>{"".join(rows)}</tbody></table>'


COPPER_FALCON_EXTRACT = """Copper Falcon is an invented 2008 film about a pilot in a copper suit.

== Plot ==
Mira Vale crashes her plane in the copper hills and builds a flying suit from the wreck.
She returns to the city and finds her old rival selling copies of her designs.
In a chase over the harbour, Mira grounds the rival's drones and keeps the suit.

== Production ==
Filming took place in an invented field over three weeks.

== References ==
"""

COPPER_FALCON_RETURNS_EXTRACT = """Copper Falcon Returns is the invented 2010 sequel.

== Plot ==
A storm of copper dust covers the city, and Mira follows it to an abandoned mine.
"""

NIGHT_MARKET_FILM_EXTRACT = "Night Market is an invented 2012 film that Wikidata points to."

NIGHT_MARKET_HEIST_EXTRACT = """Night Market is an invented 2012 heist film.

== Synopsis ==
Four friends plan to rob a market that only opens at midnight.
"""

QUIET_TOWN_SERIES_EXTRACT = """Quiet Town is an invented television series.

== Premise ==
A former pilot moves to a small town where nothing ever happens, until it does.

== Episodes ==


== Production ==
Filmed on an invented back lot.
"""

QUIET_TOWN_SEASON_1_EXTRACT = """The first season of the invented series Quiet Town.

== Episodes ==


== Reception ==
Invented critics liked it.
"""


def sample_wiki() -> FakeWikimedia:
    """Invented Wikidata/Wikipedia answers for the sample titles (see `SAMPLE_TITLES`).

    - IMDb tt9000001 -> Q901 -> "Copper Falcon (2008 film)" (page 101).
    - Search "Copper Falcon Returns 2010 film" -> "Copper Falcon Returns" (page 102) first.
    - IMDb tt9000003 -> Q903 -> "Night Market (2012 film)" (103); the override names
      "Night Market (heist film)" (104) instead.
    - IMDb tt9000005 -> Q905 -> "Quiet Town (TV series)" (105), whose episode table has
      only overview rows; "Quiet Town season 1" (106) has two episode summaries; there is
      no "Quiet Town season 2".
    - Search "Untitled Falcon Film 2028 film" finds only the 2008 film.
    """
    fake = FakeWikimedia(
        imdb_items={"tt9000001": ["Q901"], "tt9000003": ["Q903"], "tt9000005": ["Q905"]},
        sitelinks={
            "Q901": "Copper Falcon (2008 film)",
            "Q903": "Night Market (2012 film)",
            "Q905": "Quiet Town (TV series)",
        },
        search_results={
            "Copper Falcon Returns 2010 film": [
                "Copper Falcon Returns",
                "Copper Falcon (2008 film)",
            ],
            "Untitled Falcon Film 2028 film": ["Copper Falcon (2008 film)"],
        },
    )
    for article in [
        FakeArticle(
            101,
            "Copper Falcon (2008 film)",
            1001,
            COPPER_FALCON_EXTRACT,
            "2008 film by Dana Example",
        ),
        FakeArticle(
            102,
            "Copper Falcon Returns",
            1002,
            COPPER_FALCON_RETURNS_EXTRACT,
            "2010 film by Dana Example",
        ),
        FakeArticle(
            103,
            "Night Market (2012 film)",
            1003,
            NIGHT_MARKET_FILM_EXTRACT,
            "2012 film by Dana Example",
        ),
        FakeArticle(
            104,
            "Night Market (heist film)",
            1004,
            NIGHT_MARKET_HEIST_EXTRACT,
            "2012 heist film by Dana Example",
        ),
        FakeArticle(
            105,
            "Quiet Town (TV series)",
            1005,
            QUIET_TOWN_SERIES_EXTRACT,
            "2021–2023 Example Studios television series",
            # An overview table: one row per season, no episode summaries.
            episodes_html='<table class="wikitable"><tr><td>1</td><td>6 episodes</td></tr></table>',
        ),
        FakeArticle(
            106,
            "Quiet Town season 1",
            1006,
            QUIET_TOWN_SEASON_1_EXTRACT,
            "Season of television series",
            episodes_html=episode_table(
                ("Paper Lanterns", "Mira returns to Quiet Town and finds the bridge gone."),
                ("Low Tide", "The mayor hides the flood maps."),
            ),
        ),
    ]:
        fake.add(article)
    return fake


# The titles `sample_wiki()` has answers for. The `id`s are the database ids the run tests
# seed them with.
COPPER_FALCON = TitleInfo(1, TitleKey(TitleKind.MOVIE, 1), "Copper Falcon", None, 2008, "tt9000001")
COPPER_FALCON_RETURNS = TitleInfo(
    2, TitleKey(TitleKind.MOVIE, 2), "Copper Falcon Returns", None, 2010, None
)
NIGHT_MARKET = TitleInfo(3, TitleKey(TitleKind.MOVIE, 3), "Night Market", None, 2012, "tt9000003")
UNTITLED_FALCON_FILM = TitleInfo(
    4, TitleKey(TitleKind.MOVIE, 4), "Untitled Falcon Film", None, 2028, None
)
QUIET_TOWN_S1 = TitleInfo(5, TitleKey(TitleKind.SHOW, 1), "Quiet Town", 1, 2021, "tt9000005")
QUIET_TOWN_S2 = TitleInfo(6, TitleKey(TitleKind.SHOW, 2), "Quiet Town", 2, 2023, "tt9000005")

SAMPLE_TITLES = [
    COPPER_FALCON,
    COPPER_FALCON_RETURNS,
    NIGHT_MARKET,
    UNTITLED_FALCON_FILM,
    QUIET_TOWN_S1,
    QUIET_TOWN_S2,
]

# Our own choice for "Night Market", which wins over what Wikidata says.
SAMPLE_OVERRIDES: dict[TitleKey, str | None] = {NIGHT_MARKET.key: "Night Market (heist film)"}


def seed_titles(session_factory: sessionmaker[Session], titles: Sequence[TitleInfo]) -> None:
    """Inserts `titles` as `titles` rows with their own ids (released on 1 June of their
    year), the way the MCUAPI import would have left them."""
    with session_factory.begin() as session:
        for info in titles:
            session.add(
                Title(
                    id=info.id,
                    kind=info.key.kind,
                    source_id=info.key.source_id,
                    title=info.name,
                    season=info.season,
                    release_date=date(info.year, 6, 1) if info.year is not None else None,
                    imdb_id=info.imdb_id,
                    continuity="MCU",
                    is_mcu=True,
                )
            )
