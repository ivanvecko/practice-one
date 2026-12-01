import httpx
import pytest

from mcu_guide.db.models import TitleKind
from mcu_guide.importer.mcuapi_client import McuApiClient, McuApiError
from mcu_guide.importer.records import TitleKey
from tests.fakes.mcuapi import FakeMcuApi, client_for, movie, sample_dataset


def test_list_all_follows_next_links_across_pages() -> None:
    fake = FakeMcuApi(movies=[movie(i) for i in range(1, 251)])  # 250 -> 3 pages of 100
    client = client_for(fake)
    assert [m["id"] for m in client.list_all("/movies")] == list(range(1, 251))
    assert len([p for p in fake.requests if p.startswith("/api/v1/movies")]) == 3


def test_list_all_rejects_a_list_shorter_than_its_total() -> None:
    # MCUAPI says there are 3 movies, but the "next" link is missing after 2. Accepting
    # this would make the import delete movie 3 locally.
    responses = [
        httpx.Response(
            200,
            json={"data": [movie(1), movie(2)], "total": 3, "page": 1, "limit": 100, "_links": {}},
        )
    ]
    with pytest.raises(McuApiError, match="2 of 3"):
        _client_with_responses(responses, []).list_all("/movies")


def test_list_all_rejects_items_repeated_across_pages() -> None:
    # The count adds up, but movie 2 came twice and movie 3 never came.
    next_link = {"next": {"href": "https://mcuapi.test/api/v1/movies?page=2&limit=2"}}
    responses = [
        httpx.Response(
            200,
            json={
                "data": [movie(1), movie(2)],
                "total": 3,
                "page": 1,
                "limit": 2,
                "_links": next_link,
            },
        ),
        httpx.Response(
            200, json={"data": [movie(2)], "total": 3, "page": 2, "limit": 2, "_links": {}}
        ),
    ]
    with pytest.raises(McuApiError, match="more than once"):
        _client_with_responses(responses, []).list_all("/movies")


def test_characters_in_title_uses_kind_path_without_query() -> None:
    fake = sample_dataset()
    client = client_for(fake)
    # The fake answers 400 to any query parameter here, like the real API.
    characters = client.characters_in_title(TitleKey(TitleKind.SHOW, 1))
    assert fake.requests[-1] == "/api/v1/characters/tvshow/1"
    assert {c["role_type"] for c in characters} == {"main", "supporting"}


def test_timeline_returns_branches() -> None:
    client = client_for(sample_dataset())
    branches = client.timeline()
    assert [(b["continuity"], len(b["entries"])) for b in branches] == [("MCU", 3)]


def test_throttle_waits_between_requests() -> None:
    sleeps: list[float] = []
    client = client_for(sample_dataset(), sleeps=sleeps, min_interval_s=0.7)
    client.get_json("/timeline")
    client.get_json("/timeline")
    # The fake clock never moves, so the second request must wait the full interval,
    # and the first must not wait at all.
    assert sleeps == [0.7]


def test_retries_after_429_using_retry_after_header() -> None:
    fake = sample_dataset()
    fake.rate_limit_first = 2
    sleeps: list[float] = []
    movies = client_for(fake, sleeps=sleeps).list_all("/movies")
    assert [m["id"] for m in movies] == [1, 2]
    assert sleeps.count(1.0) >= 2


def test_retries_after_429_using_rate_limit_reset_when_no_retry_after() -> None:
    responses = [
        httpx.Response(429, headers={"RateLimit": "limit=100, remaining=0, reset=7"}),
        httpx.Response(200, json={"ok": True}),
    ]
    sleeps: list[float] = []
    client = _client_with_responses(responses, sleeps)
    assert client.get_json("/stats") == {"ok": True}
    assert sleeps == [7.0]


def test_retries_transport_errors_with_backoff() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls <= 2:
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(200, json={"ok": True})

    sleeps: list[float] = []
    client = McuApiClient(
        httpx.Client(transport=httpx.MockTransport(handler)),
        base_url="https://mcuapi.test/api/v1",
        min_interval_s=0.0,
        sleep=sleeps.append,
        clock=lambda: 0.0,
    )
    assert client.get_json("/stats") == {"ok": True}
    assert sleeps == [1.0, 2.0]


def test_gives_up_after_max_attempts_on_5xx() -> None:
    fake = sample_dataset()
    fake.fail_after_requests = 0
    sleeps: list[float] = []
    with pytest.raises(McuApiError, match="500"):
        client_for(fake, sleeps=sleeps).list_all("/movies")
    assert len(fake.requests) == 5
    # Backs off 1, 2, 4, 8 seconds between the 5 attempts, and not after the last one.
    assert sleeps == [1.0, 2.0, 4.0, 8.0]


def test_non_retryable_4xx_raises_immediately_with_detail() -> None:
    fake = sample_dataset()
    with pytest.raises(McuApiError, match="Unsupported query parameter"):
        client_for(fake).get_json("/characters/movie/1", params={"limit": 100})
    assert len(fake.requests) == 1


def _client_with_responses(responses: list[httpx.Response], sleeps: list[float]) -> McuApiClient:
    """A client whose transport returns `responses` in order."""
    remaining = iter(responses)
    transport = httpx.MockTransport(lambda request: next(remaining))
    return McuApiClient(
        httpx.Client(transport=transport),
        base_url="https://mcuapi.test/api/v1",
        min_interval_s=0.0,
        sleep=sleeps.append,
        clock=lambda: 0.0,
    )
