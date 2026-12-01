# MCU Guide — Plan 1: Setup and MCUAPI import

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Python backend project, with a Postgres schema and a re-runnable `mcu-guide import` command, that copies every MCUAPI record and link into our own database.

**Architecture:**
- **Import shape:** the import first fetches everything from MCUAPI's live API, then writes it in a single database transaction. A failed fetch therefore leaves the database untouched.
- **Code layers:** pure parsing functions turn API JSON into typed records. A loader upserts those records with SQLAlchemy and deletes rows that no longer exist upstream. The HTTP client handles paging, throttling and retries.
- **Synchronous code:** everything is sync (no `async`), so it's easy to read.

**Tech Stack:**
- **Runtime:** Python 3.14 (uv)
- **Database:** SQLAlchemy 2.0 (typed `Mapped[...]` models), Alembic, psycopg 3, Postgres 18 (Homebrew)
- **HTTP:** httpx
- **Settings:** pydantic-settings
- **Testing and checks:** pytest, ruff, mypy (strict)

**Spec:** `docs/superpowers/specs/2026-12-01-mcu-guide-design.md`. This plan covers design stages 0–1. Wikipedia, the agent, the eval and the frontend each get their own plan later. Ollama and the Vite app are installed in the plans that first need them.

## Global Constraints

- The owner doesn't write code; they learn by reviewing it.
  - Prefer explicit, readable code over clever code.
  - Use type hints everywhere.
  - Add short comments only for a non-obvious "why", with a Swift comparison where it helps.
- **No commits** unless the owner asks (owner's CLAUDE.md overrides the skill's "commit after each task"). Work on a branch `stage-1-data-import`, created in Task 1. Changes stay in the working tree.
- **Never commit downloaded data or secrets.** Test fixtures are small, hand-written and fictional: invent overview and description text, never copy MCUAPI's.
- Don't use MCUAPI's MCP server or its `/search` endpoint.
- **MCUAPI facts:**
  - Base URL `https://mcuapi.up.railway.app/api/v1`.
  - Limit of 100 requests/min per IP. The `RateLimit` header looks like `limit=100, remaining=97, reset=59`. A `429` means too many requests.
  - List endpoints return `{"data": [...], "total", "page", "limit", "_links": {"next": {"href": absolute URL}}}`. `next` is missing on the last page. `limit` is at most 100.
  - `/characters/movie/{id}` and `/characters/tvshow/{id}` return a plain JSON list and reject any query parameter (HTTP 400). Each item adds `role_type` (`main`, `supporting` or `cameo`).
  - `/timeline` returns a list of branches `{continuity, multiverse_designation, entries: [{id, title, chronology_order, type}]}`. `type` is `"movie"` or `"tvshow"`.
  - Movie and TV-show IDs overlap. `box_office` is a string or null. `played_by` is comma-separated or null. `variant_of` is a character ID or null.
- **User-Agent:** generic, default `mcu-guide-practice/0.1`, overridable with `HTTP_USER_AGENT`. Never the owner's name or email.
- **Docker Desktop must not be used.** Postgres comes from Homebrew. CI uses GitHub's own runners.

## Review Focus

1. **MCUAPI fails partway through an import** (a network error or a 500 after some pages): the database must stay exactly as it was before. Test: `test_failed_fetch_leaves_database_unchanged` (Task 6).
2. **A record disappears upstream** (a title or character removed or renamed in MCUAPI): the next import removes it locally, together with its links. Test: `test_records_removed_upstream_are_deleted` (Task 6).
3. **Missing fields:** null `release_date`, `imdb_id`, `box_office`, `played_by`, `directed_by` or `phase` must import without errors. Test: `test_parse_title_allows_missing_optional_fields` (Task 3).
4. **An actor name in `played_by` that has no matching `people` record** (spelling differences, extra spaces): it's listed as a warning in the report, never a crash. Test: `test_unmatched_actor_names_become_warnings` (Task 5).
5. **A movie and a TV show with the same MCUAPI ID** must stay two separate titles, and their links must not mix. Test: `test_movie_and_show_with_same_source_id_are_separate` (Task 5).

---

## File structure

