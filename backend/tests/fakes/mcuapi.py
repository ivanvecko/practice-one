"""A fake MCUAPI that runs inside the test process, plus a small invented dataset.

`httpx.MockTransport` lets an `httpx.Client` talk to a Python function instead of the
network, a bit like a `URLProtocol` subclass registered on a `URLSession` in Swift. The
responses copy MCUAPI's shapes (paging, `_links.next`, the 400 for query parameters on
the per-title character lists); the titles, names and text are made up.
"""

import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from mcu_guide.importer.mcuapi_client import McuApiClient

FAKE_BASE_URL = "https://mcuapi.test/api/v1"

Item = dict[str, Any]


@dataclass
class FakeMcuApi:
    movies: list[Item] = field(default_factory=list)
    tvshows: list[Item] = field(default_factory=list)
    characters: list[Item] = field(default_factory=list)
    people: list[Item] = field(default_factory=list)
    post_credit_scenes: list[Item] = field(default_factory=list)
    timeline: list[Item] = field(default_factory=list)
    # Keyed like the URL: ("movie", 1) -> /characters/movie/1, ("tvshow", 1) -> /characters/tvshow/1
    characters_by_title: dict[tuple[str, int], list[Item]] = field(default_factory=dict)

    # Test controls
    fail_after_requests: int | None = None  # answer 500 to every request after this many
    rate_limit_first: int = 0  # answer 429 (Retry-After: 1) to the first N requests
    requests: list[str] = field(default_factory=list)  # paths of all requests, in order

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request.url.path)
        count = len(self.requests)
        if count <= self.rate_limit_first:
            return httpx.Response(
                429, headers={"Retry-After": "1"}, json={"detail": "Too many requests"}
            )
        if self.fail_after_requests is not None and count > self.fail_after_requests:
            return httpx.Response(500, json={"detail": "Internal server error"})

        path = request.url.path.removeprefix("/api/v1")
        lists = {
            "/movies": self.movies,
            "/tvshows": self.tvshows,
            "/characters": self.characters,
            "/people": self.people,
            "/post-credit-scenes": self.post_credit_scenes,
        }
        if path in lists:
            return _page(request, path, lists[path])
        if path == "/timeline":
            return httpx.Response(200, json=self.timeline)
        if match := re.fullmatch(r"/characters/(movie|tvshow)/(\d+)", path):
            if request.url.params:
                name = next(iter(request.url.params.keys()))
                return httpx.Response(400, json={"detail": f"Unsupported query parameter: {name}"})
            key = (match[1], int(match[2]))
            return httpx.Response(200, json=self.characters_by_title.get(key, []))
        return httpx.Response(404, json={"detail": "Not found"})


def _page(request: httpx.Request, path: str, items: list[Item]) -> httpx.Response:
    limit = min(int(request.url.params.get("limit", "10")), 100)
    page = int(request.url.params.get("page", "1"))
    start = (page - 1) * limit
    links: dict[str, Any] = {"self": {"href": str(request.url)}}
    if start + limit < len(items):
        links["next"] = {"href": f"{FAKE_BASE_URL}{path}?page={page + 1}&limit={limit}"}
    body = {
        "data": items[start : start + limit],
        "total": len(items),
        "page": page,
        "limit": limit,
        "_links": links,
    }
    return httpx.Response(200, json=body)


def client_for(
    fake: FakeMcuApi, sleeps: list[float] | None = None, min_interval_s: float = 0.0
) -> McuApiClient:
    """A real McuApiClient wired to the fake. Waits are recorded in `sleeps` instead of
    slept, and the clock is frozen at 0.0, so tests run instantly."""
    recorded = sleeps if sleeps is not None else []
    return McuApiClient(
        httpx.Client(transport=fake.transport()),
        base_url=FAKE_BASE_URL,
        min_interval_s=min_interval_s,
        sleep=recorded.append,
        clock=lambda: 0.0,
    )


# --- Record builders: complete MCUAPI-shaped items with invented values -----------------


def movie(source_id: int, **overrides: Any) -> Item:
    item: Item = {
        "id": source_id,
        "title": f"Test Movie {source_id}",
        "release_date": "2010-01-01",
        "box_office": "1000000",
        "duration": 120,
        "overview": "An invented overview.",
        "cover_url": None,
        "trailer_url": None,
        "directed_by": "Dana Example",
        "phase": 1,
        "saga": "Infinity Saga",
        "chronology": source_id,
        "post_credit_scenes": 0,
        "imdb_id": None,
        "studio": "Example Studios",
        "continuity": "MCU",
        "multiverse_designation": "Earth-616",
        "is_mcu": True,
        "type": "movie",
        "timeline_chronology_order": source_id,
        "updated_at": "2026-01-01T00:00:00.000Z",
    }
    return item | overrides


