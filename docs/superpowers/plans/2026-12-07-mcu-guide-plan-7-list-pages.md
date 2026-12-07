# MCU Guide — Plan 7: List pages

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Three list pages in the web app (movies and shows, characters, actors), each backed by a paginated, typed list endpoint, and a chat that survives a visit to them.

**Architecture:**
- **Backend:** one new service module (`services/lists.py`) runs the three list queries and returns the same frozen summaries the agent's tools use (`TitleSummary`, `CharacterSummary`). A new router (`api/lists.py`) turns them into pydantic models for `GET /api/titles`, `/api/characters` and `/api/actors`. `create_app` takes one `AppDependencies` object instead of one argument per dependency.
- **Frontend:** TanStack Query fetches each page through a small typed client (`api/lists.ts`), whose parameter and response types come from the generated OpenAPI types. Each page keeps its filters, search and page number in the URL. Shared parts (results with loading, error and empty states, the pager, thumbnails, the search box) live in `src/lists/`.
- **The chat moves above the routes:** `App` owns the chat and the health check and hands them to the chat page as props. An answer keeps streaming while a list page is open, and the health banner shows on every page.

**Tech Stack:** Python 3.14 (uv), FastAPI 0.165.0, SQLAlchemy 2.1; Node 26, pnpm 11.3, React 19.3, React Router 8.5, TypeScript 6.0, Vitest 5, and one new package: `@tanstack/react-query` 5.108.3.

**Spec:** `docs/superpowers/specs/2026-12-01-mcu-guide-design.md`. This plan covers design stage 7 (§14): §9's three list endpoints and their generated types; §12's Movies & shows, Characters and Actors rows, TanStack Query and the typed API client; §13's backend tests against the test database and Vitest component tests; §15's data limits as the pages show them. It also takes the stage 6 carry-overs: the chat above the routes, the health banner for every page, and `create_app`'s dependencies as one object. Plans 1–6 built stages 1–6. This branch starts from `main` at `636d446`.

## Global Constraints

- **The owner doesn't write code; they learn by reviewing it.** Explicit, readable code; type hints everywhere (`make check`: ruff, strict mypy, ESLint, strict TypeScript); short comments for a non-obvious "why", with a Swift or SwiftUI comparison where a React or Python idea is new.
- **No commits, pushes or PRs** unless the owner asks. This overrides "commit after each task" in the skills. Work stays in the worktree branch `claude/stage-7-lists-a1ea60`. A PR, when asked for, targets `main`.
- **Nothing the agent runs changes:** no file in `agent/`, and no function in `services/` that the tools call (`lookup`, `titles`, `appearances`, `plots`, `summaries`, `refs`). If a task finds it must change one, it stops and says so: that needs a full eval (`make eval ARGS="--repeat 5"`, compared with 80/135).
- **Databases:** `mcu_guide_stage7` (a copy of `mcu_guide_stage6`) and `mcu_guide_stage7_test`, set in the git-ignored `.env`. Never write to `mcu_guide` or another stage's databases.
- **Tests never need Ollama or the network.** Backend tests use the invented catalog (`tests/fakes/catalog.py`); frontend tests replace `fetch` with the fake backend. Invented names and `images.test` URLs only.
- **Never commit MCUAPI records, Wikipedia text or images.** Images are hotlinked from their hosts; nothing downloads, stores or proxies them.
- **Dependencies:** exact versions, each released at least two weeks before 2026-12-07. The only new one is `@tanstack/react-query` 5.108.3. No others without the owner's OK.
- **Spec anti-goal:** the list pages stay small. No detail pages, no CSS framework, no state library besides TanStack Query.
- **Docker Desktop must not be used.** Never put the owner's name or email in requests to outside services.
- **Local only:** the backend on `127.0.0.1:8000`, the Vite dev server on `localhost:5173`, which forwards `/api`.

## Review Focus

1. **Leaving the chat in the middle of an answer, then coming back.**
   - **Expected:** the answer keeps streaming while a list page is open; back on Chat, the conversation and the finished answer are there, and the request was never aborted. A question half typed is still in the box.
   - **Tests:** `an answer keeps streaming while a list page is open, and the chat is still there when you come back`, `a question being typed is still there after visiting a list page` (Task 7).
2. **Search text with SQL wildcards or only spaces** (`%`, `_`, `"   "`).
   - **Expected:** `%` and `_` match only themselves; spaces around the text are ignored, and a search of only spaces is no search.
   - **Test:** `test_search_treats_wildcards_as_text_and_ignores_spaces` (Task 1).
3. **A missing or broken image** (36 titles have no cover and 7 characters no image today; a host may be down or block the request).
   - **Expected:** a grey placeholder of the same size, no broken-image icon, the row's layout unchanged.
   - **Test:** `a missing or broken poster shows the placeholder` (Task 4).
4. **A page number in the URL that isn't a page** (`?page=abc`, `?page=0`, `?page=99` from an old bookmark).
   - **Expected:** anything but a whole number from 1 is page 1; a page past the end says "Nothing on page 99." with a button to the first page.
   - **Tests:** `pageFrom` cases (Task 4, `params.test.ts`); `a page past the end offers the first page, and a page that isn't a number is page 1` (Task 4).
5. **Postgres stops while the backend runs.**
   - **Expected:** the list endpoint answers 503 with the health check's own advice ("Is Postgres running? Start it with `brew services start postgresql@18`."), and the page shows that sentence with Try again.
   - **Tests:** `test_lists_answer_503_with_how_to_start_postgres_when_the_database_is_down` (Task 2); `shows the database's message for a 503` (Task 3); `shows the database's message when Postgres is down` (Task 4).

## Decisions

The plan's rulings, where the spec or the brief left the call to the builder. Each says what it costs if it's wrong.

- **The list queries are new service functions, not `watch_order`.**
  - **Why:** `watch_order` serves one continuity, pages by "after this title", and loads the whole list into Python. The page needs every continuity or MCU only, a kind filter, and numbered pages with a total. The new functions reuse the summaries and copy `watch_order`'s release order (date, undated last, then kind, season, id); a test checks the two orders give the same MCU list, so they can't drift.
  - **No eval:** no function the tools call changes (see Global Constraints).
  - **Cost:** the release order is written in two places, held together by that test.
- **Actors come from `played_by`, and the endpoint is `GET /api/actors`** (the spec says `/api/people`).
  - **Why:** measured on `mcu_guide_stage7`: 77 of the 378 `people` rows have no role at all; they are directors (Chloé Zhao, Anthony Russo). And 58 actors named in a character's `played_by` have no `people` row (Idris Elba, Michelle Yeoh, Sean Gunn). Listing the names `played_by` gives makes 359 actors, every one with a role, and matches the Characters page's "played by" and the agent's own search, which also reads `played_by`. "Actors" is also the word the page, the refs (`actor:3`) and the agent use.
  - **Cost:** the endpoint's name differs from the spec's, and the `people` table isn't read by the page. An actor spelled two ways in `played_by` would show twice (checked: no such case today). Actor rows carry no ref, since 58 of them have none.
- **An actor's title count is every title their characters appear in.** For a recast role that's an upper bound (spec §15): the page marks the role "(recast)" and says "in up to N titles".
  - **Example from the real data:** Edward Norton shows "Bruce Banner (recast) · in up to 12 titles".
  - **Cost:** the count is loose for the 55 actors with a recast role.
- **Paging:** `offset` and `limit` parameters (limit 1–100, default 50) and a `total` in every response. The page shows 50 rows, "51–86 of 86", and Previous/Next.
  - **Cost:** no "jump to page"; 8 pages of actors at most today.
- **The page's state is in the URL:** `/titles?mcu=all&kind=show&page=2`, `/characters?q=stark&page=2`. Back, Forward and reload keep the place; the header link starts fresh. A search replaces the current history entry, while a filter or page change adds one.
  - **Like:** SwiftUI's `@SceneStorage`, but visible and linkable.
  - **Cost:** a few lines per page to read and write the parameters.
- **Search:** case-insensitive "contains" on name or alias (characters) or name (actors), sent 300 ms after typing stops, and back to page 1.
  - `%` and `_` are plain characters; spaces around the text are dropped; at most 100 characters.
  - **Not typo-tolerant, and accents count:** "Bruhl" doesn't find "Daniel Brühl". The agent's trigram search stays the agent's.
  - **Cost:** a misspelling finds nothing; the empty state says so.
- **Filters:** MCU only is on by default on Movies & shows and on Characters (`mcu_only=true`). Titles also filter by kind (`kind=movie|show`). There's no filter by a continuity's name; MCU only is the continuity filter.
  - **Checked:** `is_mcu` is true exactly for continuity "MCU", for both titles and characters.
  - **Cost:** you can't list only the X-Men titles.