```
Makefile                                  # task runner: setup, migrate, import, test, check
.env.example                              # DATABASE_URL, TEST_DATABASE_URL, HTTP_USER_AGENT, ...
README.md                                 # how to run (modify)
.github/workflows/backend.yml             # CI: lint, types, tests with Postgres+pgvector
backend/
  pyproject.toml                          # deps, ruff, mypy, pytest config, `mcu-guide` script
  .python-version                         # 3.14
  alembic.ini
  migrations/env.py, script.py.mako
  migrations/versions/0001_initial_schema.py
  src/mcu_guide/
    __init__.py
    config.py                             # Settings (pydantic-settings), get_settings()
    db/__init__.py
    db/base.py                            # Base, make_engine, make_session_factory
    db/models.py                          # Title, Character, Person, CharacterActor, Appearance,
                                          #   PostCreditScene, TimelineEntry
    importer/__init__.py
    importer/records.py                   # pure: API JSON -> frozen dataclasses
    importer/mcuapi_client.py             # paging, throttle, retry
    importer/loader.py                    # upserts / replacements in one Session
    importer/run.py                       # fetch all -> write all; ImportReport
    cli.py                                # `mcu-guide import`
  tests/
    conftest.py                           # test DB migrated once; truncate per test
    fakes/__init__.py
    fakes/mcuapi.py                       # FakeMcuApi over httpx.MockTransport + sample dataset
    test_config.py
    test_schema.py
    test_records.py
    test_mcuapi_client.py
    test_loader.py
    test_run_import.py
    test_cli.py
```

---

### Task 1: Local Postgres, backend project, settings, CI

**Files:**
- Create: `Makefile`, `.env.example`, `.github/workflows/backend.yml`, `backend/pyproject.toml`, `backend/.python-version`, `backend/src/mcu_guide/__init__.py`, `backend/src/mcu_guide/config.py`, `backend/tests/test_config.py`
- Modify: `README.md`

**Interfaces:**
- Produces:
  - `mcu_guide.config.Settings`, with fields:
    - `database_url: str = "postgresql+psycopg://localhost/mcu_guide"`
    - `test_database_url: str = "postgresql+psycopg://localhost/mcu_guide_test"`
    - `mcuapi_base_url: str = "https://mcuapi.up.railway.app/api/v1"`
    - `http_user_agent: str = "mcu-guide-practice/0.1"`
    - `mcuapi_min_request_interval_s: float = 0.7`, which is about 85 requests/min, under the limit of 100
  - `Settings` reads the repo-root `.env` (path built from `__file__`, not the working directory) and environment variables.
  - `mcu_guide.config.get_settings() -> Settings`: returns a fresh `Settings()` on every call. No caching, so tests can change environment variables.
  - Makefile targets: `db-setup`, `migrate`, `import`, `test`, `check`, `fmt`.

- [ ] **Step 1: Create the branch and install Postgres.** Run `git switch -c stage-1-data-import`, then `brew install postgresql@18 pgvector` and `brew services start postgresql@18`.
  - **Verify:** `psql postgres -c "select version()"` prints PostgreSQL 18.x.
  - **If pgvector's bottle doesn't support 18:** use `postgresql@17` and note it in the README.

- [ ] **Step 2: Create the uv project.** In `backend/`, run `uv init --package --name mcu-guide` (src layout, package `mcu_guide`) and `uv python pin 3.14`.
  - **Runtime deps:** `sqlalchemy>=2.0`, `psycopg[binary]>=3.2`, `alembic`, `httpx`, `pydantic-settings`.
  - **Dev deps:** `pytest`, `ruff`, `mypy`.
  - **Script entry:** `mcu-guide = "mcu_guide.cli:main"`.
  - **Tool config:** ruff `line-length = 100`, rules `E,F,I,UP,B,SIM`; mypy `strict = true`; pytest `testpaths = ["tests"]`.
  - **Verify:** `uv sync` succeeds.
  - **If a dependency has no 3.14 wheel:** pin 3.13 and say why in the README.

- [ ] **Step 3: Write the failing test** `tests/test_config.py::test_env_overrides_defaults`:

```python
def test_env_overrides_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/other")
    monkeypatch.setenv("HTTP_USER_AGENT", "custom-agent/1.0")
    settings = Settings()
    assert settings.database_url == "postgresql+psycopg://localhost/other"
    assert settings.http_user_agent == "custom-agent/1.0"
    assert settings.mcuapi_base_url == "https://mcuapi.up.railway.app/api/v1"
```

- [ ] **Step 4: Run it.** Run `cd backend && uv run pytest tests/test_config.py -v`. Expected: FAIL (ImportError, `mcu_guide.config` not found).

- [ ] **Step 5: Implement** `Settings` and `get_settings()` in `backend/src/mcu_guide/config.py`, with the fields above.

- [ ] **Step 6: Run it.** Same command. Expected: PASS.

