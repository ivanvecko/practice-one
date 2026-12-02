"""Reading episode summaries from a Wikipedia episode table.

The HTML copies the structure Wikipedia renders for an episode table (checked on
2026-12-01): a row with the episode title in `td.summary`, then a row with the summary in
`td.description`. Every title, name and sentence here is invented.
"""

from mcu_guide.wiki.episodes import Episode, episodes_text, parse_episode_summaries

TWO_EPISODE_TABLE = """
<div class="mw-heading mw-heading2"><h2 id="Episodes">Episodes</h2></div>
<table class="wikitable plainrowheaders wikiepisodetable"><tbody>
<tr><th scope="col">No.</th><th scope="col">Title</th><th scope="col">Directed by</th></tr>
<tr class="vevent module-episode-list-row">
  <th scope="row" id="ep1">1</th>
  <td class="summary">"<a href="/wiki/Paper_Lanterns">Paper Lanterns</a>"</td>
  <td><a href="/wiki/Dana_Example">Dana Example</a></td>
</tr>
<tr class="expand-child"><td class="description" colspan="3">
<div class="shortSummaryText">
<a href="/wiki/Mira_Vale">Mira</a> returns to Quiet Town and finds the
bridge   gone.<sup id="cite_ref-1" class="reference"><a href="#cite_note-1">[a]</a></sup>
</div></td></tr>
<tr class="vevent module-episode-list-row">
  <th scope="row" id="ep2">2</th>
  <td class="summary">"Low Tide"<sup class="reference">[1]</sup></td>
  <td>Dana Example</td>
</tr>
<tr class="expand-child"><td class="description" colspan="3">
<div class="shortSummaryText">The mayor hides the <i>flood maps</i>.</div></td></tr>
</tbody></table>
<style>.mw-parser-output .reflist{margin-bottom:0.5em}</style>
"""


def test_parses_episode_titles_and_summaries() -> None:
    assert parse_episode_summaries(TWO_EPISODE_TABLE) == [
        Episode("Paper Lanterns", "Mira returns to Quiet Town and finds the bridge gone."),
        Episode("Low Tide", "The mayor hides the flood maps."),
    ]


def test_footnote_markers_are_skipped() -> None:
    summaries = " ".join(episode.summary for episode in parse_episode_summaries(TWO_EPISODE_TABLE))
    assert "[a]" not in summaries and "[1]" not in summaries


def test_description_without_a_title_gets_an_empty_title() -> None:
    html = '<table><tr><td class="description">Only a summary.</td></tr></table>'
    assert parse_episode_summaries(html) == [Episode("", "Only a summary.")]


def test_empty_descriptions_are_dropped() -> None:
    html = '<table><tr><td class="summary">"TBA"</td></tr><td class="description"> </td></table>'
    assert parse_episode_summaries(html) == []


def test_html_without_episode_table_gives_no_episodes() -> None:
    assert parse_episode_summaries("<p>No table here.</p>") == []


def test_episodes_text_puts_one_episode_per_line() -> None:
    episodes = [Episode("Low Tide", "A summary."), Episode("", "No title.")]
    assert episodes_text(episodes) == '"Low Tide": A summary.\nNo title.'