- **Upcoming:** the API says `upcoming: true` for a title dated after today or not dated, the same rule as the agent's tools, with today's date per request. The page shows the date, or "Date not announced", plus an "Upcoming" tag.
  - **Today's data:** 6 dated titles after 2026-12-07 and 3 undated, all last in the list.
  - **Cost:** none.
- **Sort order:** titles by release date (above). Characters and actors by name, ignoring case; for characters with the same name, MCU first. The spec doesn't say.
  - **Cost:** actors sort by first name ("Robert Downey Jr." under R).
- **Images are hotlinked:** the browser loads posters and character images straight from their hosts, `res.cloudinary.com`, `cdn.marvel.com` and `image.tmdb.org` (measured: 60–160 KB each).
  - **How:** `loading="lazy"` (only rows near the screen load), `referrerPolicy="no-referrer"` (the hosts don't learn the page's address), a fixed 48×72 px box. A missing image, or one that fails to load, shows a grey box of the same size.
  - **Nothing is downloaded or proxied,** as spec §7 says ("the only internet traffic is the browser loading poster images from their image hosts").
  - **Cost:** offline, every row shows the grey box. The hosts see the owner's IP address. One cover URL is `http://`; browsers upgrade it to HTTPS.
- **TanStack Query** (spec §12):
  - **Settings:** no automatic retries, so a local backend that's down shows its error at once, with Try again; data counts as fresh for 5 minutes, since it only changes with `make import`; the previous page stays on screen while the next loads.
  - **Like:** a SwiftUI view's `.task(id:)` plus a small cache keyed by the request, so going back to a page shows it at once.
  - **Cost:** one dependency.
- **The typed client:** request parameters are typed from the generated `paths`, responses from the generated `components`. Cost: none.
- **Errors:**
  - **Postgres down:** the API answers 503 `{"detail": …}` with the health check's message, and the page shows it.
  - **Backend down** (Vite answers 502): the chat's `BACKEND_DOWN` sentence.
  - **Anything else:** "The backend answered with HTTP {status}. Its terminal shows the details."
  - **Cost:** none.
- **The chat lives in `App`:** `useChat` and `useHealth` move up, and `ChatPage` gets them as props. React's context isn't used: props are one level deep and show where the state comes from.
  - **The text being typed** moves into `useChat` too, so it survives a visit to a list page.
  - **The Chat link** shows "●" (hover text "An answer is being written") while an answer streams.
  - **Cost:** `App` re-renders on every piece of an answer, and so does an open list page (50 rows; cheap).
- **The health banner is app-wide,** under the header on every page: "Something the MCU Guide needs isn't working:".
  - **Cost:** a list page also shows Ollama problems, which only the chat cares about.
- **`create_app(deps: AppDependencies)`:** a frozen dataclass with `run_turn`, `check_health` and `open_session`. The schema export passes stand-ins that fail if called. Cost: none.
- **No detail pages** (spec §12): rows aren't links. The Actors page has no images (the spec lists none).
- **Version:** `@tanstack/react-query` 5.108.3 (2026-11-22), not 5.108.4 (2026-11-23 13:20 UTC, 13 days old today). Its one dependency, `@tanstack/query-core` 5.108.3, is from the same day. Neither has install scripts. It accepts React 18 or 19.

---

## File structure

```
README.md                                    # + "List pages"; plans list (modify)
backend/
  src/mcu_guide/
    services/lists.py                        # ListPage, TitleRow, CharacterRow, ActorRow, the three list queries
    services/__init__.py                     # docstring: the REST endpoints now call it too (modify)
    api/schemas.py                           # + Page, TitleItem/Page, CharacterItem/Page, ActorRole, ActorItem/Page, ErrorDetail (modify)
    api/lists.py                             # list_router: the three GET routes
    api/app.py                               # AppDependencies, create_app(deps), 503 when the database is down (modify)
    api/__init__.py                          # docstring (modify)
    cli.py                                   # serve and openapi build AppDependencies (modify)
  tests/
    fakes/catalog.py                         # + one cover URL and one image URL (modify)
    test_lists_service.py, test_api_lists.py
    test_api_app.py, test_cli.py             # AppDependencies; list paths (modify)
frontend/
  package.json, pnpm-lock.yaml               # + @tanstack/react-query (modify)
  src/
    main.tsx                                 # QueryClientProvider (modify)
    App.tsx                                  # chat and health state, banner, nav, routes (modify)
    styles.css                               # list pages (modify)
    api/openapi.json, api/schema.d.ts        # regenerated (make types)
    api/types.ts                             # + list types (modify)
    api/lists.ts                             # fetchTitles, fetchCharacters, fetchActors, ListRequestError
    api/queryClient.ts                       # makeQueryClient
    health/useHealth.ts                      # moved from chat/
    health/HealthBanner.tsx                  # moved out of ChatPage, app-wide wording
    chat/useChat.ts                          # + draft (modify)
    chat/ChatPage.tsx                        # takes chat and health as props (modify)
    lists/params.ts                          # page and filters in the URL
    lists/format.ts                          # dates, kinds, counts
    lists/Thumbnail.tsx                      # image or placeholder
    lists/ListResults.tsx                    # loading, error, empty, rows, pager
    lists/SearchBox.tsx                      # search sent after a pause
    lists/TitlesPage.tsx, lists/CharactersPage.tsx, lists/ActorsPage.tsx
    test/fakeBackend.ts                      # + the list endpoints (modify)
    test/renderApp.tsx                       # the App at a path, with a fresh query client
    test/listItems.ts                        # builders for list items
    api/lists.test.ts, lists/params.test.ts, lists/format.test.ts,
    lists/TitlesPage.test.tsx, lists/CharactersPage.test.tsx, lists/ActorsPage.test.tsx, App.test.tsx
    chat/ChatPage.test.tsx                   # renderApp helper; banner wording (modify)
```

---

### Task 1: The list queries

**Files:**
- Create: `backend/src/mcu_guide/services/lists.py`, `backend/tests/test_lists_service.py`
- Modify: `backend/tests/fakes/catalog.py`, `backend/src/mcu_guide/services/__init__.py` (docstring only)

**Interfaces:**
- Consumes: `TitleSummary`, `CharacterSummary` (`services/summaries.py`); `Title`, `Character`, `Appearance`, `TitleKind` (`db/models.py`).
- Produces in `services.lists` (frozen dataclasses):
  - `ListPage[T]`: `items: list[T]`, `total: int` (how many match, over all pages).
  - `TitleRow`: `summary: TitleSummary`, `phase: int | None`, `cover_url: str | None`.
  - `CharacterRow`: `summary: CharacterSummary`, `image_url: str | None`.
  - `ActorRow`: `name: str` (as `played_by` writes it), `characters: list[CharacterSummary]` (MCU first, then by name, ignoring case), `title_count: int` (different titles any of these characters appear in).
  - `list_titles(session: Session, *, mcu_only: bool, kind: TitleKind | None, offset: int, limit: int) -> ListPage[TitleRow]`: ordered by `release_date` (undated last), then `kind`, `season`, `id`, as `titles._release_order` does.
  - `list_characters(session: Session, *, search: str, mcu_only: bool, offset: int, limit: int) -> ListPage[CharacterRow]`: `search` (stripped; empty means none) is a case-insensitive "contains" on name or alias, with `icontains(..., autoescape=True)`; ordered by lowercased name, MCU first, continuity, id.
  - `list_actors(session: Session, *, search: str, offset: int, limit: int) -> ListPage[ActorRow]`: one row per actor name in `played_by`, split in SQL the way `split_played_by` splits (comma, trimmed, empty parts dropped; `string_to_table`, as `lookup._search_unlisted_actors` does), ordered by lowercased name. Four queries per call (the page of names, the total, their characters, their title counts), never one per actor.
- Fake catalog: `FALCON_2008` gets `cover_url="https://images.test/copper-falcon.jpg"`, `MIRA_MCU` gets `image_url="https://images.test/mira-vale.jpg"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_lists_service.py`, with the `catalog_session` fixture. Small helpers: `title_ids(page)`, `character_ids(page)`, `actor_names(page)`; and `titles(session, **changes)`, `characters(...)`, `actors(...)` that call the list functions with the defaults `mcu_only=True, kind=None, search="", offset=0, limit=50` plus `changes`.