- [ ] **Step 7: Write the support files.**
  - **`.env.example`:** every Settings field, with defaults and comments.
  - **`Makefile`:**
    - `db-setup` runs `createdb mcu_guide` and `createdb mcu_guide_test`, tolerating "already exists".
    - `migrate` runs `alembic upgrade head` in `backend/`.
    - `import` runs `uv run mcu-guide import`.
    - `test` runs `uv run pytest`.
    - `check` runs `ruff check`, `ruff format --check` and `mypy src tests`.
    - `fmt` runs `ruff format` and `ruff check --fix`.
  - **`README.md`:** prerequisites (Homebrew Postgres, uv), first-run steps (`cp .env.example .env`, `make db-setup migrate import`), how to run tests, and a note that downloaded data never goes into git.

- [ ] **Step 8: Write the CI workflow.** `.github/workflows/backend.yml` runs on push and pull_request:
  - **Postgres:** a service container `pgvector/pgvector:pg18` with `POSTGRES_PASSWORD`, a health-check, and port 5432 mapped. Set `TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/mcu_guide_test`, and create that database in a step.
  - **Steps:** checkout, the current major version of `astral-sh/setup-uv`, `uv sync --locked`, then `make check` and `make test`.

- [ ] **Step 9: Verify.** Run `make check && make test`. Expected: both pass. CI is first checked when the owner pushes.

---

### Task 2: Database schema and first migration

**Files:**
- Create: `backend/src/mcu_guide/db/__init__.py`, `backend/src/mcu_guide/db/base.py`, `backend/src/mcu_guide/db/models.py`, `backend/alembic.ini`, `backend/migrations/env.py`, `backend/migrations/script.py.mako`, `backend/migrations/versions/0001_initial_schema.py`, `backend/tests/conftest.py`, `backend/tests/test_schema.py`

**Interfaces:**
- Consumes: `get_settings()` (Task 1).
- Produces: shared setup
  - `db.base`:
    - `class Base(DeclarativeBase)`
    - `make_engine(url: str) -> Engine`
    - `make_session_factory(engine: Engine) -> sessionmaker[Session]`
  - `db.models`:
    - `class TitleKind(StrEnum): MOVIE = "movie"; SHOW = "show"`, stored as a native Postgres enum `title_kind`, using the values.
- Produces: the tables. All IDs are integer primary keys `id`, and `source_id` is the MCUAPI ID.
  - `Title` (`titles`):
    - **Identity:** `kind`, `source_id`, `title`
    - **Dates and size:** `release_date: date|None`, `last_aired_date: date|None`, `season: int|None`, `number_episodes: int|None`, `duration_minutes: int|None`, `box_office_usd: int|None` (BigInteger)
    - **Grouping:** `phase: int|None`, `saga: str|None`, `continuity: str`, `is_mcu: bool`, `multiverse_designation: str|None`
    - **Details:** `studio: str|None`, `directed_by: str|None`, `overview: str|None`, `cover_url: str|None`, `trailer_url: str|None`, `imdb_id: str|None`
    - **Ordering:** `chronology: int|None`, `timeline_order: int|None`
    - **Bookkeeping:** `source_updated_at: datetime|None`
    - **Constraints:** `UniqueConstraint("kind", "source_id")`; index on `release_date`.
  - `Character` (`characters`):
    - `source_id` unique, `name`, `alias|None`, `description|None`, `image_url|None`
    - `continuity: str`, `is_mcu: bool`, `multiverse_designation|None`
    - `variant_of_id` FK `characters.id`, ON DELETE SET NULL, nullable
    - `first_appearance_title_id` FK `titles.id`, ON DELETE SET NULL, nullable
    - `played_by_raw: str|None`
  - `Person` (`people`): `source_id` unique, `name`, with an index on `name`.
  - `CharacterActor` (`character_actors`): `character_id` and `person_id`, both FKs with ON DELETE CASCADE, composite primary key.
  - `Appearance` (`appearances`): `character_id` and `title_id`, both FKs with ON DELETE CASCADE, composite primary key, plus `role_type: str|None`.
  - `PostCreditScene` (`post_credit_scenes`): `source_id` unique, `title_id` FK (CASCADE), `description: str`, `is_stinger: bool`, `teases_title_id` FK (SET NULL, nullable).
  - `TimelineEntry` (`timeline_entries`): `continuity: str`, `multiverse_designation: str|None`, `title_id` FK (CASCADE), `chronology_order: int`, with an index on (`continuity`, `chronology_order`).
- No `relationship()` attributes yet. Later plans add them with `lazy="raise"` when queries need them.
- Test fixtures in `tests/conftest.py`:
  - `engine`, session-scoped: migrates the `TEST_DATABASE_URL` database with `alembic downgrade base` then `alembic upgrade head`, via `alembic.command` and a Config whose `sqlalchemy.url` is overridden.
  - `session_factory`, function-scoped: runs `TRUNCATE ... RESTART IDENTITY CASCADE` on all tables before each test, then yields `make_session_factory(engine)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_schema.py`:

