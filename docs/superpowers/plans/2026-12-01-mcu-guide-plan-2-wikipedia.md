# MCU Guide — Plan 2: Wikipedia text, chunks and embeddings

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A re-runnable `mcu-guide wiki` command that matches every title to an English Wikipedia article, stores the article's story text as chunks, and embeds the chunks with a local Ollama model into pgvector, so stage 3's `search_plots` tool has something to search.

**Architecture:**
- **Same shape as stage 1:** read the titles, then do all network work (match, fetch text, chunk), then write everything in one transaction. A failed fetch leaves the database untouched.
- **Embedding is a separate phase after that commit,** in small batches, each committed on its own. If Ollama is down, the text is already saved, and `mcu-guide embed` finishes the job later without asking Wikipedia again.
- **Pure functions do the text work** (split sections, parse episode tables, chunk, hash). An HTTP client talks to Wikidata and Wikipedia with a throttle and retries. A matcher applies the three-step matching order. A store module does the explicit SQL.

**Tech Stack:** Python 3.14 (uv), SQLAlchemy 2.0, Alembic, Postgres 18 + pgvector 0.8.7 (Homebrew), the `pgvector` Python package (0.5.x, typed, no numpy needed), PyYAML, httpx, Ollama 0.40 (Homebrew service), embedding model `nomic-embed-text:v1.5`.

**Spec:** `docs/superpowers/specs/2026-12-01-mcu-guide-design.md`. This plan covers design stage 2: §5 "Wikipedia / Wikidata", §7 steps 4–7, and §8 `wiki_chunks`. Plan 1 (`2026-12-01-mcu-guide-plan-1-data-import.md`) built stage 1, and this plan builds on its code and patterns.

## Global Constraints

- The owner doesn't write code; they learn by reviewing it.
  - Prefer explicit, readable code over clever code.
  - Use type hints everywhere: `make check` (ruff, mypy strict) must pass.
  - Add short comments only for a non-obvious "why", with a Swift comparison where it helps.
- **No commits** unless the owner asks. The owner's CLAUDE.md overrides the skill's "commit after each task". Work happens in the worktree branch `claude/stage-2-wikipedia-663a64`, and changes stay in the working tree. Don't push or open a PR.
- **Databases:** this worktree uses `mcu_guide_stage2` and `mcu_guide_stage2_test`, through a git-ignored `.env` in the worktree root. Never touch `mcu_guide` or `mcu_guide_test`, which stage 1 sessions use.
- **Never commit Wikipedia text.** It is CC BY-SA, and the UI credits it in a later stage. Test fixtures are small and invented: invent every article name, plot sentence and episode summary.
  - `backend/data/wikipedia_overrides.yaml` holds only our own title → article-name pairs.
- **No network and no Ollama in tests.** Use `httpx.MockTransport` fakes for Wikidata, Wikipedia and Ollama, and a fake embedder.
- **User-Agent:** the existing `HTTP_USER_AGENT` setting (default `mcu-guide-practice/0.1`). Never the owner's name or email.
- **Docker Desktop must not be used.** Ollama runs natively as a Homebrew service: `brew install ollama`, then `brew services start ollama`.
- **Wikimedia facts (checked 2026-12-01):**
  - **Wikidata:** `https://www.wikidata.org/w/api.php`.
    - `action=query&list=search&srsearch=haswbstatement:P345=<imdb_id>` returns item ids (`Q…`) as the search titles.
    - `action=wbgetentities&ids=Q1|Q2&props=sitelinks&sitefilter=enwiki` gives `entities[Q].sitelinks.enwiki.title`.
    - Tested: `tt0371746` → `Q192724` → "Iron Man (2008 film)".
  - **Wikipedia:** `https://en.wikipedia.org/w/api.php`.
    - `prop=extracts&explaintext=1&exsectionformat=wiki` marks sections `== H ==` and `=== H ===`. The lead comes first and has no heading.
    - **TextExtracts drops tables.** In every TV article checked (Loki season 1, Loki (TV series), WandaVision), `== Episodes ==` comes back with an empty body.
    - Episode summaries are in the parsed HTML (`action=parse&oldid=<rev>&prop=text&section=<n>`). The episode name is in `<td class="summary">` and the summary in `<td class="description">`. Footnotes are `<sup class="reference">`.
    - `action=query&generator=search&prop=description|pageprops&ppprop=disambiguation` returns hits with `index` (rank), a short `description` (for example "2008 film by Jon Favreau" or "Season of television series"), and a `disambiguation` page property.
    - Use `formatversion=2` everywhere. API errors come back as HTTP 200 with an `{"error": {"code", "info"}}` body.
- **MCUAPI data facts:**
  - TV seasons are titled by the series name ("Loki") with a `season` number.
  - Seasons of one show share the series' IMDb id (Loki seasons 1 and 2 are both `tt9140554`).
  - 33 of 60 seasons have no IMDb id: all of Netflix, ABC, Hulu and Freeform, plus a few newer ones.
  - The 3 movies without an IMDb id are untitled 2028 films.
- **Embedding model facts:**
  - **Tag and vector:** `nomic-embed-text:v1.5` is the same build as `:latest` (274 MB). It has 768 dimensions (`ollama show` reports `embedding length 768`) and a 2048-token context.
  - **Prefixes:** the model card requires a task prefix: `"search_document: "` on stored text and `"search_query: "` on questions.
  - **Endpoint:** Ollama's `POST /api/embed` takes `{"model", "input": [..], "truncate"}` and returns `{"embeddings": [[..], ..]}`.

## Review Focus

1. **The MCUAPI import runs again after the wiki step.** The owner re-runs `make import` weekly. Titles must keep their article link, and chunks their embeddings. Test: `test_mcuapi_reimport_keeps_wiki_link` (Task 1).
2. **Wikidata or Wikipedia fails partway through:** a 5xx after retries, on the third article. Articles, chunks and title links must stay exactly as before. Test: `test_failed_fetch_leaves_wiki_data_unchanged` (Task 8).
3. **Ollama isn't running, or the model isn't pulled.** The article text is still saved. The command exits 1 with a message that says how to fix it, and `mcu-guide embed` finishes later without asking Wikipedia again. Tests: `test_cli_wiki_keeps_text_when_ollama_is_down` and `test_cli_embed_finishes_after_ollama_returns` (Task 8).
4. **Search would accept the wrong article,** such as another year's film with the same name, a disambiguation page, or a character page. It must stay unmatched and be reported, never silently stored. Tests: `test_search_rejects_other_year_disambiguation_and_character_pages` and `test_search_two_hits_of_equal_rank_is_ambiguous` (Task 5).
5. **An override names an article that doesn't exist or was renamed** (or is a disambiguation page). The run continues, and the title is reported as unmatched with the reason. Test: `test_override_naming_missing_article_is_unmatched_with_reason` (Task 5).

## Decisions

These are the plan's own rulings, where the spec leaves the call to the builder or the brief asked for one.

- **Command shape: a separate `mcu-guide wiki` sub-command, plus `mcu-guide embed`.**
  - **Why separate:** the MCUAPI part takes about 104 s and doesn't need Wikipedia. The wiki part needs the titles first, plus Ollama. Adding an override then costs only a wiki run.
  - **Why `embed` exists:** it re-embeds without any Wikipedia traffic, for example after a model change, or when Ollama was down during `wiki`.
  - **Make targets:** `make wiki` and `make embed`. The first run is `make import wiki`.
- **Articles get their own table.**
  - **Tables:** `wiki_articles` holds one row per Wikipedia page (page id, title, URL, revision id). `titles.wiki_article_id` points to it. `wiki_chunks` belong to an article.
  - **Why:** seasons of one show may share an article (§7.4), and then the text and embeddings are stored once, not once per season.
  - **Matching method:** `titles.wiki_match` records how each title was matched (override, wikidata or search).
- **Cascades:**
  - **Deleting an article** deletes its chunks (`CASCADE`) and unlinks its titles (`SET NULL`).
  - **Deleting a title** never deletes an article, because another season may still use it. The next `wiki` run deletes articles no title points to.
  - **The stage 1 import** re-runs with title ids kept stable, and its `ON CONFLICT` update doesn't touch the two wiki columns, so links survive (Review Focus 1).
- **Matching order (§7.4), per title:**
  1. **Override file:** an article name, or `null` for "no article yet, skip it".
  2. **Wikidata:** search by IMDb id, then read the `enwiki` sitelink.
     - Several items with different articles count as no answer here.
     - **For a show season,** try "`<series name without its (…) qualifier>` season N" next. If that page exists, use it. Otherwise the seasons share the series article.
  3. **Wikipedia search,** accepted only when unambiguous (Task 5 defines that exactly).
