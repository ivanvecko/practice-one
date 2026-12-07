"""HTTP client for Wikidata and English Wikipedia (the MediaWiki "action" API).

Wikidata tells us which Wikipedia article belongs to an IMDb id; Wikipedia gives the
search results, the article text and the episode tables.

Wikimedia asks API users to send one request at a time with a descriptive User-Agent, and
limits each client to a number of requests per minute, so this client keeps a minimum gap
between requests and retries the errors that may go away (429 Too Many Requests, 5xx,
network errors). Its throttle and retry loop copies
`McuApiClient`'s on purpose: stage 1 is still in review, and a shared helper can be pulled
out of the two once it has merged.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx

# Wikimedia asks clients to wait at least this long after a 429 without a Retry-After.
MIN_RATE_LIMIT_WAIT_S = 5.0

# API error codes that mean "the server is busy, try again later", not "your request is
# wrong". They come with HTTP 200, so they need their own check. A real run met the first
# one: "Search is currently too busy".
TRANSIENT_API_ERRORS = ("cirrussearch-too-busy-error", "maxlag", "ratelimited", "readonly")

# The size, in pixels, of the lead image Wikipedia makes for us: sharp enough for the list
# pages' 48x72 px covers on a high-density screen, and small to download.
LEAD_IMAGE_SIZE_PX = 200


class WikimediaError(Exception):
    """Wikidata or Wikipedia could not give us what we asked for, even after retrying."""


@dataclass(frozen=True)
class SearchHit:
    """One Wikipedia search result."""

    title: str
    # Wikipedia's short description, for example "2008 film by Jon Favreau".
    description: str | None
    is_disambiguation: bool  # a "may refer to" page that lists other articles


@dataclass(frozen=True)
class ArticleText:
    """An article's plain text, as of one revision."""

    page_id: int
    title: str  # after following redirects, so it may differ from the name we asked for
    url: str
    revision_id: int
    extract: str  # plain text; headings look like "== Plot ==" (see wiki/sections.py)
    is_disambiguation: bool
    # Set when the name we asked for only redirects to one section of this article, for
    # example "Avengers: Secret Wars" -> section "Avengers: Secret Wars (2027)" of
    # "Marvel Cinematic Universe: Phase Six". Such an article is about more than that name.
    redirect_section: str | None = None
    # A small copy of the article's lead image (for a film or series, usually its poster) on
    # Wikimedia's image server, or None if the article has none.
    lead_image_url: str | None = None