```python
def test_all_tables_exist(engine: Engine) -> None:
    names = set(inspect(engine).get_table_names())
    assert {"titles", "characters", "people", "character_actors", "appearances",
            "post_credit_scenes", "timeline_entries"} <= names

def test_same_source_id_allowed_for_movie_and_show(session_factory: sessionmaker[Session]) -> None:
    with session_factory.begin() as s:
        s.add_all([Title(kind=TitleKind.MOVIE, source_id=1, title="A", continuity="MCU", is_mcu=True),
                   Title(kind=TitleKind.SHOW, source_id=1, title="B", continuity="MCU", is_mcu=True)])
    with session_factory() as s:
        assert s.scalar(select(func.count()).select_from(Title)) == 2

def test_duplicate_kind_and_source_id_rejected(session_factory: sessionmaker[Session]) -> None:
    # two MOVIE rows with source_id=1 -> IntegrityError on commit
    ...

def test_deleting_title_cascades_to_appearances(session_factory: sessionmaker[Session]) -> None:
    # title + character + appearance; delete title; appearances count == 0, character still exists
    ...
```

- [ ] **Step 2: Run them.** Run `cd backend && uv run pytest tests/test_schema.py -v`. Expected: FAIL (`mcu_guide.db` not found).

- [ ] **Step 3: Implement the database code.** Write `db/base.py` and `db/models.py` as specified in the interfaces. Set up Alembic with `migrations/` as the script location. `env.py` uses `Base.metadata` as `target_metadata`, and uses `config.get_main_option("sqlalchemy.url")` when set, otherwise `get_settings().database_url`.

- [ ] **Step 4: Generate the migration.** Run `make db-setup`, then `uv run alembic revision --autogenerate -m "initial schema"`. Rename the file to `0001_initial_schema.py` and set `revision = "0001"`. Check that the enum, FKs with their `ondelete` rules, unique constraints and indexes all match the interfaces, and that `downgrade()` drops the tables and the enum.

- [ ] **Step 5: Run the tests and check the migration.** Run `uv run pytest tests/test_schema.py -v && make migrate`. Expected: all PASS, and the dev database migrates to `0001`.

---

### Task 3: Parse API records into typed records (pure functions)

**Files:**
- Create: `backend/src/mcu_guide/importer/__init__.py`, `backend/src/mcu_guide/importer/records.py`, `backend/tests/test_records.py`

**Interfaces:**
- Consumes: `TitleKind` (Task 2).
- Produces (all in `importer.records`). The records are frozen dataclasses. `Raw = Mapping[str, Any]`.
  - **Shared key:** `class TitleKey(NamedTuple): kind: TitleKind; source_id: int`
  - **`TitleRecord`:** one field per `Title` column except `id`.
  - **`CharacterRecord`:**
    - `source_id`, `name`, `alias`, `description`, `image_url`, `continuity`, `is_mcu`, `multiverse_designation`
    - `variant_of_source_id: int|None`
    - `first_appearance: TitleKey|None`
    - `actor_names: tuple[str, ...]`
    - `played_by_raw: str|None`
  - **`PersonRecord`:** `source_id`, `name`
  - **`AppearanceRecord`:** `character_source_id: int`, `title: TitleKey`, `role_type: str|None`
  - **`PostCreditSceneRecord`:** `source_id`, `title: TitleKey`, `description: str`, `is_stinger: bool`, `teases: TitleKey|None`
  - **`TimelineEntryRecord`:** `continuity`, `multiverse_designation: str|None`, `title: TitleKey`, `chronology_order: int`
  - **Parsing functions:**
    - `parse_title(raw: Raw, kind: TitleKind) -> TitleRecord`
    - `parse_character(raw: Raw) -> CharacterRecord`
    - `parse_person(raw: Raw) -> PersonRecord`
    - `parse_appearance(raw: Raw, title: TitleKey) -> AppearanceRecord`
    - `parse_post_credit_scene(raw: Raw) -> PostCreditSceneRecord`
    - `parse_timeline(raw: Sequence[Raw]) -> list[TimelineEntryRecord]`
  - **Helpers:**
    - `split_played_by(value: str|None) -> tuple[str, ...]`
    - `parse_box_office(value: str|int|None) -> int|None`
    - `kind_from_api_type(value: str) -> TitleKind`, mapping `"movie"` to MOVIE and `"tvshow"` to SHOW, and raising `ValueError` otherwise