- **Sections kept:** the lead (stored as "Introduction"), plus Plot, Premise, Synopsis and Episodes. Matching is case-insensitive, and subsection text is folded into its top-level section.
  - **Episodes:** the body comes from the episode table, because TextExtracts leaves it empty. One extra pair of requests per article that has the section, pinned to the extract's revision.
  - **Production and Reception are left out.** `search_plots` answers story questions. Production text is 3–5× longer than Plot (Iron Man: Plot is about 6 K of 42 K characters), so it would push plot chunks out of the top results for an 8B model. Production facts the agent needs (director, box office) come from MCUAPI. Stage 5's retrieval tuning can add them by editing one constant.
- **Chunks:**
  - **Size:** at most 1,200 characters (about 300 tokens, well inside the model's 2,048), packed from whole paragraphs.
  - **Splitting:** a paragraph that is too long splits at sentence ends, and a sentence that is too long splits at spaces.
  - **Overlap:** none, because paragraphs are natural boundaries. Size and overlap get tuned in stage 5.
  - **Embedded text:** `"<article title> — <section>\n\n<text>"`, so each vector knows its film and section.
  - **Hash:** the `content_hash` is the SHA-256 of exactly that string.
- **Re-embedding:**
  - **Unchanged text:** a chunk row lives as long as its hash. Re-running keeps the row, its id and its embedding.
  - **Changed text:** a new row with no embedding.
  - **Model change:** a row whose `embedding_model` differs from `EMBED_MODEL` is re-embedded.
- **Vector column:**
  - **Type:** `vector` without a fixed size, and no ANN index. Exact search over a few thousand rows takes milliseconds.
  - **Why no fixed size:** trying another embedding model (stage 5) then needs no migration.
  - **Cost:** every similarity query must filter on `embedding_model`, because vectors of different sizes can't be compared.
- **Embedding model:** `EMBED_MODEL=nomic-embed-text:v1.5`, the pinned tag rather than `latest`.
  - **Why pinned:** the stored model name then identifies the exact build. If `latest` later moves to another version, that counts as a model change.
  - **Size:** 274 MB, no question to the owner needed.
- **Ollama access:** plain httpx against `/api/embed`, behind a small `Embedder` protocol. This matches stage 1's client style and the MockTransport fakes, and needs no new dependency now. Stage 3 may add the `ollama` library for chat.
- **Wikimedia client:** a new `WikimediaClient` that copies `McuApiClient`'s throttle and retry pattern (about 30 lines) instead of refactoring stage 1. Stage 1 is still in review (PR #1), and a shared helper can be extracted after it merges.
  - **Throttle:** 0.2 s between request starts, serial requests only, following Wikimedia's API etiquette (serial requests, descriptive User-Agent).
- **Every run re-fetches every article,** about 400 polite requests and about 2–3 minutes. Skipping articles with unchanged revisions is a later optimisation.

---

## File structure

```
Makefile                                   # + wiki, embed targets (modify)
.env.example                               # + Wikimedia URLs, throttle, OLLAMA_BASE_URL, EMBED_MODEL (modify)
README.md                                  # + Ollama setup, `make wiki`, overrides, CC BY-SA note (modify)
backend/
  pyproject.toml                           # + pgvector, pyyaml; dev: types-pyyaml (modify)
  data/wikipedia_overrides.yaml            # our own title -> article-name pairs (committed)
  migrations/versions/0002_wikipedia.py    # vector extension, wiki_articles, wiki_chunks, titles columns
  src/mcu_guide/
    config.py                              # + 5 settings (modify)
    cli.py                                 # + `wiki` and `embed` sub-commands (modify)
    db/models.py                           # + WikiMatch, WikiArticle, WikiChunk, Title wiki columns (modify)
    importer/loader.py                     # comment only: TitleRecord no longer covers every column (modify)
    embeddings.py                          # Embedder protocol, OllamaEmbedder, EmbeddingError
    wiki/__init__.py
    wiki/sections.py                       # pure: extract -> sections; keep lead + story sections
    wiki/episodes.py                       # pure: episode-table HTML -> episode summaries
    wiki/chunks.py                         # pure: sections -> chunk drafts with content hashes
    wiki/wikimedia_client.py               # Wikidata + Wikipedia over HTTP: throttle, retry
    wiki/overrides.py                      # load backend/data/wikipedia_overrides.yaml
    wiki/matching.py                       # TitleInfo, match results, search rule, WikiMatcher
    wiki/store.py                          # explicit SQL for articles, chunks, links, embeddings
    wiki/run.py                            # run_wiki (match, fetch, write) and embed_pending_chunks
  tests/
    fakes/wikimedia.py                     # FakeWikimedia over MockTransport + invented sample
    fakes/embedder.py                      # FakeEmbedder (deterministic vectors)
    test_wiki_schema.py
    test_sections.py, test_episodes.py, test_chunks.py
    test_wikimedia_client.py
    test_overrides.py, test_matching.py
    test_embeddings.py
    test_wiki_store.py
    test_run_wiki.py
    test_config.py, test_cli.py, test_run_import.py   # (modify)
```

---

### Task 1: Settings, dependencies and the Wikipedia schema

**Files:**
- Create: `backend/migrations/versions/0002_wikipedia.py`, `backend/tests/test_wiki_schema.py`
- Modify: `backend/pyproject.toml` (+ `uv.lock`), `backend/src/mcu_guide/config.py`, `backend/src/mcu_guide/db/models.py`, `backend/src/mcu_guide/importer/loader.py` (comment on `upsert_titles` only), `backend/tests/test_config.py`, `backend/tests/test_run_import.py` (the exact `table_counts` dict gains `"wiki_articles": 0, "wiki_chunks": 0`), `.env.example`

**Interfaces:**
- Consumes: `Base`, `Title`, `TitleKind` (plan 1).
- Produces:
  - `Settings`, new fields:
    - `wikidata_api_url: str = "https://www.wikidata.org/w/api.php"`
    - `wikipedia_api_url: str = "https://en.wikipedia.org/w/api.php"`
    - `wikimedia_min_request_interval_s: float = 0.2`
    - `ollama_base_url: str = "http://localhost:11434"`
    - `embed_model: str = "nomic-embed-text:v1.5"`
  - `db.models`:
    - `class WikiMatch(StrEnum): OVERRIDE = "override"; WIKIDATA = "wikidata"; SEARCH = "search"`. It is a native enum `wiki_match`, stored by value, like `title_kind`.
    - `Title`, new columns:
      - `wiki_article_id: int | None`: FK to `wiki_articles.id`, `ON DELETE SET NULL`, indexed.
      - `wiki_match: WikiMatch | None`.
    - `WikiArticle` (`wiki_articles`):
      - `id`
      - `page_id: int` unique: Wikipedia's id, which survives renames.
      - `title: str`, `url: str`, `revision_id: int`
      - `fetched_at: datetime` (timezone-aware)
    - `WikiChunk` (`wiki_chunks`):
      - `id`
      - `article_id`: FK, `ON DELETE CASCADE`, indexed.
      - `position: int`: order in the article, from 0.
      - `section: str`, `text: str`
      - `content_hash: str`
      - `embedding: list[float] | None`: `pgvector.sqlalchemy.Vector()` with no dimension.
      - `embedding_model: str | None`
      - `UniqueConstraint("article_id", "content_hash")`
  - `pyproject.toml`: runtime deps `pgvector>=0.5`, `pyyaml>=6`; dev dep `types-pyyaml`.

- [ ] **Step 1: Add the dependencies.** In `backend/`, run `uv add pgvector pyyaml && uv add --dev types-pyyaml`.
  - **Expected:** `uv sync` succeeds, and `uv.lock` changes.

- [ ] **Step 2: Write the failing tests.**
  - **`tests/test_config.py`:** `test_wiki_and_ollama_settings_have_defaults`, which checks the five defaults above, and that `EMBED_MODEL=other-model` set with `monkeypatch.setenv` wins.
  - **`tests/test_wiki_schema.py`:**

```python
def test_wiki_tables_and_title_columns_exist(engine: Engine) -> None:
    inspector = inspect(engine)
    assert {"wiki_articles", "wiki_chunks"} <= set(inspector.get_table_names())
    assert {"wiki_article_id", "wiki_match"} <= {c["name"] for c in inspector.get_columns("titles")}

def test_embedding_round_trips_and_orders_by_cosine_distance(session_factory) -> None:
    # one article; chunks with embeddings [1,0,0], [0,1,0], [0.9,0.1,0]
    # select WikiChunk.text order by WikiChunk.embedding.cosine_distance([1, 0, 0])
    # -> the [1,0,0] chunk first, then [0.9,0.1,0], then [0,1,0]; embedding reads back as list[float]
    ...

def test_deleting_article_deletes_chunks_and_unlinks_titles(session_factory) -> None:
    # title linked to article with 2 chunks; delete the article
    # -> 0 chunks, title still exists with wiki_article_id None
    ...

def test_deleting_title_keeps_its_article(session_factory) -> None: ...

def test_mcuapi_reimport_keeps_wiki_link(session_factory) -> None:   # Review Focus 1
    run_import(session_factory, client_for(sample_dataset()), progress=noop)
    # link movie 1 to a new article (wiki_match=WIKIDATA) and give that article one embedded chunk
    run_import(session_factory, client_for(sample_dataset()), progress=noop)
    # -> movie 1 still has the same wiki_article_id and wiki_match; the chunk keeps its embedding
```

- [ ] **Step 3: Run them.** Run `cd backend && uv run pytest tests/test_wiki_schema.py tests/test_config.py -v`. Expected: FAIL (`WikiArticle` can't be imported; the new settings are missing).

- [ ] **Step 4: Implement the settings and models.**
  - **Settings and models:** add them as specified in the interfaces.
  - **`.env.example`:** document each new key.
    - Say that `EMBED_MODEL` is stored with every embedding, so changing it re-embeds everything.
    - Say that the model must be pulled with `ollama pull`.

- [ ] **Step 5: Write migration `0002`.**
  - **Generate it:** `uv run alembic revision --autogenerate -m "wikipedia"`. Rename the file to `0002_wikipedia.py` and set `revision = "0002"`, `down_revision = "0001"`.
  - **Then edit it by hand:**
    - **First line of `upgrade()`:** `op.execute("CREATE EXTENSION IF NOT EXISTS vector")`.
    - **Create the enum explicitly** before `add_column`, because Alembic's `add_column` doesn't create Postgres enum types: `sa.Enum(..., name="wiki_match").create(op.get_bind(), checkfirst=True)`.
    - **Import** `pgvector.sqlalchemy` for the `VECTOR()` column type.
    - **`downgrade()`:** drop the title columns and their FK and index, the two tables, the `wiki_match` type, and finally the `vector` extension.

- [ ] **Step 6: Run the tests and migrate the stage 2 database.** Run `uv run pytest -v && cd .. && make migrate`.
  - **Expected:** every test passes, including the stage 1 tests with the updated `table_counts`, and `mcu_guide_stage2` is at `0002`.
  - **Check:** `alembic downgrade 0001 && alembic upgrade head` also succeeds against the stage 2 database.

---

### Task 2: Sections and chunks (pure functions)

**Files:**
- Create: `backend/src/mcu_guide/wiki/__init__.py`, `backend/src/mcu_guide/wiki/sections.py`, `backend/src/mcu_guide/wiki/chunks.py`, `backend/tests/test_sections.py`, `backend/tests/test_chunks.py`

**Interfaces:**
- Produces in `wiki.sections`:
  - `@dataclass(frozen=True) class Section: name: str; text: str`
  - `LEAD_SECTION = "Introduction"`
  - `STORY_SECTIONS: tuple[str, ...] = ("Plot", "Premise", "Synopsis", "Episodes")`
  - `split_sections(extract: str) -> list[Section]`:
    - The lead comes first, named `LEAD_SECTION`, and only if it isn't empty.
    - After it come the top-level (`==`) sections in article order.
    - The body of any deeper subsection (`===`, `====`) is appended to its top-level section, and the subsection heading line is dropped.
    - Bodies are stripped.
  - `story_sections(sections: Sequence[Section]) -> list[Section]`: keeps `LEAD_SECTION` and the `STORY_SECTIONS` names, compared case-insensitively, in article order. Sections with empty text are kept, because the run fills Episodes from HTML.
- Produces in `wiki.chunks`:
  - `MAX_CHUNK_CHARS = 1200`
  - `@dataclass(frozen=True) class ChunkDraft: position: int; section: str; text: str; content_hash: str`
  - `embedding_input(article_title: str, section: str, text: str) -> str`: returns exactly `f"{article_title} — {section}\n\n{text}"`.
  - `content_hash(article_title: str, section: str, text: str) -> str`: the SHA-256 hex digest of `embedding_input(...)` encoded as UTF-8.
  - `chunk_article(article_title: str, sections: Sequence[Section], max_chars: int = MAX_CHUNK_CHARS) -> list[ChunkDraft]`:
    - **Paragraphs:** lines split on `\n`, stripped, with empty ones dropped.
    - **Packing:** whole paragraphs are packed into chunks of at most `max_chars`, joined with `\n`.
    - **Splitting:** a paragraph longer than `max_chars` splits at sentence ends (`(?<=[.!?])\s+`) and is packed by sentence. A sentence longer than `max_chars` splits at the last space before the limit.
    - **Section boundaries:** a chunk never crosses one.
    - **Empty sections:** they make no chunks.
    - **Duplicates:** a chunk with the same `content_hash` as an earlier one in the article is dropped.
    - **Numbering:** `position` counts the chunks that are kept, from 0.

- [ ] **Step 1: Write the failing tests,** using invented text built in the test (for example an extract for "Copper Falcon (2008 film)").

```python
def test_split_sections_puts_lead_first_as_introduction() -> None:
    sections = split_sections("Lead line one.\nLead line two.\n\n== Plot ==\nA plot.\n\n== References ==\n")
    assert [s.name for s in sections] == ["Introduction", "Plot", "References"]
    assert sections[0].text == "Lead line one.\nLead line two."

def test_split_sections_folds_subsections_into_their_section() -> None:
    # "== Production ==\n\n=== Filming ===\nShot in a field." -> one "Production" section containing "Shot in a field."
    ...

def test_story_sections_keeps_lead_and_story_sections_only() -> None:
    # Introduction, Plot, Cast, Production, Episodes, References -> Introduction, Plot, Episodes
    ...

def test_story_sections_matches_headings_case_insensitively() -> None:   # "== PLOT ==" is kept
    ...

def test_chunks_respect_max_chars_and_never_cross_sections() -> None:
    # Plot: 5 paragraphs of ~300 chars; Premise: 1 short paragraph; max_chars=700
    # -> every len(chunk.text) <= 700; no chunk mixes sections; positions are 0..n-1
    ...

def test_long_paragraph_splits_at_sentence_ends() -> None: ...
def test_overlong_sentence_splits_at_spaces() -> None: ...   # one 3000-char "word word word ..." sentence

def test_content_hash_covers_article_title_section_and_text() -> None:
    base = content_hash("Copper Falcon (2008 film)", "Plot", "A plot.")
    assert base == content_hash("Copper Falcon (2008 film)", "Plot", "A plot.")
    assert base != content_hash("Copper Falcon (2008 film)", "Premise", "A plot.")
    assert base != content_hash("Copper Falcon (2010 film)", "Plot", "A plot.")

def test_embedding_input_names_article_and_section() -> None:
    assert embedding_input("Copper Falcon (2008 film)", "Plot", "A plot.") == \
        "Copper Falcon (2008 film) — Plot\n\nA plot."

def test_duplicate_chunks_in_one_article_are_dropped() -> None: ...
def test_empty_sections_make_no_chunks() -> None: ...
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_sections.py tests/test_chunks.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `wiki/sections.py` and `wiki/chunks.py` as specified in the interfaces. Headings match `^(=+)\s*(.*?)\s*\1$` on a line of their own. Level 2 is `==`.

- [ ] **Step 4: Run them.** Same command. Expected: all PASS.

---

### Task 3: Episode summaries from the episode table HTML (pure)

**Files:**
- Create: `backend/src/mcu_guide/wiki/episodes.py`, `backend/tests/test_episodes.py`

**Interfaces:**
- Produces in `wiki.episodes`:
  - `@dataclass(frozen=True) class Episode: title: str; summary: str`
  - `parse_episode_summaries(html: str) -> list[Episode]`: a `html.parser.HTMLParser` subclass.
    - **Title:** the text inside a `<td>` whose class list contains `summary`, with surrounding quotes and spaces stripped.
    - **Summary:** the text inside a `<td>` whose class list contains `description`.
    - **Skipped:** text inside `<sup>` (footnote markers) and `<style>`.
    - **Whitespace:** collapsed to single spaces.
    - **Pairing:** each description pairs with the most recent summary title. A description without one gets title `""`.
    - **Empty descriptions** are dropped.
  - `episodes_text(episodes: Sequence[Episode]) -> str`: one paragraph per episode, `f'"{title}": {summary}'` (just the summary when the title is empty), joined with `\n`.

- [ ] **Step 1: Write the failing tests** in `tests/test_episodes.py`. The HTML is invented but copies the structure of Wikipedia's episode table: a `tr.vevent` row with a `td.summary` cell, then a `tr.expand-child` row with `td.description > div.shortSummaryText`, links, and a `<sup class="reference">` footnote.

```python
def test_parses_episode_titles_and_summaries() -> None:
    episodes = parse_episode_summaries(TWO_EPISODE_TABLE)
    assert episodes == [
        Episode("Paper Lanterns", "Mira returns to Quiet Town and finds the bridge gone."),
        Episode("Low Tide", "The mayor hides the flood maps."),
    ]

def test_footnote_markers_are_skipped() -> None:   # "...gone.<sup class="reference">[a]</sup>" -> no "[a]"
    ...

def test_html_without_episode_table_gives_no_episodes() -> None:
    assert parse_episode_summaries("<p>No table here.</p>") == []

def test_episodes_text_puts_one_episode_per_line() -> None:
    assert episodes_text([Episode("Low Tide", "A summary.")]) == '"Low Tide": A summary.'
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_episodes.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `wiki/episodes.py`.
  - **Tracking cells:** keep a `<td>` depth counter, so a capture ends at the matching `</td>`.
  - **Comments:** say that this is needed because TextExtracts removes tables, and that the HTML is read the way a SAX/`XMLParser` delegate reads XML in Swift.

- [ ] **Step 4: Run them.** Same command. Expected: all PASS.

---

### Task 4: Wikimedia HTTP client (Wikidata + Wikipedia)

**Files:**
- Create: `backend/src/mcu_guide/wiki/wikimedia_client.py`, `backend/tests/fakes/wikimedia.py`, `backend/tests/test_wikimedia_client.py`

**Interfaces:**
- Produces in `wiki.wikimedia_client`:
  - **Error:** `class WikimediaError(Exception)`
  - **Results:**
    - `@dataclass(frozen=True) class SearchHit: title: str; description: str | None; is_disambiguation: bool`
    - `@dataclass(frozen=True) class ArticleText: page_id: int; title: str; url: str; revision_id: int; extract: str; is_disambiguation: bool`
  - `class WikimediaClient`, constructed with `__init__(self, http: httpx.Client, wikidata_url: str, wikipedia_url: str, min_interval_s: float, max_attempts: int = 5, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic)`. Methods:
    - `get_json(self, url: str, params: Mapping[str, str | int]) -> dict[str, Any]`:
      - Adds `format=json&formatversion=2`.
      - Throttles and retries with the same rules as `McuApiClient`: on 429, wait `Retry-After` or `2 ** attempt`; on 5xx and transport errors, wait `2 ** attempt`; any other 4xx raises at once.
      - A body with an `"error"` key raises `WikimediaError` at once, naming the code and info.
    - `wikidata_items_with_imdb_id(self, imdb_id: str) -> list[str]`: the Q-ids from `list=search`, `srsearch=haswbstatement:P345=<imdb_id>`, `srlimit=5`.
    - `enwiki_titles(self, item_ids: Sequence[str]) -> list[str]`: the distinct `enwiki` sitelink titles, in item order. Returns `[]` for no ids, without a request.
    - `search(self, query: str, limit: int = 5) -> list[SearchHit]`: `generator=search` (namespace 0) with `prop=description|pageprops&ppprop=disambiguation`, sorted by `index`.
    - `article(self, title: str) -> ArticleText | None`:
      - Sends `prop=extracts|revisions|info|pageprops`, `explaintext=1`, `exsectionformat=wiki`, `rvprop=ids`, `inprop=url`, `ppprop=disambiguation` and `redirects=1`.
      - Returns `None` for a `missing` or `invalid` page.
      - `title` and `url` (`canonicalurl`) are the resolved page's, after redirects.
    - `episodes_html(self, revision_id: int) -> str | None`:
      - First requests `action=parse&oldid=<rev>&prop=sections`, and finds the first section with `toclevel == 1`, a numeric `index`, and a `line` that casefolds to `"episodes"`.
      - Then requests `action=parse&oldid=<rev>&prop=text&section=<index>`.
      - Returns `None` when there is no such section.
    - `close(self) -> None`
- Produces (test support, `tests/fakes/wikimedia.py`):
  - `@dataclass class FakeArticle`:
    - `page_id: int`, `title: str`, `revision_id: int`, `extract: str`
    - `description: str | None = None`, `is_disambiguation: bool = False`
    - `episodes_html: str | None = None`. When it is set, `prop=sections` lists `{"index": "1", "toclevel": 1, "line": "Episodes"}`.
  - `@dataclass class FakeWikimedia`:
    - **Data fields:**
      - `imdb_items: dict[str, list[str]]`
      - `sitelinks: dict[str, str]` (Q-id → enwiki title)
      - `articles: dict[str, FakeArticle]` (keyed by title)
      - `redirects: dict[str, str]`
      - `search_results: dict[str, list[str]]` (exact query → article titles in rank order; descriptions and disambiguation flags come from `articles`)
    - **Test controls:** `fail_after_requests: int | None = None`, `rate_limit_first: int = 0`, `api_error: str | None = None` (answer every request with that error code), `requests: list[str]` (one entry per request, formatted `"<host> <action> <the main param>"`).
    - **`transport(self) -> httpx.MockTransport`:** serves hosts `wikidata.test` and `wikipedia.test`.
  - `FAKE_WIKIDATA_URL = "https://wikidata.test/w/api.php"`, `FAKE_WIKIPEDIA_URL = "https://wikipedia.test/w/api.php"`
  - `wiki_client_for(fake: FakeWikimedia, sleeps: list[float] | None = None, min_interval_s: float = 0.0) -> WikimediaClient`: the same idea as `client_for` in plan 1, with a frozen clock and recorded sleeps.
  - `sample_wiki() -> FakeWikimedia`. Invented, and shared by Tasks 5, 7 and 8 (Task 5 adds the matching titles):
    - IMDb `tt9000001` → `Q901` → "Copper Falcon (2008 film)" (page 101, rev 1001). Lead, `== Plot ==` (3 paragraphs), `== Production ==`, `== References ==`. Description "2008 film by Dana Example".
    - Search `"Copper Falcon Returns 2010 film"` → ["Copper Falcon Returns", "Copper Falcon (2008 film)"]. "Copper Falcon Returns" is page 102, with description "2010 film by Dana Example".
    - IMDb `tt9000003` → `Q903` → "Night Market (2012 film)" (page 103), and an override target "Night Market (heist film)" (page 104).
    - IMDb `tt9000005` → `Q905` → "Quiet Town (TV series)" (page 105). Lead, `== Premise ==`, `== Episodes ==` (empty body), and episode HTML with only overview rows, so no summaries.
    - "Quiet Town season 1" (page 106): lead and an empty `== Episodes ==`, plus `episodes_html` with two invented episodes. There is no "Quiet Town season 2".
    - Search `"Untitled Falcon Film 2028 film"` → ["Copper Falcon (2008 film)"].

- [ ] **Step 1: Write the failing tests** in `tests/test_wikimedia_client.py`:

```python
def test_wikidata_items_with_imdb_id_uses_haswbstatement() -> None:
    assert client.wikidata_items_with_imdb_id("tt9000001") == ["Q901"]
    assert fake.requests[-1] == "wikidata.test query haswbstatement:P345=tt9000001"

def test_enwiki_titles_reads_sitelinks_and_skips_items_without_one() -> None: ...
def test_search_returns_hits_in_rank_order_with_description_and_disambiguation() -> None: ...

def test_article_follows_redirects_and_returns_revision_and_url() -> None:
    # fake.redirects["Copper Falcon"] = "Copper Falcon (2008 film)"
    a = client.article("Copper Falcon")
    assert (a.title, a.page_id, a.revision_id) == ("Copper Falcon (2008 film)", 101, 1001)
    assert a.url.endswith("/Copper_Falcon_(2008_film)")

def test_article_returns_none_when_missing() -> None: ...
def test_episodes_html_reads_the_episodes_section_of_that_revision() -> None: ...
def test_episodes_html_is_none_without_episodes_section() -> None: ...
def test_throttle_waits_between_requests() -> None: ...                    # min_interval_s=0.2 -> 0.2 in sleeps
def test_retries_after_429_using_retry_after_header() -> None: ...
def test_gives_up_after_max_attempts_on_5xx() -> None: ...                 # WikimediaError, 5 requests
def test_api_error_in_body_raises_immediately() -> None:
    fake.api_error = "badvalue"
    with pytest.raises(WikimediaError, match="badvalue"):
        client.search("anything")
    assert len(fake.requests) == 1
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_wikimedia_client.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement** the fake and `sample_wiki()` first, so that the failures come from the client. Then implement `WikimediaClient`.
  - **Throttle and retry:** follow `McuApiClient`'s loop, with a short comment saying why it's a copy for now (stage 1 is still in review).
  - **Canonical URL:** the fake builds `canonicalurl` as `https://wikipedia.test/wiki/<title with spaces as _>`.

- [ ] **Step 4: Run them.** Same command. Expected: all PASS.

---

### Task 5: Overrides and matching

**Files:**
- Create: `backend/data/wikipedia_overrides.yaml`, `backend/src/mcu_guide/wiki/overrides.py`, `backend/src/mcu_guide/wiki/matching.py`, `backend/tests/test_overrides.py`, `backend/tests/test_matching.py`
- Modify: `backend/tests/fakes/wikimedia.py` (add `SAMPLE_TITLES`)

**Interfaces:**
- Consumes: `WikimediaClient`, `SearchHit`, `ArticleText` (Task 4); `TitleKey`, `TitleKind` (plan 1); `WikiMatch` (Task 1).
- Produces in `wiki.overrides`:
  - `OVERRIDES_PATH: Path`, the absolute path of `backend/data/wikipedia_overrides.yaml`, built from `__file__`.
  - `load_overrides(path: Path) -> dict[TitleKey, str | None]`:
    - **Format:** the YAML is `{movie: {<id>: <article or null>}, show: {...}}`. Either kind may be missing or empty.
    - **Errors:** an unknown kind, a non-integer id, or an article that is neither a string nor null raises `ValueError` naming the problem.
- Produces in `wiki.matching`:
  - `@dataclass(frozen=True) class TitleInfo`: `id: int`, `key: TitleKey`, `name: str`, `season: int | None`, `year: int | None`, `imdb_id: str | None`.
    - `describe() -> str` gives `"movie 4 'Untitled Falcon Film' (2028)"`, or `"show 1 'Quiet Town' season 2 (2023)"`. A missing year shows as `(no date)`.
  - **Match results**, a union like a Swift enum with associated values:
    - `@dataclass(frozen=True) class Matched: method: WikiMatch; article: ArticleText`
    - `@dataclass(frozen=True) class Unmatched: reason: str`
    - `@dataclass(frozen=True) class SkippedByOverride: pass`
    - `MatchResult = Matched | Unmatched | SkippedByOverride`
  - `normalize_name(text: str) -> str`: the casefolded runs of `[0-9a-z]` joined by single spaces, so "She-Hulk: Attorney at Law" equals "She Hulk: Attorney at Law".
  - `search_query(title: TitleInfo) -> str`:
    - **Movie:** `f"{name} {year} film"`, or `f"{name} film"` without a year.
    - **Show:** `f"{name} season {season}"` when `season` ≥ 1, else `f"{name} TV series"`.
  - `pick_search_match(title: TitleInfo, hits: Sequence[SearchHit]) -> str | Unmatched`: the accepted page title, or why none was accepted. The rule is below.
  - `class WikiMatcher`, constructed with `__init__(self, client: WikimediaClient, overrides: Mapping[TitleKey, str | None])`, with a method `match(self, title: TitleInfo) -> MatchResult`.
    - **Caches:** it keeps two explicit dicts, articles by requested name and enwiki titles by IMDb id. Seasons share IMDb ids and articles, and each should be asked for once per run.
- `SAMPLE_TITLES: list[TitleInfo]` (ids 1–6, matching `sample_wiki()`):
  - movie 1 "Copper Falcon" 2008 `tt9000001`
  - movie 2 "Copper Falcon Returns" 2010 with no IMDb id
  - movie 3 "Night Market" 2012 `tt9000003`
  - movie 4 "Untitled Falcon Film" 2028 with no IMDb id
  - show 1 "Quiet Town" season 1 2021 `tt9000005`
  - show 2 "Quiet Town" season 2 2023 `tt9000005`
  - The overrides that go with them, `SAMPLE_OVERRIDES: dict[TitleKey, str | None] = {TitleKey(MOVIE, 3): "Night Market (heist film)"}`, are also in `tests/fakes/wikimedia.py`.

**What `match` does, in order:**
1. **Override:** if `title.key` is in the overrides:
   - **`None`:** `SkippedByOverride()`.
   - **Otherwise** fetch `client.article(name)`:
     - **Missing:** `Unmatched("override article '<name>' was not found on Wikipedia")`.
     - **A disambiguation page:** `Unmatched("override article '<name>' is a disambiguation page")`.
     - **Otherwise:** `Matched(OVERRIDE, article)`.
2. **Wikidata,** if `imdb_id` is set:
   - **Look up:** `enwiki_titles(wikidata_items_with_imdb_id(imdb_id))`.
   - **Exactly one title** that is an existing article and not a disambiguation page:
     - **A show with `season` ≥ 1:** fetch `f"{base} season {season}"`, where `base` is the article title with a trailing `" (…)"` removed. If it exists and isn't a disambiguation page, use it.
     - **The result:** `Matched(WIKIDATA, …)`.
   - **Anything else:** fall through to search.
3. **Search:** `pick_search_match(title, client.search(search_query(title)))`.
   - **A page title:** fetch it; `Matched(SEARCH, article)`. If the page is missing, `Unmatched`.
   - **Otherwise:** the `Unmatched` result as is.

**The search rule (`pick_search_match`).** It rejects disambiguation pages and ranks the rest. A hit's title splits into `base` and an optional trailing `(qualifier)`. `n`, `name` and `year` are the title's.

| Kind | Hit title (compared after `normalize_name`) | Rank |
|---|---|---|
| movie | `name (year film)` | 1 |
| movie | `name (film)` | 2 |
| movie | `name` | 3 |
| show | `name season n` | 1 |
| show | `name (year TV series)` or `name (year miniseries)` or `name (year TV special)` | 2 |
| show | `name (TV series)` or `name (miniseries)` or `name (TV special)` | 3 |
| show | `name` | 4 |

- **Description must fit the kind:**
  - **Movie:** contains "film".
  - **Show:** contains "series", "season", "television" or "special".
  - **Movie with a known year:** the year must appear in the qualifier or the description.
  - **No description:** the hit is rejected.
- **Picking:** the lowest rank that has any acceptable hit wins.
  - **Exactly one hit at that rank:** it is accepted.
  - **Two or more at that rank:** `Unmatched("search was ambiguous: 'A', 'B'")`.
  - **None at any rank:** `Unmatched("search found no acceptable article (top hits: 'A', 'B', 'C')")`, or `"search found nothing"` when there are no hits at all.

- [ ] **Step 1: Write the failing tests.**

`tests/test_overrides.py`:

```python
def test_load_overrides_reads_kinds_ids_and_nulls(tmp_path: Path) -> None:
    # "movie:\n  3: Night Market (heist film)\nshow:\n  9: null\n"
    assert load_overrides(path) == {TitleKey(TitleKind.MOVIE, 3): "Night Market (heist film)",
                                    TitleKey(TitleKind.SHOW, 9): None}

def test_load_overrides_rejects_unknown_kind(tmp_path: Path) -> None: ...      # "comic:" -> ValueError
def test_load_overrides_rejects_non_string_article(tmp_path: Path) -> None: ... # "movie: {3: 42}"
def test_empty_overrides_file_means_no_overrides(tmp_path: Path) -> None: ...
def test_committed_overrides_file_is_valid() -> None:
    load_overrides(OVERRIDES_PATH)   # doesn't raise
```

`tests/test_matching.py`, where pure rule tests build `SearchHit`s directly and matcher tests use `sample_wiki()`:

```python
def test_search_query_for_movie_and_show_season() -> None:
    assert search_query(COPPER_FALCON_RETURNS) == "Copper Falcon Returns 2010 film"
    assert search_query(QUIET_TOWN_S2) == "Quiet Town season 2"

def test_normalize_name_ignores_case_and_punctuation() -> None:
    assert normalize_name("She-Hulk: Attorney at Law") == normalize_name("She Hulk: Attorney At Law")

def test_search_prefers_year_qualified_film_over_bare_title() -> None: ...
def test_search_accepts_bare_title_when_description_is_a_film_of_that_year() -> None: ...
def test_search_prefers_season_article_for_a_show_season() -> None: ...

def test_search_rejects_other_year_disambiguation_and_character_pages() -> None:   # Review Focus 4
    hits = [SearchHit("Ghost Moth (2007 film)", "2007 film by Dana Example", False),
            SearchHit("Ghost Moth", "Topics referred to by the same term", True),
            SearchHit("Ghost Moth (film)", "2007 film by Dana Example", False),
            SearchHit("Ghost Moth", "Fictional character", False)]
    result = pick_search_match(GHOST_MOTH_2028, hits)
    assert isinstance(result, Unmatched) and "no acceptable article" in result.reason

def test_search_two_hits_of_equal_rank_is_ambiguous() -> None:   # Review Focus 4
    # show "Quiet Town" season 0: "Quiet Town (TV series)" and "Quiet Town (miniseries)", both rank 3
    ...

def test_override_wins_over_wikidata() -> None:
    result = matcher.match(NIGHT_MARKET)
    assert result == Matched(WikiMatch.OVERRIDE, <article "Night Market (heist film)">)

def test_null_override_skips_title_without_requests() -> None: ...

def test_override_naming_missing_article_is_unmatched_with_reason() -> None:   # Review Focus 5
    # overrides {MOVIE 3: "Night Market (renamed)"} -> Unmatched with "'Night Market (renamed)' was not found"
    ...

def test_wikidata_match_via_imdb_id() -> None: ...                      # movie 1 -> "Copper Falcon (2008 film)"
def test_wikidata_show_season_uses_season_article_when_it_exists() -> None: ...   # show 1 -> "Quiet Town season 1"
def test_wikidata_show_season_shares_series_article_otherwise() -> None: ...       # show 2 -> "Quiet Town (TV series)"
def test_wikidata_without_enwiki_sitelink_falls_back_to_search() -> None: ...
def test_search_match_for_title_without_imdb_id() -> None: ...          # movie 2 -> SEARCH "Copper Falcon Returns"
def test_unmatched_title_reason_lists_top_hits() -> None: ...           # movie 4

def test_seasons_sharing_an_imdb_id_ask_wikidata_once() -> None:
    matcher.match(QUIET_TOWN_S1); matcher.match(QUIET_TOWN_S2)
    assert len([r for r in fake.requests if "haswbstatement" in r]) == 1
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_overrides.py tests/test_matching.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement.**
  - **Committed `wikipedia_overrides.yaml`:** a header comment explaining the format and the `null` meaning, and that only article names go here. It starts with empty `movie: {}` and `show: {}`. The real run in Task 8 fills it.
  - **`wiki/overrides.py` and `wiki/matching.py`:** as specified above.

- [ ] **Step 4: Run them.** Same command. Expected: all PASS.

---

### Task 6: Ollama embedder

**Files:**
- Create: `backend/src/mcu_guide/embeddings.py`, `backend/tests/fakes/embedder.py`, `backend/tests/test_embeddings.py`

**Interfaces:**
- Produces in `mcu_guide.embeddings`. It sits at the top level because stage 3's `search_plots` embeds questions with the same model.
  - **Error:** `class EmbeddingError(Exception)`
  - **Protocol:** `class Embedder(Protocol)` with a property `model -> str` and `embed_documents(self, texts: Sequence[str]) -> list[list[float]]`. It is like a Swift protocol: anything with these members fits, without inheriting.
  - **Prefixes:**
    - `DOCUMENT_PREFIXES: dict[str, str] = {"nomic-embed-text": "search_document: "}`
    - `document_prefix(model: str) -> str` looks up the part of the model name before `:`, and returns `""` for unknown models.
  - `class OllamaEmbedder`, constructed with `__init__(self, http: httpx.Client, base_url: str, model: str)`:
    - **Request:** `embed_documents` sends `POST {base_url}/api/embed` with `{"model": model, "input": [prefix + text, ...], "truncate": False}`. With `truncate` set to false, an over-long chunk fails loudly instead of being cut silently.
    - **Ollama not reachable** (`httpx.ConnectError`): raises `EmbeddingError` that names the URL and says `brew services start ollama`.
    - **HTTP 404:** raises `EmbeddingError` that includes Ollama's `error` text and `ollama pull <model>`.
    - **Other non-2xx:** raises `EmbeddingError` with the status and error text.
    - **Wrong number of vectors:** raises `EmbeddingError`.
- Produces (test support, `tests/fakes/embedder.py`):
  - `@dataclass class FakeEmbedder`: `model: str = "fake-embed"`, `dimensions: int = 8`, `fail: bool = False`, and `calls: list[list[str]]`.
  - `embed_documents` returns deterministic unit vectors derived from SHA-256 of each text, or raises `EmbeddingError("Ollama is not reachable (fake)")` when `fail` is set.

- [ ] **Step 0: Install Ollama and pull the model.**
  - **Install:** `brew install ollama && brew services start ollama`, then `ollama pull nomic-embed-text:v1.5`. This was already done while planning, to confirm the tag and vector size.
  - **Verify:** `ollama show nomic-embed-text:v1.5` prints `embedding length 768`.

- [ ] **Step 1: Write the failing tests** in `tests/test_embeddings.py`, with `httpx.MockTransport` handlers defined in the test:

```python
def test_document_prefix_for_nomic_any_tag_and_unknown_model() -> None:
    assert document_prefix("nomic-embed-text:v1.5") == "search_document: "
    assert document_prefix("other-embed") == ""

def test_embed_documents_sends_model_prefixed_inputs_and_no_truncation() -> None:
    # handler records the JSON body and returns {"embeddings": [[0.1, 0.2], [0.3, 0.4]]}
    vectors = embedder.embed_documents(["A.", "B."])
    assert body == {"model": "nomic-embed-text:v1.5",
                    "input": ["search_document: A.", "search_document: B."], "truncate": False}
    assert vectors == [[0.1, 0.2], [0.3, 0.4]]

def test_unreachable_ollama_says_how_to_start_it() -> None: ...   # handler raises httpx.ConnectError
def test_missing_model_says_how_to_pull_it() -> None: ...         # 404 {"error": "model \"x\" not found"}
def test_wrong_number_of_vectors_raises() -> None: ...
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_embeddings.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `embeddings.py` and the fake.

- [ ] **Step 4: Run them, then try the real model once.** Run the same command, then a one-off check in `uv run python`: `OllamaEmbedder(httpx.Client(timeout=120), "http://localhost:11434", "nomic-embed-text:v1.5").embed_documents(["test"])`.
  - **Expected:** the tests PASS, and the real call returns one vector of length 768.

---

### Task 7: Store: explicit SQL for articles, chunks, links and embeddings

**Files:**
- Create: `backend/src/mcu_guide/wiki/store.py`, `backend/tests/test_wiki_store.py`

**Interfaces:**
- Consumes: the models (Task 1), `ArticleText` (Task 4), `ChunkDraft` (Task 2), `TitleInfo` (Task 5).
- Produces in `wiki.store`. Every function works inside a `Session` the caller owns and never commits, as in plan 1's loader.
  - **Reading titles:** `load_titles_for_matching(session: Session) -> list[TitleInfo]` returns every title ordered by kind, then `source_id`. `year` comes from `release_date`.
  - **Articles:** `upsert_articles(session, articles: Sequence[ArticleText], fetched_at: datetime) -> dict[int, int]` runs `INSERT … ON CONFLICT (page_id) DO UPDATE` on title, url, revision_id and fetched_at. It returns page_id → database id.
  - **Chunks:**
    - `@dataclass(frozen=True) class ChunkSync: kept: int; added: int; removed: int`
    - `sync_chunks(session, article_id: int, drafts: Sequence[ChunkDraft]) -> ChunkSync`:
      - **Kept:** rows whose `content_hash` is still in `drafts` keep their id and embedding, and get the new `position` (one UPDATE per row, as in plan 1).
      - **Added:** new hashes are inserted with no embedding.
      - **Removed:** rows whose hash is gone are deleted.
  - **Title links:**
    - `class TitleLink(NamedTuple): article_id: int; method: WikiMatch`
    - `link_titles(session, links: Mapping[int, TitleLink | None]) -> None`: for each title id, sets `wiki_article_id` and `wiki_match`, or clears both when the value is `None`.
  - **Orphans:** `delete_orphan_articles(session) -> int` deletes articles that no title points to (their chunks go too, by cascade) and returns how many.
  - **Embeddings:**
    - `@dataclass(frozen=True) class PendingChunk: id: int; article_title: str; section: str; text: str`
    - `chunks_needing_embedding(session, model: str, limit: int) -> list[PendingChunk]`: chunks whose `embedding` is null or whose `embedding_model` differs from `model`, ordered by id and joined to their article for the title.
    - `save_embeddings(session, model: str, vectors: Mapping[int, list[float]]) -> None`: sets `embedding` and `embedding_model`, one UPDATE per chunk.

- [ ] **Step 1: Write the failing tests** in `tests/test_wiki_store.py`. Titles are seeded with plain `Title(...)` rows, and articles are `ArticleText` values built in the test.

```python
def test_load_titles_for_matching_reads_year_season_and_imdb_id(session_factory) -> None: ...

def test_upsert_articles_twice_updates_title_and_revision_by_page_id(session_factory) -> None:
    # same page_id, new title/revision -> 1 row, new values, same id
    ...

def test_sync_chunks_keeps_unchanged_rows_with_their_id_and_embedding(session_factory) -> None:
    # sync 3 drafts; embed chunk ids; sync again with draft 1 changed and a new draft 0 inserted
    # -> ChunkSync(kept=2, added=2, removed=1); the 2 kept rows have their old ids and embeddings,
    #    positions follow the new order; the new rows have embedding None
    ...

def test_link_titles_sets_and_clears_links(session_factory) -> None: ...

def test_delete_orphan_articles_removes_unreferenced_articles_and_their_chunks(session_factory) -> None: ...

def test_chunks_needing_embedding_selects_missing_and_other_model(session_factory) -> None:
    # chunk A: no embedding; B: embedded with "fake-embed"; C: embedded with "old-model"
    assert [c.id for c in chunks_needing_embedding(s, "fake-embed", limit=10)] == [a_id, c_id]

def test_save_embeddings_sets_vector_and_model(session_factory) -> None: ...
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_wiki_store.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `wiki/store.py` with explicit `select()`, `insert()`, `update()` and `delete()` statements, like plan 1's loader.

- [ ] **Step 4: Run them.** Same command. Expected: all PASS.

---

### Task 8: Wiki run, report and CLI; first real run

**Files:**
- Create: `backend/src/mcu_guide/wiki/run.py`, `backend/tests/test_run_wiki.py`
- Modify: `backend/src/mcu_guide/cli.py`, `backend/tests/test_cli.py`, `backend/tests/fakes/wikimedia.py` (add `FakeWikimedia.extract_for`), `Makefile`, `README.md`, `backend/data/wikipedia_overrides.yaml` (after the real run)

**Interfaces:**
- Consumes: everything from Tasks 2–7, plus `make_engine`, `make_session_factory` and `get_settings` (plan 1).
- Produces in `wiki.run`:
  - `@dataclass class WikiReport`:
    - **Counts:** `titles`, `matched_by_override`, `matched_by_wikidata`, `matched_by_search`, `skipped_by_override`, `articles`, `chunks_kept`, `chunks_added`, `chunks_removed`
    - **Lists:** `unmatched: list[str]` (one `"<describe()>: <reason>"` line per title) and `warnings: list[str]`
    - **`duration_s: float`**
    - **`summary(self) -> str`:** lines `Titles: N`, `Matched: N (override A, Wikidata B, search C)`, `No article (override): N`, `Articles: N`, `Chunks: N (unchanged K, new A, removed R)`, `Duration: <s>s`. Then `Unmatched titles (N), add them to backend/data/wikipedia_overrides.yaml:` and `Warnings (N):`, each followed by `  - ` lines.
  - `run_wiki(session_factory: sessionmaker[Session], client: WikimediaClient, overrides: Mapping[TitleKey, str | None], progress: Callable[[str], None] = print) -> WikiReport`:
    - **Phase 1 (read):** `load_titles_for_matching` in a short read-only session. If there are no titles, return a report with `titles == 0` and do nothing else.
    - **Phase 2 (network, no database):**
      - **Match:** `WikiMatcher.match` for every title, with a progress line every 25 titles.
      - **Collect articles:** the distinct matched articles, by `page_id`.
      - **Sections:** for each article, `story_sections(split_sections(extract))`.
      - **Episodes:** if a section named Episodes is present, run `client.episodes_html(revision_id)`, then `parse_episode_summaries`, and replace that section's text with `episodes_text(...)`.
      - **Chunks:** `chunk_article(article.title, sections)`.
      - **Warnings:** an article with no chunks adds `"Article '<title>' has no lead or story text"`.
    - **Phase 3 (write):** one `session_factory.begin()` block runs `upsert_articles`, `sync_chunks` per article, then `link_titles` for every title (`None` for unmatched and skipped titles), then `delete_orphan_articles`.
    - **Errors:** a `WikimediaError` from phase 2 propagates, and nothing has been written.
  - `EMBED_BATCH_SIZE = 32`
  - `embed_pending_chunks(session_factory, embedder: Embedder, progress: Callable[[str], None] = print, batch_size: int = EMBED_BATCH_SIZE) -> int`:
    - **Loop:** `chunks_needing_embedding(model, batch_size)`, then `embedder.embed_documents([embedding_input(...) …])`, then `save_embeddings`, each batch in its own `begin()` block, until none are left. It reports progress after each batch.
    - **Returns** the number of chunks embedded.
    - **Errors:** an `EmbeddingError` propagates, and the batches before it stay saved.
- Produces in `cli.py`:
  - **Sub-command `wiki`:**
    - **No titles:** prints `"No titles in the database. Run \`make import\` first."` to stderr and returns 1.
    - **Otherwise:** runs `run_wiki` with `load_overrides(OVERRIDES_PATH)`, prints the summary, then runs `embed_pending_chunks` and prints `"Embedded N chunks with <model> in <s>s"`. Returns 0.
    - **`WikimediaError`:** prints `"Wikipedia step failed: <message>. The database was not changed."` to stderr and returns 1.
    - **`EmbeddingError`:** prints `"Embedding failed: <message>. The Wikipedia text was saved; run \`make embed\` when Ollama is running."` to stderr and returns 1.
  - **Sub-command `embed`:** only `embed_pending_chunks`. It prints the same line, or the same embedding error, and returns 0 or 1.
  - **Test seams:**
    - `build_wikimedia_client(settings: Settings) -> WikimediaClient` uses `httpx.Client(headers={"User-Agent": settings.http_user_agent}, timeout=30.0)`.
    - `build_embedder(settings: Settings) -> Embedder` is an `OllamaEmbedder` with `httpx.Client(timeout=120.0)`, because the first call loads the model.
    - `cli.OVERRIDES_PATH` (imported into `cli`) can be monkeypatched.
  - **Makefile:** `wiki` runs `uv run mcu-guide wiki`; `embed` runs `uv run mcu-guide embed`.

- [ ] **Step 1: Write the failing tests.** `tests/test_run_wiki.py` uses `sample_wiki()`, `SAMPLE_TITLES` seeded as `Title` rows, the sample overrides, and `FakeEmbedder`:

```python
def test_wiki_run_matches_fetches_chunks_and_links_titles(session_factory) -> None:
    report = run_wiki(session_factory, wiki_client_for(sample_wiki()), SAMPLE_OVERRIDES, progress=noop)
    assert (report.matched_by_override, report.matched_by_wikidata, report.matched_by_search) == (1, 3, 1)
    assert len(report.unmatched) == 1 and "Untitled Falcon Film" in report.unmatched[0]
    # movie 1 -> "Copper Falcon (2008 film)" via WIKIDATA; show 1 -> "Quiet Town season 1"
    # Production/References text from the sample extract appears in no chunk

def test_wiki_run_stores_episode_summaries_for_season_articles(session_factory) -> None:
    # chunks of "Quiet Town season 1" in section "Episodes" contain '"Paper Lanterns": Mira returns...'

def test_titles_sharing_an_article_store_it_once(session_factory) -> None:
    # remove "Quiet Town season 1" from the fake -> both seasons link to the same article id;
    # wiki_articles has exactly one "Quiet Town (TV series)" row and its chunks exist once

def test_failed_fetch_leaves_wiki_data_unchanged(session_factory) -> None:   # Review Focus 2
    run_wiki(... sample_wiki() ...); embed_pending_chunks(..., FakeEmbedder(), progress=noop)
    before = wiki_snapshot(session_factory)   # articles, chunk (id, hash, embedding model), title links
    broken = sample_wiki(); broken.extract_for("Copper Falcon (2008 film)", "A changed plot.")
    broken.fail_after_requests = 8
    with pytest.raises(WikimediaError):
        run_wiki(session_factory, wiki_client_for(broken), SAMPLE_OVERRIDES, progress=noop)
    assert wiki_snapshot(session_factory) == before

def test_rerun_with_one_changed_paragraph_reembeds_only_that_chunk(session_factory) -> None:
    # run + embed; change one Plot paragraph in the fake; run + embed again
    # -> second embed returns 1; report.chunks_added == 1 and chunks_removed == 1
    # an unchanged rerun -> embed returns 0

def test_model_change_reembeds_every_chunk(session_factory) -> None:
    # embed with FakeEmbedder("fake-embed"), then FakeEmbedder("other-embed") -> returns all chunk count

def test_embedding_failure_keeps_earlier_batches(session_factory) -> None:
    # an embedder that fails on its second call, batch_size=2 -> EmbeddingError; 2 chunks embedded, rest None

def test_title_removed_upstream_orphans_article_removed_next_run(session_factory) -> None:
    # delete movie 2's Title row (as stage 1 would); run again -> "Copper Falcon Returns" article and chunks gone
```

`wiki_snapshot(session_factory) -> dict[str, list[tuple[Any, ...]]]` and `noop` are small helpers in the test file. `FakeWikimedia` gets a `extract_for(title, plot_text)` helper that replaces an article's Plot section.

`tests/test_cli.py` (added; it reuses the stage 1 pattern of `DATABASE_URL` pointing at the test database):

```python
def test_cli_wiki_prints_report_embeds_and_returns_0(monkeypatch, capsys, session_factory) -> None:
    # seed SAMPLE_TITLES; patch build_wikimedia_client -> wiki_client_for(sample_wiki()),
    # build_embedder -> FakeEmbedder(), OVERRIDES_PATH -> tmp file with the sample override
    assert main(["wiki"]) == 0
    out = capsys.readouterr().out
    assert "Matched: 5 (override 1, Wikidata 3, search 1)" in out and "Embedded " in out

def test_cli_wiki_without_titles_returns_1(...) -> None: ...      # "Run `make import` first"
def test_cli_wiki_returns_1_when_wikimedia_fails(...) -> None: ...  # "The database was not changed"

def test_cli_wiki_keeps_text_when_ollama_is_down(...) -> None:   # Review Focus 3
    # build_embedder -> FakeEmbedder(fail=True): exit 1, stderr has "run `make embed`",
    # wiki_chunks rows exist with embedding None

def test_cli_embed_finishes_after_ollama_returns(...) -> None:   # Review Focus 3
    # after the test above's state: main(["embed"]) with a working FakeEmbedder -> 0;
    # no chunk has embedding None; the wikimedia fake received no requests
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_run_wiki.py tests/test_cli.py -v`. Expected: FAIL (module not found; the `wiki` command doesn't exist yet).

- [ ] **Step 3: Implement** `wiki/run.py`, the CLI sub-commands and the Makefile targets as specified in the interfaces.

- [ ] **Step 4: Run the whole suite and the checks.** Run `make check && make test`. Expected: everything passes.

- [ ] **Step 5: Update the README.**
  - **Prerequisites:** Ollama via Homebrew as a service, and `ollama pull nomic-embed-text:v1.5`.
  - **First run:** `make db-setup migrate import wiki`.
  - **What `wiki` and `embed` do,** and how long they take.
  - **How to read the unmatched list and add an override,** with `null` meaning "no article yet".
  - **That Wikipedia text is CC BY-SA** and lives only in the local database.

- [ ] **Step 6: First real run.** Run `make wiki` against `mcu_guide_stage2`, which `make migrate import` filled.
  - **Takes:** about 2–4 minutes of throttled Wikimedia requests, plus the first embedding of every chunk.
  - **Expected:** most titles matched. The unmatched list shows the titles that need overrides, probably the untitled 2028 films and some Netflix or ABC seasons.

- [ ] **Step 7: Check the matches, and add overrides.**
  - **Check the matches in psql:** list title, season, article, method, and the chunk count per article:

    ```sql
    select t.kind, t.title, t.season, a.title, t.wiki_match from titles t
    left join wiki_articles a on a.id = t.wiki_article_id order by t.kind, t.title, t.season;
    ```

  - **Look for wrong articles,** and for seasons that should have their own season article.
  - **Add overrides:** for every wrong or missing match, add an override, or `null` for a title with no article yet. Each gets a comment naming the title.
  - **Run `make wiki` again.** Expected: no unexplained unmatched titles.

- [ ] **Step 8: Check that it's idempotent and that the vectors work.**
  - **Re-run:** run `make wiki` once more. Expected: `Chunks: N (unchanged N, new 0, removed 0)` and `Embedded 0 chunks`.
  - **Smoke query:** in `uv run python`, embed one question with the `"search_query: "` prefix. Order chunks by cosine distance, filtered on `embedding_model`.
    - **Expected:** the top chunks come from the article the question is about. This isn't committed; it only previews stage 3's `search_plots`.

---

## Milestone checkpoint (end of plan 2)

- [ ] `make check && make test` pass. A real wiki run has happened twice, and the second one embedded nothing.
- [ ] **Stop and hand over to the owner** with a short reading guide:
  1. `wiki/matching.py` (the three-step order and the search rule)
  2. `wiki/sections.py` and `wiki/chunks.py` (which text is kept, and how it's cut)
  3. `wiki/episodes.py` (why the HTML is needed)
  4. `wiki/store.py` (how chunks keep their embeddings)
  5. `wiki/run.py` (phases, one transaction, then embedding in batches)
  6. `db/models.py` and `0002_wikipedia.py` (the new tables and cascades)

  Also include the real-run numbers, the unmatched list and what each warning means, the rulings above with what each costs if it's wrong, and the deferred minor findings.
- [ ] **No commit or PR** until the owner asks.
- [ ] **Next:** Plan 3 (agent core: tools, loop, terminal chat) is written after this milestone is reviewed.

---

## Execution notes (2026-12-01)

Where the built code differs from the plan above, and why. Each point has a test.

- **Wikimedia rate limits (new in 2026):** a User-Agent without contact information may send 10 requests a minute. A probe confirmed it: 10 answers, then HTTP 429.
  - **Pace:** `WIKIMEDIA_MIN_REQUEST_INTERVAL_S` defaults to 6.5 s, not 0.2 s, so a full `make wiki` run takes about 50 minutes.
  - **Faster option:** contact information in `HTTP_USER_AGENT` raises the limit to 200 a minute, and 0.35 s is then enough. That is the owner's choice, because the spec keeps personal details out of requests.
  - **429 without `Retry-After`:** the client waits at least 5 s, as Wikimedia's policy asks.
- **Busy-server API errors are retried.** A real run got `cirrussearch-too-busy-error` with HTTP 200. That code, `maxlag`, `ratelimited`, `readonly` and `internal_api_error_*` are retried after 5, 10, 20 and 40 s. Other API errors still fail at once.
- **Schema check:** every command (`import`, `wiki`, `embed`) first checks that the database is at the newest migration, and stops with "Run `make migrate` first" if it isn't. Without it, `make wiki` on a database still at 0001 would fail only after its whole network phase.
- **Progress:** one line per title (with its match) and one per article, instead of one line every 25 titles.
- **Search rule:** a show's search result whose description mentions "comic", "book", "novel" or "video game" is rejected, so a comic's page can't be stored as a show's article.
- **Smaller additions:**
  - `WikiReport.articles_removed`.
  - `Embedder.close()`.
  - Episodes prose from TextExtracts is kept, and the episode summaries are added after it.
  - `wiki_articles.revision_id` is a BigInteger.
  - The test helper is named `FakeWikimedia.replace_plot`.
- **Overrides after the first real run:** four `null` entries.
  - "Avengers: Secret Wars": its Wikidata link leads to a section of the Phase Six article.
  - The three untitled 2028 films.