```python
def test_titles_come_in_release_order_with_undated_last(catalog_session):
    page = titles(catalog_session)
    assert title_ids(page) == [FALCON_2008, FALCON_RETURNS, QUIET_TOWN_S1, QUIET_TOWN_S2, NIGHT_MARKET]
    assert page.total == 5
    assert (page.items[0].phase, page.items[0].cover_url) == (1, "https://images.test/copper-falcon.jpg")

def test_titles_match_the_watch_order_tools_release_order(catalog_session):
    watch = watch_order(catalog_session, "MCU", WatchOrder.RELEASE, limit=100)
    assert [row.summary for row in titles(catalog_session).items] == watch.items

def test_titles_of_every_continuity_or_of_one_kind(catalog_session):
    assert title_ids(titles(catalog_session, mcu_only=False))[0] == FALCON_1998
    shows = titles(catalog_session, kind=TitleKind.SHOW)
    assert title_ids(shows) == [QUIET_TOWN_S1, QUIET_TOWN_S2] and shows.total == 2

def test_a_page_is_a_window_with_the_total(catalog_session):
    page = titles(catalog_session, offset=1, limit=2)
    assert title_ids(page) == [FALCON_RETURNS, QUIET_TOWN_S1] and page.total == 5
    past = titles(catalog_session, offset=10, limit=2)
    assert past.items == [] and past.total == 5

def test_characters_come_by_name_with_the_mcu_first(catalog_session):
    every = characters(catalog_session, mcu_only=False)
    assert character_ids(every) == [MIRA_MCU, MIRA_OLD, RIVAL, MAYOR]
    assert character_ids(characters(catalog_session)) == [MIRA_MCU, RIVAL, MAYOR]
    mira = every.items[0]
    assert mira.summary.actors == ("Rowan Pike", "Ellis Thorne")
    assert mira.image_url == "https://images.test/mira-vale.jpg"

def test_character_search_matches_part_of_a_name_or_alias_in_any_case(catalog_session):
    assert character_ids(characters(catalog_session, search="FALCON", mcu_only=False)) == [MIRA_MCU, MIRA_OLD]
    found = characters(catalog_session, search="mayo")
    assert character_ids(found) == [MAYOR] and found.total == 1

def test_search_treats_wildcards_as_text_and_ignores_spaces(catalog_session):
    for wildcard in ["%", "_"]:
        assert characters(catalog_session, search=wildcard, mcu_only=False).total == 0
        assert actors(catalog_session, search=wildcard).total == 0
    assert characters(catalog_session, search="  mira  ", mcu_only=False).total == 2
    assert characters(catalog_session, search="   ", mcu_only=False).total == 4

def test_actors_are_the_names_in_played_by_even_without_a_people_row(catalog_session):
    page = actors(catalog_session)
    assert actor_names(page) == ["Casey Morrow", "Ellis Thorne", "Jordan Vance", "Rowan Pike", "Sam Unlisted"]
    assert page.total == 5

def test_someone_without_a_role_is_not_an_actor(session_factory):
    seed_catalog(session_factory)
    with session_factory.begin() as session:
        session.add(Person(source_id=99, name="Dana Example"))  # a director, say
    with session_factory() as session:
        assert "Dana Example" not in actor_names(actors(session))

def test_actor_names_are_split_like_split_played_by(session_factory):
    seed_catalog(session_factory)
    with session_factory.begin() as session:
        session.add(Character(source_id=99, name="Messy", continuity="MCU", is_mcu=True, played_by_raw=" Ann Lee ,, Bo "))
    with session_factory() as session:
        assert {"Ann Lee", "Bo"} <= set(actor_names(actors(session)))
        assert "" not in actor_names(actors(session))

def test_an_actor_row_has_their_characters_and_title_count(catalog_session):
    rows = {row.name: row for row in actors(catalog_session).items}
    casey = rows["Casey Morrow"]
    assert [c.id for c in casey.characters] == [MAYOR, MIRA_OLD]   # MCU first
    assert casey.title_count == 3        # Copper Falcon (1998) and both Quiet Town seasons
    assert rows["Jordan Vance"].title_count == 1 and not rows["Jordan Vance"].characters[0].recast
    assert rows["Rowan Pike"].characters[0].recast and rows["Rowan Pike"].title_count == 3

def test_actor_search_and_paging(catalog_session):
    assert actor_names(actors(catalog_session, search="MORROW")) == ["Casey Morrow"]
    page = actors(catalog_session, offset=3, limit=2)
    assert actor_names(page) == ["Rowan Pike", "Sam Unlisted"] and page.total == 5
```