- [ ] **Step 1: Write the failing tests** in `tests/test_records.py`, using small invented dicts:

```python
def test_parse_title_maps_movie_fields() -> None:
    r = parse_title(MOVIE_RAW, TitleKind.MOVIE)          # MOVIE_RAW: box_office "585171547", duration 126,
    assert r.box_office_usd == 585171547                 #   release_date "2008-05-02", timeline_chronology_order 6
    assert r.duration_minutes == 126
    assert r.release_date == date(2008, 5, 2)
    assert r.timeline_order == 6 and r.kind is TitleKind.MOVIE

def test_parse_title_maps_show_fields() -> None:          # season 2, number_episodes 6, last_aired_date set
    ...

def test_parse_title_allows_missing_optional_fields() -> None:   # Review Focus 3
    raw = {**MOVIE_RAW, "release_date": None, "imdb_id": None, "box_office": None,
           "directed_by": None, "phase": None, "duration": None}
    r = parse_title(raw, TitleKind.MOVIE)
    assert (r.release_date, r.imdb_id, r.box_office_usd, r.phase) == (None, None, None, None)

@pytest.mark.parametrize("value,expected", [
    ("Robert Downey Jr.", ("Robert Downey Jr.",)),
    ("Edward Norton, Mark Ruffalo", ("Edward Norton", "Mark Ruffalo")),
    ("  A ,B  ,", ("A", "B")),
    (None, ()), ("", ()),
])
def test_split_played_by(value: str | None, expected: tuple[str, ...]) -> None: ...

def test_parse_character_mcu_flag_variant_and_first_appearance() -> None:
    # continuity "MCU" -> is_mcu True; variant_of 13 -> variant_of_source_id 13;
    # first_appearance_tvshow_id 4 -> TitleKey(SHOW, 4); both first_appearance ids null -> None
    ...

def test_parse_post_credit_scene_uses_movie_or_show_id() -> None:
    # movie_id 1 / teases_tvshow_id 2 -> title TitleKey(MOVIE,1), teases TitleKey(SHOW,2)
    ...

def test_parse_timeline_flattens_branches() -> None:
    # 2 branches with 2 + 1 entries -> 3 records; entry type "tvshow" -> SHOW; keeps chronology_order
    ...

def test_kind_from_api_type_rejects_unknown() -> None:
    with pytest.raises(ValueError):
        kind_from_api_type("comic")
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_records.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `importer/records.py` as specified in the interfaces. Dates are parsed with `date.fromisoformat`, and `updated_at` with `datetime.fromisoformat`. A character's `is_mcu` is `continuity == "MCU"`.

- [ ] **Step 4: Run them.** Same command. Expected: all PASS.

---

### Task 4: MCUAPI HTTP client (paging, throttle, retry)

**Files:**
- Create: `backend/src/mcu_guide/importer/mcuapi_client.py`, `backend/tests/fakes/__init__.py`, `backend/tests/fakes/mcuapi.py`, `backend/tests/test_mcuapi_client.py`

**Interfaces:**
- Consumes: `TitleKey`, `TitleKind` (Task 3).
- Produces:
  - `class McuApiError(Exception)`
  - `class McuApiClient`, constructed with `__init__(self, http: httpx.Client, base_url: str, min_interval_s: float, max_attempts: int = 5, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic)`. Methods:
    - `get_json(self, url_or_path: str, params: Mapping[str, str | int] | None = None) -> Any`: one logical request, with throttling and retries. A path is joined to `base_url`. An absolute URL (from `_links.next`) is used as is.
    - `list_all(self, path: str) -> list[dict[str, Any]]`: requests `limit=100&page=1`, then follows `_links.next.href` until it's missing, and returns the concatenated `data`.
    - `characters_in_title(self, key: TitleKey) -> list[dict[str, Any]]`: `/characters/movie/{id}` or `/characters/tvshow/{id}`, with no query parameters.
    - `timeline(self) -> list[dict[str, Any]]`: `/timeline`.
  - **Throttle:** at least `min_interval_s` between the starts of any two requests, measured with `clock` and waited out with `sleep`.
  - **Retry rules:**
    - On **429**: wait for the `Retry-After` header if present, else the `reset=` value from the `RateLimit` header, else `2 ** attempt` seconds.
    - On a **5xx** or `httpx.TransportError`: wait `2 ** attempt` seconds (1, 2, 4, 8).
    - On **any other 4xx**: raise `McuApiError` immediately. The message includes the URL, the status and the problem `detail`.
    - **After `max_attempts`:** raise `McuApiError` with the URL and the last status or error.
- Produces (test support, `tests/fakes/mcuapi.py`):
  - `class FakeMcuApi` (a dataclass):
    - **Data fields:** `movies`, `tvshows`, `characters`, `people`, `post_credit_scenes`, all `list[dict[str, Any]]`; `timeline: list[dict[str, Any]]`; `characters_by_title: dict[tuple[str, int], list[dict[str, Any]]]`, keyed by `("movie", 1)`.
    - **Test controls:** `fail_after_requests: int | None = None` (return 500 from then on), `rate_limit_first: int = 0` (return 429 with `Retry-After: 1` for the first N requests), `requests: list[str]` (recorded paths).
    - **`transport(self) -> httpx.MockTransport`:** serves paged lists with absolute `_links.next` hrefs on host `mcuapi.test`, honours `limit` and `page`, and returns 400 for query parameters on `/characters/{movie|tvshow}/{id}`.
  - `sample_dataset() -> FakeMcuApi`: a small, invented, MCU-like dataset that the Task 5 and 6 tests share:
    - 2 movies with IDs 1 and 2, and 1 show with ID 1 (deliberately overlapping)
    - 4 characters: one a variant of another, one recast as `"Actor A, Actor B"`, and one played by `"Actor Z"`, who isn't in `people`
    - 3 people: `Actor A`, `Actor B`, `Actor C`
    - 1 post-credit scene in movie 1 that teases movie 2
    - 1 timeline branch `("MCU", "Earth-616")` with 3 entries
    - the per-title character lists
  - `client_for(fake: FakeMcuApi, sleeps: list[float] | None = None, min_interval_s: float = 0.0) -> McuApiClient`:
    - Wraps `httpx.Client(transport=fake.transport())` with `base_url="https://mcuapi.test/api/v1"`.
    - Uses a fake `sleep` that appends to `sleeps` and a frozen `clock` that returns 0.0.
    - Tasks 5 and 6 use it with the defaults.

- [ ] **Step 1: Write the failing tests** in `tests/test_mcuapi_client.py`. They build clients with `client_for(...)`, passing `min_interval_s=0.7` for the throttle test.

```python
def test_list_all_follows_next_links_across_pages() -> None:
    fake = FakeMcuApi(movies=[movie(i) for i in range(1, 251)], ...)   # 250 -> 3 pages
    assert [m["id"] for m in client.list_all("/movies")] == list(range(1, 251))
    assert len([p for p in fake.requests if p.startswith("/api/v1/movies")]) == 3