class WikimediaClient:
    def __init__(
        self,
        http: httpx.Client,
        wikidata_url: str,
        wikipedia_url: str,
        min_interval_s: float,
        max_attempts: int = 5,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._wikidata_url = wikidata_url
        self._wikipedia_url = wikipedia_url
        self._min_interval_s = min_interval_s
        self._max_attempts = max_attempts
        self._sleep = sleep
        self._clock = clock
        self._last_request_started_at: float | None = None

    def get_json(self, url: str, params: Mapping[str, str | int]) -> dict[str, Any]:
        """One logical API call, with throttling and retries. Returns the JSON body.

        Asks for `formatversion=2`, the modern JSON shape (lists instead of id-keyed maps,
        real booleans). MediaWiki reports a bad request with HTTP 200 and an `error` object
        in the body; that raises at once, because retrying wouldn't change the answer.
        """
        query = {**params, "format": "json", "formatversion": 2}
        last_problem = ""
        for attempt in range(self._max_attempts):
            self._wait_for_turn()
            try:
                response = self._http.get(url, params=query)
            except httpx.TransportError as error:
                last_problem = f"{type(error).__name__}: {error}"
                wait_s = float(2**attempt)
            else:
                if response.is_success:
                    body: dict[str, Any] = response.json()
                    if "error" not in body:
                        return body
                    code = body["error"].get("code", "?")
                    last_problem = f"API error {code}: {body['error'].get('info', '')}"
                    if not _is_transient(code):
                        raise WikimediaError(f"{url} answered with {last_problem}")
                    # A busy server: wait 5, 10, 20, 40 s, longer than for a 5xx.
                    wait_s = MIN_RATE_LIMIT_WAIT_S * 2**attempt
                elif response.status_code == 429:
                    last_problem = f"HTTP 429: {response.text[:200]}"
                    wait_s = _rate_limit_wait_s(response, attempt)
                elif response.status_code >= 500:
                    last_problem = f"HTTP {response.status_code}: {response.text[:200]}"
                    wait_s = float(2**attempt)
                else:
                    last_problem = f"HTTP {response.status_code}: {response.text[:200]}"
                    raise WikimediaError(f"GET {url} failed with {last_problem}")

            is_last_attempt = attempt == self._max_attempts - 1
            if not is_last_attempt:
                self._sleep(wait_s)

        raise WikimediaError(
            f"GET {url} failed after {self._max_attempts} attempts; last error: {last_problem}"
        )

    def wikidata_items_with_imdb_id(self, imdb_id: str) -> list[str]:
        """The Wikidata items (ids like "Q192724") whose IMDb id (property P345) is
        `imdb_id`. Usually one; none when Wikidata doesn't know the id."""
        body = self.get_json(
            self._wikidata_url,
            {
                "action": "query",
                "list": "search",
                "srsearch": f"haswbstatement:P345={imdb_id}",
                "srlimit": 5,
                "srnamespace": 0,
            },
        )
        return [hit["title"] for hit in body["query"]["search"]]

    def enwiki_titles(self, item_ids: Sequence[str]) -> list[str]:
        """The English Wikipedia article ("sitelink") of each item, without repeats.
        Items without an English article are skipped."""
        if not item_ids:
            return []
        body = self.get_json(
            self._wikidata_url,
            {
                "action": "wbgetentities",
                "ids": "|".join(item_ids),
                "props": "sitelinks",
                "sitefilter": "enwiki",
            },
        )
        titles: list[str] = []
        for item_id in item_ids:
            entity = body["entities"].get(item_id, {})
            title = entity.get("sitelinks", {}).get("enwiki", {}).get("title")
            if title is not None and title not in titles:
                titles.append(title)
        return titles

    def search(self, query: str, limit: int = 5) -> list[SearchHit]:
        """Wikipedia's top articles for `query`, best first, with short descriptions."""
        body = self.get_json(
            self._wikipedia_url,
            {
                "action": "query",
                "generator": "search",
                "gsrsearch": query,
                "gsrlimit": limit,
                "gsrnamespace": 0,  # articles only
                "prop": "description|pageprops",
                "ppprop": "disambiguation",
            },
        )
        # With no results the API leaves out "query" altogether.
        pages = body.get("query", {}).get("pages", [])
        return [
            SearchHit(
                title=page["title"],
                description=page.get("description"),
                is_disambiguation="disambiguation" in page.get("pageprops", {}),
            )
            # A generator returns pages in no particular order; "index" is the rank.
            for page in sorted(pages, key=lambda page: page["index"])
        ]

    def article(self, title: str) -> ArticleText | None:
        """An article's current plain text, following redirects. None if there is no
        article with that name."""
        body = self.get_json(
            self._wikipedia_url,
            {
                "action": "query",
                "titles": title,
                "prop": "extracts|revisions|info|pageprops|pageimages",
                "explaintext": 1,  # plain text instead of HTML
                "exsectionformat": "wiki",  # headings as "== Plot =="
                "rvprop": "ids",
                "inprop": "url",
                "ppprop": "disambiguation",
                "piprop": "thumbnail",
                "pithumbsize": LEAD_IMAGE_SIZE_PX,
                # Posters are non-free images (Wikipedia uses them under fair use), and the
                # lead image leaves those out unless we ask for any license.
                "pilicense": "any",
                "redirects": 1,
            },
        )
        page = body["query"]["pages"][0]
        if page.get("missing") or page.get("invalid"):
            return None
        # A redirect into a section is listed with that section's name as "tofragment".
        redirects = body["query"].get("redirects", [])
        return ArticleText(
            page_id=page["pageid"],
            title=page["title"],
            url=page["canonicalurl"],
            revision_id=page["revisions"][0]["revid"],
            extract=page.get("extract", ""),
            is_disambiguation="disambiguation" in page.get("pageprops", {}),
            redirect_section=redirects[-1].get("tofragment") if redirects else None,
            lead_image_url=page.get("thumbnail", {}).get("source"),
        )

    def episodes_html(self, revision_id: int) -> str | None:
        """The rendered HTML of the article's top-level "Episodes" section, or None if it
        has none. Pinned to `revision_id`, so it matches the plain text we already have.

        Two requests: the list of sections (to find the Episodes section's number), then
        that section's HTML.
        """
        sections = self.get_json(
            self._wikipedia_url,
            {"action": "parse", "oldid": revision_id, "prop": "sections"},
        )["parse"]["sections"]
        for section in sections:
            is_episodes = section["line"].strip().casefold() == "episodes"
            # A non-numeric index (like "T-1") is a section pulled in from another page.
            if section["toclevel"] == 1 and section["index"].isdigit() and is_episodes:
                parsed = self.get_json(
                    self._wikipedia_url,
                    {
                        "action": "parse",
                        "oldid": revision_id,
                        "prop": "text",
                        "section": section["index"],
                        "disablelimitreport": 1,
                        "disableeditsection": 1,
                    },
                )
                html: str = parsed["parse"]["text"]
                return html
        return None

    def close(self) -> None:
        """Closes the underlying HTTP connections."""
        self._http.close()

    def _wait_for_turn(self) -> None:
        """Keeps at least `min_interval_s` between the starts of two requests."""
        if self._last_request_started_at is not None:
            elapsed_s = self._clock() - self._last_request_started_at
            remaining_s = self._min_interval_s - elapsed_s
            if remaining_s > 0:
                self._sleep(remaining_s)
        self._last_request_started_at = self._clock()


def _rate_limit_wait_s(response: httpx.Response, attempt: int) -> float:
    """How long to wait after a 429: the `Retry-After` header if it has a number of
    seconds, else exponential backoff, but never less than 5 s, as Wikimedia's
    rate-limit policy asks."""
    retry_after = response.headers.get("Retry-After", "")
    if retry_after.isdigit():
        return float(retry_after)
    return max(MIN_RATE_LIMIT_WAIT_S, float(2**attempt))


def _is_transient(api_error_code: str) -> bool:
    """True for API errors that may go away if we wait. `internal_api_error_*` codes are
    unexpected server-side exceptions (for example a database timeout)."""
    return api_error_code in TRANSIENT_API_ERRORS or api_error_code.startswith(
        "internal_api_error_"
    )
