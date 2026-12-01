"""HTTP client for MCUAPI: paging, a request throttle, and retries.

MCUAPI allows 100 requests per minute per IP. The client keeps a minimum gap between
requests, and on errors that may go away (429 Too Many Requests, 5xx, network errors)
waits and tries again. Other 4xx errors mean our request is wrong, so it fails at once.

`sleep` and `clock` are passed in (dependency injection, like passing a `Clock` into a
Swift type) so tests can check the waits without actually waiting.
"""

import re
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from mcu_guide.db.models import TitleKind
from mcu_guide.importer.records import TitleKey

PAGE_SIZE = 100  # MCUAPI's maximum `limit`


class McuApiError(Exception):
    """MCUAPI could not give us what we asked for, even after retrying."""


class McuApiClient:
    def __init__(
        self,
        http: httpx.Client,
        base_url: str,
        min_interval_s: float,
        max_attempts: int = 5,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._min_interval_s = min_interval_s
        self._max_attempts = max_attempts
        self._sleep = sleep
        self._clock = clock
        self._last_request_started_at: float | None = None

    def get_json(self, url_or_path: str, params: Mapping[str, str | int] | None = None) -> Any:
        """One logical GET, with throttling and retries. Returns the parsed JSON body.

        A path ("/movies") is joined to the base URL. An absolute URL (from
        `_links.next`) is used as is.
        """
        url = url_or_path if "://" in url_or_path else f"{self._base_url}{url_or_path}"
        last_problem = ""
        for attempt in range(self._max_attempts):
            self._wait_for_turn()
            try:
                response = self._http.get(url, params=params)
            except httpx.TransportError as error:
                last_problem = f"{type(error).__name__}: {error}"
                wait_s = float(2**attempt)
            else:
                if response.is_success:
                    return response.json()
                last_problem = f"HTTP {response.status_code}: {_detail(response)}"
                if response.status_code == 429:
                    wait_s = _rate_limit_wait_s(response, attempt)
                elif response.status_code >= 500:
                    wait_s = float(2**attempt)
                else:
                    raise McuApiError(f"GET {url} failed with {last_problem}")

            is_last_attempt = attempt == self._max_attempts - 1
            if not is_last_attempt:
                self._sleep(wait_s)

        raise McuApiError(
            f"GET {url} failed after {self._max_attempts} attempts; last error: {last_problem}"
        )

    def list_all(self, path: str) -> list[dict[str, Any]]:
        """Every item of a paginated list such as "/movies", following `_links.next`.

        Raises McuApiError if the pages don't add up to the list's `total`, or repeat an
        item. The import deletes local rows that are missing from these lists, so an
        incomplete list must count as a failed fetch, never as "removed upstream".
        """
        first_page = self.get_json(path, params={"limit": PAGE_SIZE, "page": 1})
        page = first_page
        items: list[dict[str, Any]] = list(page["data"])
        while next_link := page.get("_links", {}).get("next"):
            page = self.get_json(next_link["href"])
            items.extend(page["data"])

        expected = first_page["total"]
        if len(items) != expected:
            raise McuApiError(f"GET {path} returned {len(items)} of {expected} items")
        ids = [item["id"] for item in items]
        if len(set(ids)) != len(ids):
            raise McuApiError(f"GET {path} returned some items more than once")
        return items

    def characters_in_title(self, key: TitleKey) -> list[dict[str, Any]]:
        """The characters in one movie or show season, each with its `role_type`.

        This endpoint returns a plain list and rejects any query parameter.
        """
        api_type = "movie" if key.kind is TitleKind.MOVIE else "tvshow"
        result: list[dict[str, Any]] = self.get_json(f"/characters/{api_type}/{key.source_id}")
        return result

    def timeline(self) -> list[dict[str, Any]]:
        """The in-story order, as branches of {continuity, multiverse_designation, entries}."""
        result: list[dict[str, Any]] = self.get_json("/timeline")
        return result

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
    """How long to wait after a 429: `Retry-After` if given, else the `reset=` part of
    the `RateLimit` header (for example "limit=100, remaining=0, reset=59"), else
    exponential backoff."""
    retry_after = response.headers.get("Retry-After", "")
    if retry_after.isdigit():
        return float(retry_after)
    if match := re.search(r"reset=(\d+)", response.headers.get("RateLimit", "")):
        return float(match[1])
    return float(2**attempt)


def _detail(response: httpx.Response) -> str:
    """MCUAPI explains errors in a JSON `detail` field; fall back to the raw text."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict) and "detail" in body:
        return str(body["detail"])
    return response.text[:200]