def test_characters_in_title_uses_kind_path_without_query() -> None:
    client.characters_in_title(TitleKey(TitleKind.SHOW, 1))
    assert fake.requests[-1] == "/api/v1/characters/tvshow/1"

def test_throttle_waits_between_requests() -> None:
    # clock frozen at 0.0 -> second request sleeps min_interval_s (0.7)
    assert 0.7 in sleeps

def test_retries_after_429_using_retry_after_header() -> None:
    fake = sample_dataset(); fake.rate_limit_first = 2
    client.list_all("/movies")                      # succeeds
    assert sleeps.count(1.0) >= 2

def test_gives_up_after_max_attempts_on_5xx() -> None:
    fake.fail_after_requests = 0
    with pytest.raises(McuApiError, match="500"):
        client.list_all("/movies")
    assert len(fake.requests) == 5

def test_non_retryable_4xx_raises_immediately_with_detail() -> None:
    with pytest.raises(McuApiError, match="Unsupported query parameter"):
        client.get_json("/characters/movie/1", params={"limit": 100})
    assert len(fake.requests) == 1
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_mcuapi_client.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `FakeMcuApi` and `sample_dataset()` first, so that the failures come from the client, then `McuApiClient` as specified in the interfaces.

- [ ] **Step 4: Run them.** Same command. Expected: all PASS.

---

### Task 5: Loader: write records into Postgres

**Files:**
- Create: `backend/src/mcu_guide/importer/loader.py`, `backend/tests/test_loader.py`