def show(source_id: int, **overrides: Any) -> Item:
    item: Item = {
        "id": source_id,
        "title": f"Test Show {source_id}",
        "release_date": "2021-01-01",
        "last_aired_date": "2021-02-01",
        "season": 1,
        "number_episodes": 6,
        "overview": "An invented overview.",
        "cover_url": None,
        "trailer_url": None,
        "directed_by": None,
        "phase": 4,
        "saga": "Multiverse Saga",
        "chronology": None,
        "post_credit_scenes": 0,
        "imdb_id": None,
        "updated_at": "2026-01-01T00:00:00.000Z",
        "studio": "Example Studios",
        "continuity": "MCU",
        "multiverse_designation": "Earth-616",
        "is_mcu": True,
        "type": "tvshow",
        "timeline_chronology_order": source_id,
    }
    return item | overrides


def character(source_id: int, name: str, played_by: str | None, **overrides: Any) -> Item:
    item: Item = {
        "id": source_id,
        "name": name,
        "alias": None,
        "description": "An invented character.",
        "image_url": None,
        "played_by": played_by,
        "continuity": "MCU",
        "multiverse_designation": "Earth-616",
        "variant_of": None,
        "first_appearance_movie_id": None,
        "first_appearance_tvshow_id": None,
        "created_at": "2026-01-01T00:00:00.000Z",
        "updated_at": "2026-01-01T00:00:00.000Z",
    }
    return item | overrides


def person(source_id: int, name: str) -> Item:
    return {
        "id": source_id,
        "name": name,
        "created_at": "2026-01-01T00:00:00.000Z",
        "updated_at": "2026-01-01T00:00:00.000Z",
    }


def in_title(item: Item, role_type: str, appeared_in: str) -> Item:
    """A character as listed by /characters/{movie|tvshow}/{id}: the full character
    plus how big the role is."""
    return item | {"role_type": role_type, "appeared_in": appeared_in}


def sample_dataset_with_many_people() -> FakeMcuApi:
    """The sample dataset plus 20 people who play no one. With 23 people, losing all of
    them is big enough to trip the import's mass-delete guard (the sample alone is too
    small for that)."""
    fake = sample_dataset()
    fake.people += [person(100 + n, f"Extra Actor {n}") for n in range(20)]
    return fake


def sample_dataset() -> FakeMcuApi:
    """A tiny MCU-like dataset shared by the loader and import tests.

    - Movies 1 and 2, and show 1 (the same source id as movie 1, on purpose).
    - Character 1 is recast ("Actor A, Actor B"); character 2 is a variant of character 1;
      character 3 is played by "Actor Z", who has no `people` record; character 4 is
      played by "Actor C".
    - One post-credit scene in movie 1 that teases movie 2.
    - One timeline branch ("MCU", "Earth-616") with all three titles.
    """
    mira = character(1, "Mira Vale", "Actor A, Actor B", first_appearance_movie_id=1)
    mira_variant = character(
        2, "Mira Vale", "Actor C", variant_of=1, first_appearance_tvshow_id=1, alias="Other Mira"
    )
    rival = character(3, "Old Rival", "Actor Z", first_appearance_movie_id=1)
    mayor = character(4, "Town Mayor", "Actor C", first_appearance_tvshow_id=1)
    return FakeMcuApi(
        movies=[
            movie(1, title="Copper Falcon", release_date="2008-05-02"),
            movie(2, title="Copper Falcon Returns", release_date="2010-05-07"),
        ],
        tvshows=[show(1, title="Quiet Town", release_date="2021-01-15")],
        characters=[mira, mira_variant, rival, mayor],
        people=[person(1, "Actor A"), person(2, "Actor B"), person(3, "Actor C")],
        post_credit_scenes=[
            {
                "id": 1,
                "movie_id": 1,
                "tvshow_id": None,
                "description": "A stranger waits in the hangar.",
                "teases_movie_id": 2,
                "teases_tvshow_id": None,
                "is_stinger": False,
                "created_at": "2026-01-01T00:00:00.000Z",
                "updated_at": "2026-01-01T00:00:00.000Z",
            }
        ],
        timeline=[
            {
                "continuity": "MCU",
                "multiverse_designation": "Earth-616",
                "entries": [
                    {"id": 1, "title": "Copper Falcon", "chronology_order": 1, "type": "movie"},
                    {"id": 1, "title": "Quiet Town", "chronology_order": 2, "type": "tvshow"},
                    {
                        "id": 2,
                        "title": "Copper Falcon Returns",
                        "chronology_order": 3,
                        "type": "movie",
                    },
                ],
            }
        ],
        characters_by_title={
            ("movie", 1): [
                in_title(mira, "main", "movie"),
                in_title(rival, "supporting", "movie"),
            ],
            ("movie", 2): [
                in_title(mira, "main", "movie"),
                in_title(mira_variant, "cameo", "movie"),
            ],
            ("tvshow", 1): [
                in_title(mira_variant, "main", "tvshow"),
                in_title(mayor, "supporting", "tvshow"),
            ],
        },
    )
