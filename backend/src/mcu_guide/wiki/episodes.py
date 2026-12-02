"""Reads episode summaries from the HTML of a Wikipedia "Episodes" section.

Why HTML: the plain text we use for everything else (TextExtracts) removes tables, and a
TV article's episode summaries live in a table. So for that one section the wiki run asks
Wikipedia for the rendered HTML, and this module picks the summaries out of it.

In that table each episode is two rows: one with the title in `<td class="summary">`,
then one with the summary in `<td class="description">`. Footnote markers such as "[a]"
are `<sup>` elements, and are skipped.

`HTMLParser` reads the HTML as a stream of events (a start tag, some text, an end tag),
much like an `XMLParserDelegate` in Swift. This is a pure function: no network.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from html.parser import HTMLParser

# Elements whose text is never part of a title or summary.
SKIPPED_ELEMENTS = ("sup", "style", "script")


@dataclass(frozen=True)
class Episode:
    title: str
    summary: str


def parse_episode_summaries(html: str) -> list[Episode]:
    parser = _EpisodeTableParser()
    parser.feed(html)
    parser.close()
    return parser.episodes


def episodes_text(episodes: Sequence[Episode]) -> str:
    """One line per episode, for example `"Low Tide": The mayor hides the flood maps.`"""
    return "\n".join(
        f'"{episode.title}": {episode.summary}' if episode.title else episode.summary
        for episode in episodes
    )


class _EpisodeTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)  # turn "&amp;" into "&" before handle_data
        self.episodes: list[Episode] = []
        # What the open cell holds: "title", "summary", or None when we're not in one.
        self._capturing: str | None = None
        self._td_depth = 0  # how many <td> elements are open right now
        self._capture_depth = 0  # the <td> depth of the cell being captured
        self._skip_depth = 0  # above 0 while inside a <sup>, <style> or <script>
        self._parts: list[str] = []
        self._title = ""  # the most recent episode title, waiting for its summary

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIPPED_ELEMENTS:
            self._skip_depth += 1
        elif tag == "td":
            self._td_depth += 1
            if self._capturing is None:
                classes = (dict(attrs).get("class") or "").split()
                if "summary" in classes:
                    self._start("title")
                elif "description" in classes:
                    self._start("summary")
        elif tag == "br" and self._capturing is not None:
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIPPED_ELEMENTS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag == "td":
            if self._capturing is not None and self._td_depth == self._capture_depth:
                self._finish()
            self._td_depth = max(0, self._td_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._capturing is not None and self._skip_depth == 0:
            self._parts.append(data)

    def _start(self, what: str) -> None:
        self._capturing = what
        self._capture_depth = self._td_depth
        self._parts = []

    def _finish(self) -> None:
        text = " ".join("".join(self._parts).split())  # collapse all whitespace
        if self._capturing == "title":
            self._title = text.strip('"').strip()
        elif text:
            self.episodes.append(Episode(self._title, text))
            self._title = ""
        else:
            self._title = ""  # an episode without a summary yet (for example "TBA")
        self._capturing = None