**Interfaces:**
- Consumes: the record types (Task 3), the models (Task 2), the `session_factory` fixture (Task 2), and `sample_dataset()` parsed through Task 3's functions.
- Produces. Every function works inside a `Session` the caller owns and never commits.
  - `upsert_titles(session: Session, records: Sequence[TitleRecord]) -> dict[TitleKey, int]`:
    - Uses `INSERT ... ON CONFLICT (kind, source_id) DO UPDATE` (`sqlalchemy.dialects.postgresql.insert`).
    - Deletes titles whose (kind, source_id) isn't in `records`.
    - Returns a map from `TitleKey` to the database ID.
  - `upsert_people(session, records: Sequence[PersonRecord]) -> dict[int, int]`: the same idea, keyed on `source_id`. Returns a map from source ID to database ID.
  - `upsert_characters(session, records: Sequence[CharacterRecord], title_ids: Mapping[TitleKey, int]) -> tuple[dict[int, int], list[str]]`:
    - **Pass 1:** upserts the characters without `variant_of_id`.
    - **Pass 2:** sets `variant_of_id` and `first_appearance_title_id`.
    - Deletes characters that are missing from `records`.
    - Returns the ID map and warnings for unknown variant or first-appearance references.
  - `replace_character_actors(session, records: Sequence[CharacterRecord], character_ids: Mapping[int, int], people: Sequence[PersonRecord], person_ids: Mapping[int, int]) -> tuple[int, list[str]]`:
    - Deletes all rows, then inserts one per actor name matched exactly, after trimming spaces, to a person's name.
    - Returns the row count and one warning per unmatched name, in the form `"Unmatched actor 'Actor Z' for character 'X' (source id N)"`.
  - `replace_appearances(session, records: Sequence[AppearanceRecord], character_ids, title_ids) -> tuple[int, list[str]]`: deletes all, inserts, skips duplicates, and warns about unknown characters or titles.
  - `replace_post_credit_scenes(session, records: Sequence[PostCreditSceneRecord], title_ids) -> tuple[int, list[str]]`
  - `replace_timeline(session, records: Sequence[TimelineEntryRecord], title_ids) -> tuple[int, list[str]]`

- [ ] **Step 1: Write the failing tests** in `tests/test_loader.py`, using the parsed `sample_dataset()`:

```python
def test_upsert_titles_twice_does_not_duplicate_and_updates_fields(session_factory) -> None:
    # load; change one title's name in records; load again -> count unchanged (3), name updated
    ...

def test_movie_and_show_with_same_source_id_are_separate(session_factory) -> None:   # Review Focus 5
    ids = ...upsert_titles(...)
    assert ids[TitleKey(TitleKind.MOVIE, 1)] != ids[TitleKey(TitleKind.SHOW, 1)]
    # appearances recorded for ("show", 1) land on the show row, not the movie row
    ...

def test_titles_missing_from_records_are_deleted(session_factory) -> None:
    # load 3 titles, then load only 2 -> 2 rows remain; appearances of the removed title are gone
    ...

def test_variant_of_resolves_in_second_pass(session_factory) -> None:
    # the variant character row's variant_of_id == id of its original character
    ...

def test_recast_character_links_both_actors(session_factory) -> None:
    # "Actor A, Actor B" -> two character_actors rows for that character
    ...

def test_unmatched_actor_names_become_warnings(session_factory) -> None:   # Review Focus 4
    count, warnings = replace_character_actors(...)
    assert any("Actor Z" in w for w in warnings)

def test_post_credit_scene_links_teased_title(session_factory) -> None: ...
def test_timeline_entries_point_at_titles_in_order(session_factory) -> None: ...
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_loader.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `importer/loader.py` as specified in the interfaces. Use explicit `select()`, `insert()` and `delete()` statements, not ORM object graphs.

- [ ] **Step 4: Run them.** Same command. Expected: all PASS.

---

### Task 6: Import run, report and CLI; first real import

**Files:**
- Create: `backend/src/mcu_guide/importer/run.py`, `backend/src/mcu_guide/cli.py`, `backend/tests/test_run_import.py`, `backend/tests/test_cli.py`

**Interfaces:**
- Consumes: `McuApiClient` (Task 4), the parsers (Task 3), the loader functions (Task 5), `make_engine` and `make_session_factory` (Task 2), and `get_settings` (Task 1).
- Produces:
  - `@dataclass class ImportReport`:
    - counts: `titles`, `characters`, `people`, `appearances`, `character_actors`, `post_credit_scenes`, `timeline_entries`
    - `warnings: list[str]`
    - `duration_s: float`
    - `def summary(self) -> str`: one line per count, formatted `"<Label>: <n>"`, with the labels `Titles`, `Characters`, `People`, `Appearances`, `Character actors`, `Post-credit scenes` and `Timeline entries`. Then `"Duration: <s>s"`, then `"Warnings (N):"` followed by each warning on its own line.
  - `run_import(session_factory: sessionmaker[Session], client: McuApiClient, progress: Callable[[str], None] = print) -> ImportReport`:
    - **Phase 1 (fetch):** lists, timeline, and `characters_in_title` for every title, parsed into records. No database access.
    - **Phase 2 (write):** a single `with session_factory.begin()` block that calls the loaders in dependency order: titles, people, characters, actors, appearances, scenes, timeline.
    - **Progress:** one `progress` line per phase and every 25 titles during the link fetch.
  - `cli.main(argv: Sequence[str] | None = None) -> int`:
    - Uses an argparse sub-command `import`, and builds the engine, an `httpx.Client(headers={"User-Agent": settings.http_user_agent}, timeout=30.0)` and the client from settings.
    - Prints the summary and returns 0.
    - On `McuApiError`, prints `"Import failed: <message>. The database was not changed."` to stderr and returns 1.

- [ ] **Step 1: Write the failing tests** in `tests/test_run_import.py`, using `FakeMcuApi`:

```python
def test_import_loads_sample_dataset(session_factory) -> None:
    report = run_import(session_factory, client_for(sample_dataset()), progress=lambda _: None)
    assert (report.titles, report.characters, report.people) == (3, 4, 3)
    assert report.post_credit_scenes == 1 and report.timeline_entries == 3
    assert any("Actor Z" in w for w in report.warnings)