- [ ] **Step 2: Run them.** `cd backend && uv run pytest tests/test_lists_service.py -v`. **Expected:** FAIL (`mcu_guide.services.lists` doesn't exist).

- [ ] **Step 3: Implement** the catalog additions and `services/lists.py` as in Interfaces. The module docstring says what it serves (the list pages), that it reuses the summaries, why it doesn't reuse `watch_order` (one continuity, paged by title), and that actors come from `played_by` (with the measured reason). Update `services/__init__.py`'s docstring: the agent's tools and the REST endpoints both call this layer.

- [ ] **Step 4: Run the tests and the checks.** `uv run pytest -q && cd .. && make check-backend`. **Expected:** the 490 earlier tests and the 12 new ones pass; clean.

---

### Task 2: The list endpoints and one dependencies object

**Files:**
- Create: `backend/src/mcu_guide/api/lists.py`, `backend/tests/test_api_lists.py`
- Modify: `backend/src/mcu_guide/api/schemas.py`, `backend/src/mcu_guide/api/app.py`, `backend/src/mcu_guide/api/__init__.py`, `backend/src/mcu_guide/cli.py`, `backend/tests/test_api_app.py`, `backend/tests/test_cli.py`, `frontend/src/api/openapi.json`, `frontend/src/api/schema.d.ts`

**Interfaces:**
- Consumes: Task 1's functions and rows; `format_ref` (`services/refs.py`); `connection_problem` (`db/base.py`).
- Produces in `api.schemas` (pydantic models):
  - `Page[ItemT]`: `items: list[ItemT]`, `total: int`, `offset: int`, `limit: int`. Each page model is a named subclass, so OpenAPI names it (checked: `class TitlePage(Page[TitleItem])` appears as `TitlePage`).
  - `TitleItem`: `ref: str`, `kind: TitleKind`, `name: str`, `season: int | None`, `release_date: date | None`, `upcoming: bool`, `phase: int | None`, `continuity: str`, `is_mcu: bool`, `cover_url: str | None`. `TitlePage(Page[TitleItem])`.
  - `CharacterItem`: `ref: str`, `name: str`, `alias: str | None`, `continuity: str`, `is_mcu: bool`, `image_url: str | None`, `actors: list[str]`. `CharacterPage(Page[CharacterItem])`.
  - `ActorRole`: `ref: str`, `name: str`, `continuity: str`, `is_mcu: bool`, `recast: bool`.
  - `ActorItem`: `name: str`, `characters: list[ActorRole]`, `title_count: int` (comment: for a recast role, every title of the role). `ActorPage(Page[ActorItem])`.
  - `ErrorDetail`: `detail: str`.
- Produces in `api.lists`:
  - `DEFAULT_LIMIT = 50`, `MAX_LIMIT = 100`, `MAX_SEARCH_CHARS = 100`.
  - `title_item(row: TitleRow, today: date) -> TitleItem`: `upcoming` is `release_date is None or release_date > today`, with a comment that it's the tools' rule (`Toolbox._upcoming`).
  - `character_item(row: CharacterRow) -> CharacterItem`, `actor_item(row: ActorRow) -> ActorItem`.
  - `list_router(open_session: Callable[[], Session]) -> APIRouter` with three plain `def` routes (FastAPI runs those in a worker thread, so a database query doesn't hold up the chat's stream), each opening `with open_session() as session:`, all with `responses={503: {"model": ErrorDetail, "description": "The database isn't reachable."}}`:
    - `GET /api/titles` (`mcu_only: bool = True`, `kind: TitleKind | None = None`, `offset`, `limit`) `-> TitlePage`, with `today = date.today()` per request.
    - `GET /api/characters` (`q: str = ""` with `max_length=MAX_SEARCH_CHARS`, `mcu_only: bool = True`, `offset`, `limit`) `-> CharacterPage`.
    - `GET /api/actors` (`q`, `offset`, `limit`) `-> ActorPage`.
    - `offset: Annotated[int, Query(ge=0)] = 0`, `limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT`.
- Produces in `api.app`:
  - `AppDependencies` (frozen dataclass): `run_turn: TurnRunner`, `check_health: Callable[[], HealthReport]`, `open_session: Callable[[], Session]` (a new database session; the list routes open one per request).
  - `create_app(deps: AppDependencies) -> FastAPI`: the two stage 6 routes as before, `app.include_router(list_router(deps.open_session))`, and an exception handler: `OperationalError` → `JSONResponse(status_code=503, content={"detail": connection_problem(error)})`. The docstring keeps the "dependencies as plain arguments, no `Depends`" explanation, now for one object.
- Produces in `cli`: `serve_command` builds `AppDependencies(run_turn=..., check_health=..., open_session=make_session_factory(engine))`; `openapi_schema()` passes `AppDependencies(_not_running, _not_running, _not_running)`.

- [ ] **Step 1: Write the failing tests.**

`tests/test_api_lists.py`, through `TestClient(create_app(AppDependencies(run_turn=_unused, check_health=_unused, open_session=session_factory)))`, where `_unused` raises if called:

```python
def test_titles_lists_mcu_titles_by_default(session_factory):
    seed_catalog(session_factory)
    body = client(session_factory).get("/api/titles").json()
    assert (body["total"], body["offset"], body["limit"]) == (5, 0, 50)
    assert body["items"][0] == {
        "ref": "title:movie:1", "kind": "movie", "name": "Copper Falcon", "season": None,
        "release_date": "2008-05-02", "upcoming": False, "phase": 1, "continuity": "MCU",
        "is_mcu": True, "cover_url": "https://images.test/copper-falcon.jpg"}
    last = body["items"][-1]
    assert (last["name"], last["release_date"], last["upcoming"]) == ("Night Market", None, True)

def test_titles_filter_by_kind_and_page(session_factory):
    seed_catalog(session_factory)
    shows = client(session_factory).get("/api/titles", params={"kind": "show"}).json()["items"]
    assert [(t["name"], t["season"]) for t in shows] == [("Quiet Town", 1), ("Quiet Town", 2)]
    window = client(session_factory).get("/api/titles", params={"mcu_only": "false", "offset": 1, "limit": 2}).json()
    assert [t["ref"] for t in window["items"]] == ["title:movie:1", "title:movie:2"] and window["total"] == 6

def test_characters_search_names_and_aliases(session_factory):
    seed_catalog(session_factory)
    items = client(session_factory).get("/api/characters", params={"q": "falcon", "mcu_only": "false"}).json()["items"]
    assert [(c["ref"], c["continuity"]) for c in items] == [("character:1", "MCU"), ("character:2", "Old Falcon Trilogy")]
    assert (items[0]["alias"], items[0]["actors"]) == ("Copper Falcon", ["Rowan Pike", "Ellis Thorne"])

def test_actors_list_their_roles_and_title_counts(session_factory):
    seed_catalog(session_factory)
    items = client(session_factory).get("/api/actors", params={"q": "casey"}).json()["items"]
    assert items == [{"name": "Casey Morrow", "title_count": 3, "characters": [
        {"ref": "character:3", "name": "Town Mayor", "continuity": "MCU", "is_mcu": True, "recast": True},
        {"ref": "character:2", "name": "Mira Vale", "continuity": "Old Falcon Trilogy", "is_mcu": False, "recast": False}]}]

def test_list_parameters_are_checked(session_factory):
    bad = [("/api/titles", {"limit": 101}), ("/api/titles", {"limit": 0}), ("/api/titles", {"offset": -1}),
           ("/api/titles", {"kind": "comic"}), ("/api/characters", {"q": "x" * 101})]
    for path, params in bad:
        assert client(session_factory).get(path, params=params).status_code == 422

def test_lists_answer_503_with_how_to_start_postgres_when_the_database_is_down():
    down = make_session_factory(make_engine("postgresql+psycopg://localhost:1/nothing"))
    for path in ["/api/titles", "/api/characters", "/api/actors"]:
        response = client(down).get(path)
        assert response.status_code == 503
        assert "brew services start postgresql@18" in response.json()["detail"]
```

`tests/test_api_app.py`: `client()` builds `AppDependencies(run_turn=runner, check_health=lambda: report, open_session=_unused)`; the schema test also asserts `{"TitlePage", "CharacterPage", "ActorPage", "ErrorDetail"} <= schemas` and `"503" in schema["paths"]["/api/titles"]["get"]["responses"]`.

`tests/test_cli.py`: the serve test also asserts `http.get("/api/titles").json()["total"] == 5`; the openapi test asserts `{"/api/chat", "/api/health", "/api/titles", "/api/characters", "/api/actors"} <= set(schema["paths"])`.

- [ ] **Step 2: Run them.** `cd backend && uv run pytest tests/test_api_lists.py tests/test_api_app.py tests/test_cli.py -v`. **Expected:** the new tests FAIL; collection of the app tests fails until `AppDependencies` exists.

- [ ] **Step 3: Implement** the schemas, `api/lists.py`, the `app.py` changes, the `cli.py` changes, and the `api/__init__.py` docstring (the chat, the health check and the list endpoints).

- [ ] **Step 4: Regenerate the frontend's types.** `make types`. **Expected:** `openapi.json` and `schema.d.ts` gain the three paths and the new schemas; `git diff --stat frontend/src/api` shows only those two files.

- [ ] **Step 5: Run everything.** `make check && make test`. **Expected:** clean; all backend and frontend tests pass (the frontend doesn't use the new types yet).

- [ ] **Step 6: Smoke-run it.** Start `make serve` in the background; `curl -s 'localhost:8000/api/titles?limit=3'`, `curl -s 'localhost:8000/api/characters?q=stark&limit=2'`, `curl -s 'localhost:8000/api/actors?q=norton'`. **Expected:** real rows from `mcu_guide_stage7`; Edward Norton's Bruce Banner has `"recast": true`. Stop the server.

---

### Task 3: TanStack Query and the typed list client

**Files:**
- Modify: `frontend/package.json`, `frontend/pnpm-lock.yaml`, `frontend/src/main.tsx`, `frontend/src/api/types.ts`, `frontend/src/test/fakeBackend.ts`, `frontend/src/chat/ChatPage.test.tsx`
- Create: `frontend/src/api/lists.ts`, `frontend/src/api/queryClient.ts`, `frontend/src/test/renderApp.tsx`, `frontend/src/test/listItems.ts`, `frontend/src/api/lists.test.ts`

**Interfaces:**
- Consumes: the generated `paths` and `components` (Task 2); `BACKEND_DOWN` (`api/chat.ts`).
- Produces:
  - **`api/types.ts`:** `TitleKind`, `TitleItem`, `TitlePage`, `CharacterItem`, `CharacterPage`, `ActorRole`, `ActorItem`, `ActorPage`, `ErrorDetail` from `components["schemas"]`; `TitleParams`, `CharacterParams`, `ActorParams` as `NonNullable<paths["/api/…"]["get"]["parameters"]["query"]>`; and `interface ListPage<Item> { items: Item[]; total: number; offset: number; limit: number }`.
  - **`api/lists.ts`:**
    - `class ListRequestError extends Error` (its message is for people).
    - `fetchTitles(params: TitleParams, signal?: AbortSignal): Promise<TitlePage>`, `fetchCharacters(params: CharacterParams, signal?): Promise<CharacterPage>`, `fetchActors(params: ActorParams, signal?): Promise<ActorPage>`, all through one private `getJson<T>(path, params, signal)`. It builds the query with `URLSearchParams`, leaving out `undefined`, `null` and `""`.
    - Errors: a rejected `fetch` that wasn't aborted, or HTTP 502/504 (Vite's proxy with no backend), throw `ListRequestError(BACKEND_DOWN)`. HTTP 503 throws the body's `detail`, or the "HTTP 503" sentence when the body has none. Any other status throws ``ListRequestError(`The backend answered with HTTP ${status}. Its terminal shows the details.`)``. An abort rethrows as is.
  - **`api/queryClient.ts`:** `makeQueryClient(): QueryClient`, with `defaultOptions.queries` `{ retry: false, staleTime: 5 * 60_000 }` and comments saying why each (Decisions). **`main.tsx`** wraps `<BrowserRouter>` in `<QueryClientProvider client={makeQueryClient()}>`, created once outside the render.
  - **`test/renderApp.tsx`:** `renderApp(path = "/")` renders `<QueryClientProvider client={makeQueryClient()}><MemoryRouter initialEntries={[path]}><App /><CurrentUrl /></MemoryRouter></QueryClientProvider>`. `CurrentUrl` writes `pathname + search` into `<output data-testid="url">`, and `currentUrl(): string` reads it. `ChatPage.test.tsx` uses this `renderApp`.
  - **`test/fakeBackend.ts`:** `FakeBackend` gains `listRequests: URL[]` (each list request, path and query) and `answerList: (url: URL) => ListAnswer` (a test may replace it; default: an empty page), with `type ListAnswer = { status: number; body: unknown } | "down"`. It also exports `listPage<Item>(items: Item[], options?: { total?: number; offset?: number }): ListAnswer` (status 200, `limit` 50, `total` defaulting to `items.length`).
  - **`test/listItems.ts`:** `titleItem(overrides?)` (Copper Falcon, movie, 2008-05-02, phase 1, MCU, cover `https://images.test/copper-falcon.jpg`, not upcoming), `characterItem(overrides?)` (Mira Vale, alias Copper Falcon, MCU, image `https://images.test/mira-vale.jpg`, played by Rowan Pike and Ellis Thorne), `actorRole(overrides?)`, `actorItem(overrides?)` (Jordan Vance, playing Old Rival in 1 title).

- [ ] **Step 1: Add the dependency.** In `frontend/`, `pnpm add --save-exact @tanstack/react-query@5.108.3`. **Expected:** `pnpm why @tanstack/query-core` shows 5.108.3; the install prints only the known openapi-typescript peer warning.

- [ ] **Step 2: Write the failing tests** in `api/lists.test.ts`, stubbing `fetch` with `vi.stubGlobal`:

```ts
test("asks for a page with its parameters and returns the body", async () => {
  const fetch = stubFetch(json(200, page));
  expect(await fetchCharacters({ q: "Mira & co", mcu_only: false, offset: 50, limit: 50 })).toEqual(page);
  expect(fetch.mock.calls[0][0]).toBe("/api/characters?q=Mira+%26+co&mcu_only=false&offset=50&limit=50");
});
test("leaves out parameters with no value", async () => {
  // fetchTitles({ mcu_only: true, kind: null, offset: 0, limit: 50 }) -> "/api/titles?mcu_only=true&offset=0&limit=50"
  // fetchActors({ q: "", offset: 0, limit: 50 })                       -> "/api/actors?offset=0&limit=50"
});
test("says the backend is down when fetch fails or the proxy answers 502", ...);   // both: BACKEND_DOWN
test("shows the database's message for a 503", ...);   // {detail: "Can't connect (…). Is Postgres running? …"} -> that message
test("points at the backend's terminal for any other status", ...);   // 500 -> "The backend answered with HTTP 500. Its terminal shows the details."
```

- [ ] **Step 3: Run them.** `cd frontend && pnpm test`. **Expected:** FAIL (no `api/lists.ts`).

- [ ] **Step 4: Implement** the Interfaces above, and switch `ChatPage.test.tsx` to the shared `renderApp`.

- [ ] **Step 5: Run everything.** `make check && make test`. **Expected:** clean and passing.

---

### Task 4: The shared list parts and the Movies & shows page

**Files:**
- Create: `frontend/src/lists/params.ts`, `frontend/src/lists/format.ts`, `frontend/src/lists/Thumbnail.tsx`, `frontend/src/lists/ListResults.tsx`, `frontend/src/lists/TitlesPage.tsx`, and tests `lists/params.test.ts`, `lists/format.test.ts`, `lists/TitlesPage.test.tsx`
- Modify: `frontend/src/App.tsx` (the `/titles` route and its "Movies & shows" link), `frontend/src/styles.css`

**Interfaces:**
- Consumes: `fetchTitles`, the types, `ListPage` (Task 3); `useSearchParams` (React Router); `useQuery`, `keepPreviousData` (TanStack Query).
- Produces:
  - **`lists/params.ts`:**
    - `PAGE_SIZE = 50`.
    - `pageFrom(params: URLSearchParams): number`: the `page` value when it's a whole number from 1, otherwise 1.
    - `offsetOf(page: number): number`: `(page - 1) * PAGE_SIZE`.
    - `withChanges(params: URLSearchParams, changes: Record<string, string | null>): URLSearchParams`: a copy with each change applied (`null` removes the key), and without `page` unless `page` is one of the changes, so any other change starts again from page 1. `page: "1"` removes it too, keeping URLs short.
  - **`lists/format.ts`:**
    - `formatDate(isoDate: string): string`: `"2008-05-02"` → `"May 2, 2008"`, formatted in UTC so no time zone shifts the day.
    - `kindLabel(title: TitleItem): string`: `"Movie"`, `"Show, season 2"`, or `"Show"` when the season is unknown.
    - `countOf(count: number, one: string, many: string): string`: `"1 title"`, `"3 titles"`.
    - `rangeLabel(page: ListPage<unknown>): string`: `"51–86 of 86"`.
  - **`lists/Thumbnail.tsx`:** `Thumbnail({ src }: { src: string | null })`: an `<img className="thumb" alt="" loading="lazy" referrerPolicy="no-referrer">` (`alt=""`: the name next to it says what it shows), or `<div className="thumb placeholder" aria-hidden="true">` when `src` is null or the image fires `error`.
  - **`lists/ListResults.tsx`:** a generic component, like a SwiftUI view generic over its item type:
    - `ListResults<Item>({ query, label, page, emptyText, itemKey, renderItem, onPage })`. `query` is a `UseQueryResult<ListPage<Item>>`; `label` is the list's accessible name ("Titles"); `renderItem` returns the inside of one `<li className="row">`.
    - **First load:** `<p className="list-status">Loading…</p>`.
    - **Error:** a `role="alert"` box with the error's message and a "Try again" button (`query.refetch()`).
    - **No match:** `emptyText`.
    - **A page past the end:** ``Nothing on page ${page}.`` and a "Go to the first page" button (`onPage(1)`).
    - **Rows:** `rangeLabel`, then `<ul aria-label={label}>`, dimmed with `aria-busy` while the next page loads over the previous one.
    - **The pager,** only when there's more than one page: Previous, "Page 2 of 2", Next; each button disabled at its end.
  - **`lists/TitlesPage.tsx`:** `TitlesPage()`.
    - **From the URL:** `mcu` (`"all"` turns MCU only off), `kind` (`movie` or `show`, anything else is both), and `page`.
    - **Its query:** key `["titles", params]`, `fetchTitles(params, signal)`, `placeholderData: keepPreviousData`.
    - **The page:** an `<h1>` "Movies & shows"; a checkbox "MCU only"; a radio group "Kind" with All, Movies and Shows; then `ListResults`, with the empty text "No titles match these filters."
    - **A row:** the poster `Thumbnail`; the name, with an "Upcoming" tag when `upcoming`; and one line of details, `kindLabel · date or "Date not announced" · "Phase n" (when known) · continuity`.
  - **`App.tsx`:** a `NavLink` "Movies & shows" to `/titles`, and its route.
  - **`styles.css`:** filter row, rows with a 48×72 px thumbnail (`object-fit: cover`), muted details, the tag, the pager, and the dimmed list while loading.

- [ ] **Step 1: Write the failing tests.**

`lists/params.test.ts`:

```ts
test("pageFrom reads a whole page number from 1, and anything else as page 1", () => {
  for (const [value, page] of [["3", 3], [null, 1], ["abc", 1], ["0", 1], ["-2", 1], ["2.5", 1], ["", 1]] as const) {
    expect(pageFrom(new URLSearchParams(value === null ? "" : `page=${value}`))).toBe(page);
  }
});
test("withChanges applies the changes and starts again from page 1", () => {
  const params = new URLSearchParams("q=mira&page=3");
  expect(withChanges(params, { mcu: "all" }).toString()).toBe("q=mira&mcu=all");
  expect(withChanges(params, { q: null }).toString()).toBe("");
  expect(withChanges(params, { page: "4" }).toString()).toBe("q=mira&page=4");
  expect(withChanges(params, { page: "1" }).toString()).toBe("q=mira");
});
```

`lists/format.test.ts`: `formatDate("2008-05-02") === "May 2, 2008"` (and `"2026-01-01"` stays January 1 whatever `TZ` is); the three `kindLabel` cases; `countOf(1, …)`/`countOf(3, …)`; `rangeLabel({ items: 36 items, total: 86, offset: 50, limit: 50 }) === "51–86 of 86"`.

`lists/TitlesPage.test.tsx` (helpers: `lastRequest(): URL`, the last of `backend.listRequests`; `findRows(): Promise<HTMLElement[]>`, the items of the "Titles" list once it shows):

```ts
test("shows Loading…, then each title's poster, name and details", async () => {
  backend.answerList = () => listPage([titleItem(), titleItem({ ref: "title:show:2", kind: "show", name: "Quiet Town", season: 2, release_date: "2023-10-06", phase: 4, cover_url: null })]);
  renderApp("/titles");
  expect(screen.getByText("Loading…")).toBeTruthy();
  const [falcon, town] = await findRows();
  expect(within(falcon).getByText("Movie · May 2, 2008 · Phase 1 · MCU")).toBeTruthy();
  expect(falcon.querySelector("img")?.getAttribute("src")).toBe("https://images.test/copper-falcon.jpg");
  expect(within(town).getByText("Show, season 2 · Oct 6, 2023 · Phase 4 · MCU")).toBeTruthy();
  expect(screen.getByText("1–2 of 2")).toBeTruthy();
});
test("asks for MCU titles of both kinds, 50 at a time, by default", ...);
// lastRequest(): pathname "/api/titles", mcu_only "true", no kind, offset "0", limit "50"
test("unticking MCU only asks for every continuity, from page 1", ...);
// renderApp("/titles?page=2"); click "MCU only" -> mcu_only "false", offset "0"; currentUrl() === "/titles?mcu=all"
test("the Movies and Shows choices ask for that kind", ...);
// click radio "Shows" -> kind "show"; click "All" -> no kind
test("an upcoming title and an undated one say so", ...);
// titleItem({ release_date: "2026-12-18", upcoming: true }) -> "Upcoming" and "Dec 18, 2026";
// titleItem({ release_date: null, upcoming: true }) -> "Date not announced"
test("a missing or broken poster shows the placeholder", ...);
// cover_url null -> no <img>, a .placeholder; with a URL, fireEvent.error(img) -> .placeholder instead of the <img>
test("Next and Previous move through the pages", ...);
// total 86: "1–50 of 86", "Page 1 of 2", Previous disabled; Next -> offset "50", "51–86 of 86", Next disabled,
// currentUrl() === "/titles?page=2"; Previous -> offset "0"
test("a page past the end offers the first page, and a page that isn't a number is page 1", ...);
// "/titles?page=9" with total 86, no items -> "Nothing on page 9."; "Go to the first page" -> offset "0";
// "/titles?page=abc" -> the first request has offset "0"
test("says when no titles match", ...);   // total 0 -> "No titles match these filters."
test("says the backend is down, and Try again asks again", ...);
// answerList "down" -> BACKEND_DOWN in the list's alert; answerList = a page; "Try again" -> the row appears
test("shows the database's message when Postgres is down", ...);
// { status: 503, body: { detail: "Can't connect (…). Is Postgres running? Start it with `brew services start postgresql@18`." } }
```

- [ ] **Step 2: Run them.** `pnpm test`. **Expected:** FAIL.

- [ ] **Step 3: Implement** the Interfaces above. Comments: `useSearchParams` as the page's state (like `@SceneStorage`, but in the address); `useQuery`'s key as the cache's key (each set of filters is cached on its own, so Back shows it at once); `keepPreviousData` keeping the old rows on screen while the next page loads.

- [ ] **Step 4: Run everything.** `make check && make test`. **Expected:** clean and passing.

---

### Task 5: The Characters page and the search box

**Files:**
- Create: `frontend/src/lists/SearchBox.tsx`, `frontend/src/lists/CharactersPage.tsx`, `frontend/src/lists/CharactersPage.test.tsx`
- Modify: `frontend/src/App.tsx` (the `/characters` route and its "Characters" link), `frontend/src/styles.css`

**Interfaces:**
- Consumes: Task 4's parts; `fetchCharacters` (Task 3).
- Produces:
  - **`lists/SearchBox.tsx`:**
    - `SEARCH_DELAY_MS = 300`.
    - `SearchBox({ label, value, onSearch }: { label: string; value: string; onSearch: (text: string) => void })`: an `<input type="search" aria-label={label} maxLength={100}>`.
    - **What's typed** is its own state. 300 ms after the last change it calls `onSearch(text.trim())`, unless that's already `value`.
    - **The timer** is set with `window.setTimeout` in an effect that depends only on `[text, value]`; it calls `onSearch` through `useEffectEvent`, so a re-render (an answer streaming on the chat) doesn't restart the wait. The effect's cleanup clears the timer, so leaving the page drops a search that wasn't sent. `window.setTimeout`, not `setTimeout`: with Node's types in the project, `setTimeout` returns Node's `Timeout`, not a number.
    - **When `value` changes from outside** (Back, or the header link clearing the search), the box shows it: the component keeps the last `value` it saw in state and resets `text` during render when they differ (React's documented pattern for this; an effect that sets state is refused by the React Hooks lint rules).
    - **Comment:** like Combine's `.debounce(for:)` on a text field's publisher.
  - **`lists/CharactersPage.tsx`:** `CharactersPage()`.
    - **From the URL:** `q`, `mcu` and `page`.
    - **The page:** an `<h1>` "Characters"; a `SearchBox` labelled "Search characters", whose search replaces the current history entry (`setSearchParams(…, { replace: true })`) and goes back to page 1; a "MCU only" checkbox; and `ListResults` with the empty text `No characters match “${q}”.` when searching, "No characters match these filters." otherwise.
    - **A row:** the image `Thumbnail`; the name, with the alias after it in muted type; the continuity, muted, when it isn't MCU; and "Played by Rowan Pike, Ellis Thorne", when anyone is listed.
  - **`App.tsx`:** a `NavLink` "Characters" to `/characters`, and its route.

- [ ] **Step 1: Write the failing tests** in `lists/CharactersPage.test.tsx`:

```ts
test("shows each character's image, name, alias and who played them", ...);
// characterItem() -> "Mira Vale", "Copper Falcon", "Played by Rowan Pike, Ellis Thorne", img src https://images.test/mira-vale.jpg
test("sends one search after typing stops, and starts again from page 1", async () => {
  renderApp("/characters?page=3");
  const box = await screen.findByRole("searchbox", { name: "Search characters" });
  fireEvent.change(box, { target: { value: "m" } });
  fireEvent.change(box, { target: { value: "mira " } });
  await waitFor(() => expect(lastRequest().searchParams.get("q")).toBe("mira"));
  expect(backend.listRequests.filter((url) => url.searchParams.has("q"))).toHaveLength(1);
  expect(lastRequest().searchParams.get("offset")).toBe("0");
  expect(currentUrl()).toBe("/characters?q=mira");
});
test("says when no character matches the search", ...);   // q "zzz", total 0 -> "No characters match “zzz”."
test("unticking MCU only asks for every continuity, and a character outside the MCU names it", ...);
// mcu_only "false"; characterItem({ continuity: "Old Falcon Trilogy", is_mcu: false }) -> "Old Falcon Trilogy" shown
test("the box shows the URL's search, and the header link clears it", ...);
// renderApp("/characters?q=mira") -> box value "mira"; click link "Characters" -> box value "", request without q
test("leaving the page drops a search that wasn't sent yet", ...);
// type "mira", at once click link "Movies & shows"; wait 400 ms; currentUrl() === "/titles"; no request has q
```

- [ ] **Step 2: Run them.** `pnpm test`. **Expected:** FAIL.

- [ ] **Step 3: Implement** the Interfaces above.

- [ ] **Step 4: Run everything.** `make check && make test`. **Expected:** clean and passing; the lint rules accept `SearchBox` without disabling any.

---

### Task 6: The Actors page

**Files:**
- Create: `frontend/src/lists/ActorsPage.tsx`, `frontend/src/lists/ActorsPage.test.tsx`
- Modify: `frontend/src/App.tsx` (the `/actors` route and its "Actors" link), `frontend/src/styles.css`

**Interfaces:**
- Consumes: Task 4's parts, `SearchBox` (Task 5), `fetchActors` (Task 3).
- Produces:
  - **`lists/ActorsPage.tsx`:** `ActorsPage()`.
    - **From the URL:** `q` and `page`.
    - **The page:** an `<h1>` "Actors"; a `SearchBox` labelled "Search actors"; and `ListResults`, empty text `No actors match “${q}”.` or "No actors yet.", rows keyed by name.
    - **A row:** the name; the characters, comma-separated, each followed by its continuity in parentheses when it isn't MCU and by a muted "(recast)" when `recast`; and the count: ``in ${countOf(n, "title", "titles")}``, or ``in up to ${…}`` when any role is recast, or "no titles listed" for 0.
    - **The upper bound's hover text:** "A role was recast. The data doesn't say which actor played it in which title, so this counts every title of the role."
  - **`App.tsx`:** a `NavLink` "Actors" to `/actors`, and its route.

- [ ] **Step 1: Write the failing tests** in `lists/ActorsPage.test.tsx`:

```ts
test("shows each actor's characters and how many titles they're in", ...);
// actorItem() -> "Jordan Vance", "Old Rival", "in 1 title"
test("a recast role is marked, and makes the count an upper bound", ...);
// characters [actorRole({ name: "Mira Vale", recast: true })], title_count 3 -> "(recast)", "in up to 3 titles", with the hover text
test("a role outside the MCU names its continuity", ...);   // "Mira Vale (Old Falcon Trilogy)"
test("searches by name, and says when nobody matches", ...);   // q "zzz" in the request; total 0 -> "No actors match “zzz”."
```

- [ ] **Step 2: Run them.** `pnpm test`. **Expected:** FAIL.

- [ ] **Step 3: Implement** the Interfaces above.

- [ ] **Step 4: Run everything.** `make check && make test`. **Expected:** clean and passing.

---

### Task 7: The chat and the health banner above the pages

**Files:**
- Create: `frontend/src/health/HealthBanner.tsx`, `frontend/src/App.test.tsx`
- Move: `frontend/src/chat/useHealth.ts` → `frontend/src/health/useHealth.ts` (`git mv`, unchanged apart from imports)
- Modify: `frontend/src/App.tsx`, `frontend/src/chat/useChat.ts`, `frontend/src/chat/ChatPage.tsx`, `frontend/src/chat/ChatPage.test.tsx`, `frontend/src/styles.css`

**Interfaces:**
- Consumes: `useChat`, `Chat` (`chat/useChat.ts`), `useHealth`, `Health`, the pages (Tasks 4–6).
- Produces:
  - **`chat/useChat.ts`:** `Chat` gains `draft: string` and `setDraft: (text: string) => void` (the question being typed), so the text survives a visit to another page.
  - **`health/HealthBanner.tsx`:** `HealthBanner({ result, onRecheck })` and `healthProblems(result)`, moved out of `ChatPage`; the first line now reads "Something the MCU Guide needs isn't working:".
  - **`chat/ChatPage.tsx`:** `ChatPage({ chat, health }: { chat: Chat; health: Health })`: no hooks of its own for the chat or health; the composer uses `chat.draft`; no banner (the App shows it). Everything else as in stage 6.
  - **`App.tsx`:**
    - **State:** `App()` calls `useChat()` and `useHealth()` once. A comment says why: the routes come and go, the App stays, so the conversation and an answer on its way live here (like state owned by a SwiftUI `App` rather than by one screen).
    - **The header:** `NavLink`s Chat (`end`), Movies & shows, Characters, Actors. While `chat.pending`, the Chat link shows `<span className="busy" title="An answer is being written">●</span>`.
    - **Below the header:** `<HealthBanner>`, then `<Routes>` with `/` → `<ChatPage chat={chat} health={health} />`, `/titles`, `/characters`, `/actors` and `*` → `NotFound`.
  - **`ChatPage.test.tsx`:** the banner's new first line.

- [ ] **Step 1: Write the failing tests** in `App.test.tsx` (reusing `ask` and `done` from a small shared helper, or copied):

```ts
test("an answer keeps streaming while a list page is open, and the chat is still there when you come back", async () => {
  renderApp("/");
  ask("When did Copper Falcon come out?");
  backend.send({ type: "answer_delta", text: "Copper Falcon came out" });
  await screen.findByText("Copper Falcon came out");
  fireEvent.click(screen.getByRole("link", { name: /Characters/ }));
  await screen.findByRole("heading", { name: "Characters" });
  backend.send({ type: "answer_delta", text: " in 2008." });
  backend.send(done({ answer: "Copper Falcon came out in 2008." }));
  fireEvent.click(screen.getByRole("link", { name: /Chat/ }));
  expect(await screen.findByText("Copper Falcon came out in 2008.")).toBeTruthy();
  expect(screen.getByText("When did Copper Falcon come out?")).toBeTruthy();
  expect(backend.lastSignal?.aborted).toBe(false);
});
test("the Chat link shows that an answer is being written", ...);
// after ask: within(link "Chat").getByTitle("An answer is being written"); after done: gone
test("a question being typed is still there after visiting a list page", ...);
// type into "Question" without sending; go to "Actors" and back; the box still holds the text
test("the health banner shows on the list pages too", ...);
// installFakeBackend({ health: report with Ollama down }); renderApp("/titles") -> "Something the MCU Guide needs isn't working:"
```

- [ ] **Step 2: Run them.** `pnpm test`. **Expected:** the new tests FAIL; the banner-wording chat tests fail until Step 3.

- [ ] **Step 3: Implement** the Interfaces above.

- [ ] **Step 4: Run everything.** `make check && make test`. **Expected:** clean; every stage 6 chat test still passes unchanged apart from the wording and `renderApp`.

---

### Task 8: README and CI

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - **`README.md`:**
    - **The intro** mentions the three list pages.
    - **A new section "List pages",** after "Chat in the browser":
      - the four links in the header;
      - what each page shows, and its filters and search (contains, not typo-tolerant);
      - that the state is in the address, so Back and reload keep it;
      - that images load straight from their hosts (Cloudinary, Marvel, TMDB), with a grey box when missing;
      - "in up to N titles" for recast roles;
      - that the chat keeps answering while you browse;
      - `make types` after an API change, as before.
    - **The plans list** gains plan 7.
  - **CI:** no workflow change. The backend's "OpenAPI schema is up to date" and the frontend's "Types are up to date" steps already cover the new routes, and `pnpm install --frozen-lockfile` installs the new package.

- [ ] **Step 1: Write the README changes.**
- [ ] **Step 2: Run each workflow's commands by hand:** `make check-backend test-backend`; `cd backend && uv run mcu-guide openapi | diff -u ../frontend/src/api/openapi.json -`; in `frontend/`, `pnpm install --frozen-lockfile && pnpm lint && pnpm typecheck && pnpm test && pnpm types && git diff --exit-code src/api/schema.d.ts`. **Expected:** all pass, both diffs empty.
- [ ] **Step 3: Read the README section against the pages** after Task 9, and fix any difference.

---

### Task 9: Try it in the browser

Not code. Run it the way the owner will, and write down what happened for the reading guide.

- [ ] **Step 1:** `preview_start` the `backend` and `frontend` configurations; open `http://localhost:5173/titles`.
- [ ] **Step 2: Movies & shows.**
  - MCU only on and off, then Movies and Shows: check the counts against the database (86 MCU titles, 135 in all).
  - Page to the end: the 6 upcoming and 3 undated titles are last, with their tags.
  - Count the grey placeholders, and confirm in the network panel that the images load from their own hosts.
- [ ] **Step 3: Characters.** A search by name ("stark") and by alias ("widow"); a search with no result ("zzzz"); MCU only off; the last page.
- [ ] **Step 4: Actors.** A search ("norton": the recast mark and "up to"); a search with no result; an actor without a `people` row ("idris"); the last page.
- [ ] **Step 5: Chat across pages.** Ask a question; while it answers, open Characters and come back. Check that the answer finished and was never stopped: the backend's log shows no cancel, and the Chat link's ● disappears when it's done.
- [ ] **Step 6: Stop the backend;** on each list page, check the message and that Try again works once the backend runs again.
- [ ] **Step 7:** Fix what's wrong (test-first for code), then repeat the affected steps.

---

### Task 10: Whole-branch review

- [ ] **Step 1:** One fresh reviewer, on the most capable model, reads the whole branch against this plan and the spec (superpowers:requesting-code-review). It reports Critical, Important and Minor findings with file and line.
- [ ] **Step 2:** Fix the Critical and Important ones, test-first; list the Minor ones in the reading guide as fixed or deferred.
- [ ] **Step 3:** `make check && make test`. Confirm nothing the agent runs changed: `git diff --stat 636d446 -- backend/src/mcu_guide/agent backend/src/mcu_guide/services` shows only `services/lists.py` (new) and the `services/__init__.py` docstring. Then no eval is needed; otherwise run `make eval ARGS="--repeat 5"` in the background and compare with 80/135.

## Execution notes

Written during execution (2026-12-07). Built inline (superpowers:executing-plans), test-first, with one fresh whole-branch review at the end.

- **Differs from the plan:**
  - **The list router comes after the chat and health routes,** so `openapi.json` only gains lines.
  - **The three request-parameter types are written out** (`NonNullable<paths["/api/titles"]["get"]["parameters"]["query"]>`), not made by a generic helper: TypeScript can't index `paths[Path]["get"]` for a generic `Path`.
  - **The kind test expected a new request after going back to "All".** With data fresh for 5 minutes, that's a cache hit with no request; the test now checks the radio, two requests in all, and that the first had no kind.
  - **Previous and Next scroll the list's top into view.** The pager sits under 50 rows; without it, Next lands at the bottom of the new page.
  - **The pager follows the page whose rows are on screen,** and is disabled while the next one loads, so it never reads "Page 2 of 2" over page 1's dimmed rows, and a double click can't skip a page.
  - **The search box keeps a trailing space you just typed.** It shows an outside change of the search (Back, the header link) only when it differs from the box's trimmed text; otherwise its own search of "mira" coming back would turn "mira " into "mira" while you type.
  - **`variant`, not in the plan** (below).
  - **Tests the plan didn't list:** an abort passes through `fetchTitles` as it is; a variant on both pages; the banner's re-check; a held-back answer in the fake backend.
- **Task 9's live check** (database `mcu_guide_stage7`):
  - **Movies & shows:** 86 MCU titles (44 movies, 42 shows) and 135 in all (75, 60). The MCU list ends with the dated upcoming titles, then Blade and Daredevil: Born Again season 3 (no date); the full list ends with X-Men '97 season 3. Page 1's 13 grey boxes are exactly its 13 titles without a cover (the Netflix shows); no image failed. Images came from `res.cloudinary.com`, `cdn.marvel.com` and `image.tmdb.org`.
  - **Characters:** 312 MCU, 377 in all; "stark" finds Tony Stark, "widow" Natasha Romanoff and Yelena Belova. **Actors:** 359; "norton" reads "Bruce Banner (recast) · in up to 12 titles"; Idris Elba (no `people` row) is listed.
  - **Chat across pages:** an answer kept streaming while Characters was open (the Chat link's ● went away after 9 s); back on Chat, the answer, sources and stats were there, and the backend logged no cancel.
  - **Backend stopped:** each list page showed the backend-down sentence with Try again, which worked once the backend ran again.
- **Task 9 found two bugs, both fixed test-first:**
  - **Rows that looked like one character listed twice** ("Yelena Belova · Black Widow · Played by Florence Pugh", twice). MCUAPI keeps a character's variants from other universes as characters of their own with the same name: 27 names, 58 rows. No service exposed `variant_of` or `multiverse_designation`. Character rows and an actor's roles now carry `variant` (the universe, "Unknown" when MCUAPI doesn't say, `null` otherwise); Characters tags the row "Earth-838 variant" or "Variant", Actors writes it in the role's parentheses. Cost: one nullable field in two API models.
  - **The banner stayed on "Can't reach the MCU Guide backend"** after the backend was started again and the list below it recovered (TanStack Query asks a failed list again when the tab comes back into view, and on Try again). While the banner shows a problem, `useHealth` now checks again whenever a list gets an answer. Cost: while only Ollama is down (the lists work), each list load adds one `/api/health` request.
- **Final review (Fable, fresh context):** no Critical or Important findings, nine Minor. It ran `make check` and `make test`, read-only SQL on `mcu_guide_stage7`, and requests to the running backend (`q=%`, `q=_` and `q=\` each find nothing; a search of only spaces is no search).
  - **Fixed, at the owner's request, test-first:**
    - **A hand-typed 20-digit `?page=`** asked for an offset past Postgres's 64-bit `OFFSET`: HTTP 500 and a Try again that couldn't work. `pageFrom` now reads 1 to 999,999 only (anything else is page 1), and the API refuses an offset over a billion with 422.
    - **A false "No characters match “stark”."** could show while a search loaded, because the empty answer kept on screen was the previous search's. The list now says "Loading…" until the new answer arrives.
  - **Deferred:**
    - Benedict Cumberbatch's Actors row lists "Stephen Strange (Variant)" twice: Defender and Sinister Strange differ only by alias, which an actor's role doesn't carry. He's the only actor affected today.
    - A hand-typed `?q=%00` gives HTTP 500 (Postgres text can't hold NUL); a hand-typed `?q=` over 100 characters gives a 422 that the page words as "Its terminal shows the details".
    - The database handler words every `OperationalError` as "Can't connect", and without `pool_pre_ping` the first request after a Postgres restart may fail once (Try again works). The engine setup predates this stage.
    - "The Punisher: One Last Kill" reads "Show, season 0" (MCUAPI's season for a special).
    - Spec §9 still says `/api/people`; the README's example `/characters?q=thor&page=2` would show an empty page; the note above that browsers upgrade the one `http://` cover holds only on an HTTPS page; SQL `trim` removes spaces only, where `split_played_by` strips all whitespace (same result on today's data).
    - The Chat link's ● and the recast explanation are only in hover text, out of reach for keyboard and touch.
  - **Not changed (rulings):** the chat's sources list both Loki records the same way (the agent's tools don't know variants; changing them needs a full eval); with the backend down, the banner and the list say the same sentence; MCUAPI's variant data is odd in places (the Earth-616 Charles Xavier is the variant), and the pages show it as it is.
- **No eval:** `git diff --stat 636d446 -- backend/src/mcu_guide/agent backend/src/mcu_guide/services` shows only the `services/__init__.py` docstring, besides the new `services/lists.py`.
- **After the commit: Wikipedia lead images as covers** (the owner's request, after seeing the grey boxes on the Netflix shows):
  - **Trial first, read-only:** 36 titles have no MCUAPI cover (14 MCU shows, 18 other shows, 4 movies). Asking Wikipedia for their articles' lead images found 34 with `pilicense=any`, and only 1 with the default `pilicense=free`: posters are non-free images that Wikipedia uses under fair use.
  - **Built test-first:** `article()` now also asks for the lead image (`prop=…|pageimages`, `pithumbsize=200`, `pilicense=any`) in the same request, so the wiki run makes no extra requests. Migration 0004 adds `wiki_articles.lead_image_url`; `upsert_articles` writes it and clears it when the article loses its image. `list_titles` joins the article and uses `cover_url`, or else the lead image. The API and the frontend didn't change (`make types`: no diff). The fake Wikimedia shows a lead image only to a request with `pilicense=any`, so a test fails if that parameter goes.
  - **Live, on `mcu_guide_stage7`:** `make migrate wiki` took 195 s (0 unmatched; 10 chunks changed on Wikipedia and were embedded again). 126 of 129 articles have a lead image. On Movies & shows, page 1's 13 grey boxes are now the Netflix posters, all loaded; over all 135 titles, 34 show a Wikipedia poster and 2 stay grey (the untitled X-Men film has no article; the Daredevil: Born Again season 3 article has no image). Images come from `thumb.wikimedia.org`, or `upload.wikimedia.org` when the poster is already that small.
  - **Rulings:** the posters are hotlinked, as MCUAPI's are, and never copied (the README says so under "Data and secrets"); `pilicense=any` is what makes this work at all. Only the list uses the fallback; the agent's tools don't carry covers. No eval: the agent's tools, prompts and chunking didn't change.
  - **Upgrading a database:** `make migrate wiki` is a full wiki run. Besides the lead images, it brings the article text up to date and embeds the chunks that changed (10 in the live run above), so the agent then reads newer text than the 80/135 eval did. The README says so.
- **PR #7 review** (a fresh reviewer, after the poster commit): no serious findings; one minor bug and four nits, all fixed at the owner's request ("Fix all five"), test-first where code changed:
  - **The lists hung on "Loading…" once the browser reported being offline.** TanStack Query's default `networkMode: "online"` holds every request back after the window's `offline` event, though the backend is on the same computer. `makeQueryClient` now sets `networkMode: "always"`. Red→green: `the list still asks the backend while the browser says it's offline`.
  - **The header link let a search through that hadn't gone out yet,** when the address had no search: typing "mira" on `/characters` and clicking Characters within 300 ms still searched. A link to the address you're on makes a new visit with a new location `key` at the same address; `SearchBox` now starts fresh then. Not `key={location.key}` on the box: its own search makes a new visit too, and remounting would drop the focus and a trailing space while typing. Red→green: `the header link drops a search that wasn't sent yet, also before any search`; a guard test checks that ticking MCU only while typing keeps the text.
  - **No second try when an MCUAPI cover failed to load.** The titles endpoint now sends both addresses: `cover_url` (MCUAPI's) and `lead_image_url` (the Wikipedia article's), and `Thumbnail` takes a `fallback` it shows when there's no `src` or it fails, before the grey box. `make types` adds the one field. Red→green: `test_a_title_has_its_mcuapi_cover_and_its_wikipedia_articles_lead_image`, `test_titles_lists_mcu_titles_by_default`, `a poster that's missing or doesn't load gives way to the Wikipedia image`.
  - **`make migrate wiki` also refreshes the text** (see "Upgrading a database" above): now in the README and the PR description.
  - **Real names in a page test:** `CharactersPage.test.tsx` searched for "Tony Stark"; it now finds the catalog's invented "Town Mayor".