def test_second_import_is_idempotent(session_factory) -> None:
    # run twice -> identical table counts
    ...

def test_failed_fetch_leaves_database_unchanged(session_factory) -> None:   # Review Focus 1
    run_import(session_factory, client_for(sample_dataset()), progress=noop)
    before = table_counts(session_factory)
    broken = sample_dataset(); broken.fail_after_requests = 3
    with pytest.raises(McuApiError):
        run_import(session_factory, client_for(broken), progress=noop)
    assert table_counts(session_factory) == before

def test_records_removed_upstream_are_deleted(session_factory) -> None:   # Review Focus 2
    # import full sample; remove one character and one movie from the fake; import again
    # -> that character and movie are gone, with their appearances and timeline entries
    ...
```

`tests/test_cli.py`:

```python
def test_cli_import_prints_summary_and_returns_0(monkeypatch, capsys, session_factory) -> None:
    # patch cli to use the test DB URL and the fake transport
    assert main(["import"]) == 0
    assert "Titles: 3" in capsys.readouterr().out

def test_cli_returns_1_and_explains_on_api_failure(monkeypatch, capsys, session_factory) -> None:
    assert main(["import"]) == 1
    assert "The database was not changed" in capsys.readouterr().err
```

How the CLI tests work:
- `cli.py` exposes `build_client(settings: Settings) -> McuApiClient`.
- The CLI tests set `DATABASE_URL` to `get_settings().test_database_url` with `monkeypatch.setenv`.
- They patch `cli.build_client` to return `client_for(sample_dataset())`. For the failure test, the fake gets `fail_after_requests = 0`.

`noop(_: str) -> None` and `table_counts(session_factory) -> dict[str, int]` (row counts per table) are small helpers defined in `tests/test_run_import.py`.

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_run_import.py tests/test_cli.py -v`. Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `importer/run.py` and `cli.py` as specified in the interfaces.

- [ ] **Step 4: Run the whole suite and the checks.** Run `make check && make test`. Expected: everything passes.

- [ ] **Step 5: First real import.** Run `make migrate && make import`.
  - **Takes:** about 2–3 minutes, because about 135 per-title calls are throttled to 0.7 s each.
  - **Expected:** counts close to the live `/api/v1/stats` (about 75 movies plus about 60 show seasons, 377 characters, about 377 people, 89 post-credit scenes), and a short list of unmatched-actor warnings.
  - **Spot-check in psql:** `select title, release_date from titles where kind='movie' order by release_date limit 3;` and `select count(*) from appearances;` (should be in the thousands, not zero).

- [ ] **Step 6: Run it again.** Run `make import`. Expected: the same counts, with no errors (idempotent against the real API).

---

## Milestone checkpoint (end of plan 1)

- [ ] `make check && make test` pass. A real import has run twice.
- [ ] **Stop and hand over to the owner** with a short reading guide:
  1. `db/models.py` (the schema; compare with SwiftData `@Model`)
  2. `importer/records.py` (pure parsing)
  3. `importer/mcuapi_client.py` (throttle and retry)
  4. `importer/loader.py` (upserts)
  5. `importer/run.py` (two phases, one transaction)
  6. `tests/test_run_import.py`

  Also list the warnings from the real import, with a sentence on what they mean.
- [ ] **No commit or PR** until the owner asks. When they do, branch `stage-1-data-import`. The repo is personal (not in the Infinum organisation), so no `ai-assisted` label is required.
- [ ] **Next:** Plan 2 (Wikipedia matching, text chunks, Ollama embeddings) is written after this milestone is reviewed.
