# MCU Guide — Plan 6: Chat in the browser

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chat with the agent in the browser. A streaming chat endpoint and a health endpoint in FastAPI, and a chat page in a new Vite + React + TypeScript app that shows the answer as it is written, the steps behind it, its sources, and clear errors.

**Architecture:**
- **The backend runs the same turn as `make chat`.** `POST /api/chat` takes the conversation as question/answer pairs plus the new question, builds the same `TurnRunner` the terminal chat uses, and sends the agent's own events (`step`, `answer_delta`, `done`) as server-sent events, plus one API-only `error` event. Nothing in `backend/src/mcu_guide/agent/` changes.
- **A worker thread owns each turn.** The loop is blocking code (database, Ollama), so a worker thread runs it and hands each event to the async response. When the stream ends early (the tab closes, Stop, New chat), the worker closes the turn after its current step, the way Ctrl-C does in the terminal: the model call and the database session end.
- **The frontend reads the stream with plain `fetch`** and a small SSE parser. A pure reducer holds the chat (the browser keeps the conversation; nothing is saved). Types for requests, events and the health report are generated from FastAPI's OpenAPI schema, and CI fails if they are stale.

**Tech Stack:** Python 3.14 (uv), FastAPI 0.165.0 with its built-in SSE (`fastapi.sse.EventSourceResponse`), uvicorn 0.54.0, the stage 3–5 agent; Node 26, pnpm 11.3, Vite 8.3, React 19.3, React Router 8.5, TypeScript 6.0 (strict), ESLint 10 with typescript-eslint, Vitest 5 with jsdom and Testing Library, openapi-typescript 7.13.

**Spec:** `docs/superpowers/specs/2026-12-01-mcu-guide-design.md`. This plan covers design stage 6 (§14): §9's `POST /api/chat` and `GET /api/health` and the generated TypeScript types; §10's Conversation (the browser keeps it, the backend trims it); §12's Chat row and the chat stream read with `fetch`; §13's frontend checks and CI. React Router is set up now; TanStack Query, the list endpoints and the three list pages are stage 7. Plans 1–5 built stages 1–5. This branch starts from `fa273b4`, the head of PR #5 (in review), and is rebased onto `main` before any PR if PR #5 changes before it merges.

## Global Constraints

- **The owner doesn't write code; they learn by reviewing it.** Explicit, readable code; type hints everywhere (`make check`: ruff, strict mypy, ESLint, strict TypeScript); short comments for a non-obvious "why", with a Swift or SwiftUI comparison where a React or Python idea is new (state, effects, async streams).
- **No commits, pushes or PRs** unless the owner asks. This overrides "commit after each task" in the skills. Work stays in the worktree branch `claude/stage-6-chat-188ea8`. A PR, when asked for, targets `main`.
- **Nothing in `agent/` changes.** The API reuses `run_turn`, `TurnRunner` and `event_payload`. If a task finds it must change `agent/`, it stops and says so: that needs a full eval (`make eval ARGS="--repeat 5"`, compared with 80/135).
- **Databases:** `mcu_guide_stage6` (a copy of `mcu_guide_stage5`) and `mcu_guide_stage6_test`, set in the git-ignored `.env`. Never write to `mcu_guide` or another stage's databases.
- **Tests never need Ollama or the network.** Backend tests use `FakeChatModel`, `FakeEmbedder`, `httpx.MockTransport` and the invented catalog. Frontend tests replace `fetch` with a fake backend. Invented names only ("Copper Falcon", "Mira Vale").
- **Never commit Wikipedia text, MCUAPI records or model answers that quote them.** The committed `openapi.json` and `schema.d.ts` hold only our own API's shape.
- **Dependencies:** exact versions, each released at least two weeks before 2026-12-04, as listed in Task 1 and Task 5. No others without the owner's OK.
- **Docker Desktop must not be used.** Never put the owner's name or email in requests to outside services.
- **Local only:** the backend listens on `127.0.0.1:8000`, the Vite dev server on `localhost:5173`, which forwards `/api` to the backend.

## Review Focus

1. **The tab closes, or Stop or New chat is pressed, in the middle of an answer.**
   - **Expected:** the backend stops the turn after its current step and closes it (the model call and the database session end). The page drops the turn from the history it sends next time; New chat clears the page.
   - **Tests:** `test_closing_the_stream_early_closes_the_turn` (Task 2); `Stop ends the answer and keeps it out of the history`, `New chat in the middle of an answer stops the request and clears the page` (Task 7).
2. **Ollama stops in the middle of an answer**, after part of the text is shown.
   - **Expected:** an `error` event with the model error's own message ("Start it with `brew services start ollama`"). The page keeps the partial text, shows the message under it, and leaves the turn out of the next request's history.
   - **Tests:** `test_a_model_error_becomes_an_error_event` (Task 2); `an error event keeps the partial answer, shows the message, and leaves the turn out of the history` (Task 7).
3. **The stream stops without a `done` event** (the backend is killed, or the connection breaks).
   - **Expected:** the turn says the connection broke. It never stays on "Thinking…".
   - **Test:** `a stream that ends without done says the connection broke` (Task 7).
4. **Chunks split anywhere:** an event split across two reads, a multi-byte character (é, —) split across two reads, keep-alive comments between events.
   - **Expected:** every event arrives whole and in order, characters intact, keep-alives ignored.
   - **Tests:** `joins an event split across chunks`, `ignores keep-alive comments and other fields` (Task 5, `sse.test.ts`); `posts the request and yields each event, even when chunks split an event or a character` (Task 5, `chat.test.ts`).
5. **Sending again while an answer is pending, or sending a blank question.**
   - **Expected:** nothing is sent. Enter does nothing while the answer is pending (the button reads Stop), and a blank question can't be sent.
   - **Test:** `Enter sends, Shift+Enter adds a line, and a blank or second question isn't sent` (Task 6).

## Decisions

The plan's rulings, where the spec or the brief left the call to the builder. Each says what it costs if it's wrong.

- **FastAPI's built-in SSE** (`fastapi.sse.EventSourceResponse`), not a hand-written `StreamingResponse` or the `sse-starlette` package.
  - **Why:** it writes the wire format, sends a keep-alive comment (`: ping`) every 15 s while nothing else is sent, and puts the event types into the OpenAPI schema, so TypeScript types can be generated for them.
  - **Cost:** part of the protocol is FastAPI's code, not ours. The keep-alive interval is FastAPI's fixed 15 s.
- **Stopping a turn: a worker thread owns it and closes it after its current step** when the stream ends (`api/stream.py`).
  - **Why:** measured with a probe (FastAPI 0.165.0, uvicorn 0.54.0). A plain generator endpoint left the turn open until garbage collection happened to run, about 4 s later and only because another request arrived. An async endpoint that called `next()` in a thread stopped sending but left the turn running. With the worker and a stop flag, the turn closed right after its in-flight step.
  - **Cost:** a stop lands at the turn's next event: at once while the answer streams; after a few seconds when the model is still reading the prompt or writing a tool call, which Ollama finishes meanwhile.
- **The "thinking" state is the page's own:** "Thinking…" from sending until the first event, then "Looking things up…" while steps arrive and no text has come. The backend's keep-alive is for the connection, not the page. Cost: none.
- **Wire events are the agent's events.** Each event goes out as `event_payload(event)` (`step`, `answer_delta`, `done`, unchanged), plus an API-only `error` event `{type, message}`, because the loop raises errors instead of yielding them.
  - **Schema only:** pydantic models in `api/schemas.py` describe these payloads for OpenAPI. A test pins their fields to the dataclasses in `agent/events.py`, so the two can't drift.
  - **Cost:** a field added to an agent event also needs a line in `schemas.py`. That test fails until it has one.
- **The request:** `{"history": [{"question", "answer"}], "question"}`.
  - **The history** is the finished turns' questions and `done.answer`s, as in the terminal chat. The loop's `trim_history` keeps the last 6, so the backend trims it (spec §10).
  - **The question** must be 1–2,000 characters after trimming spaces, or the request gets a 422. The history has no limit.
  - **Cost:** a question over 2,000 characters is refused. The text box stops at 2,000.
- **Failed and stopped turns are not history**, as in the terminal chat. Cost: after an error, a follow-up can't refer to the failed question.
- **An unexpected error mid-turn** (a bug, the database gone) is logged with its traceback in the backend's terminal, and the page gets the `error` event "The backend failed while answering (OperationalError). Its terminal shows the details." Cost: the page doesn't show the traceback.
- **Health:** `GET /api/health` answers 200 when every check passes and 503 when one fails, with the same body either way.
  - **The checks, in order:**
    1. **Database:** it connects, its schema is current, and it has titles.
    2. **Ollama:** `GET /api/tags`, with a 3 s timeout.
    3. **Chat model** and **Embedding model:** each is in Ollama's list.
  - **Every failed check says how to fix it.**
  - **Cost:** none for the page, which reads the body for both codes.
- **The page checks health** when it loads, after a failed answer, and when "Check again" is pressed, and shows a banner only when something fails. It never blocks sending. Cost: a problem that starts in the middle of a chat shows up at the next failed answer.
- **Generated types:**
  - `uv run mcu-guide openapi` writes FastAPI's schema to `frontend/src/api/openapi.json`, and `openapi-typescript` turns it into `frontend/src/api/schema.d.ts`. `make types` runs both.
  - Both files are committed, so the owner can read the API's contract and CI can type-check without the backend. CI fails when either is stale.
  - `api/types.ts` gives the generated types short names, and builds the `ChatEvent` union from the four event types.
  - **Cost:** a backend schema change needs `make types` before pushing.
- **Dev setup: Vite forwards `/api` to `http://127.0.0.1:8000`,** so the page and the API share one origin and no CORS setup is needed. `mcu-guide serve` listens on `127.0.0.1:8000` with no options.
  - **Production build:** there's none to serve: the owner runs both dev servers (`make serve`, `make web`).
  - **Cost:** another port means editing two constants.
- **Chat state is a `useReducer` with a pure reducer** (`chat/chatState.ts`), the same idea as a Swift struct with one `mutating func apply(_ action:)`. The hook around it (`useChat`) does the fetching. Cost: more lines than `useState`, but the reducer is tested without React.
- **Steps:** a native `<details>` element per answer, closed by default, with the summary "Steps (n)".
  - **Each step** shows the tool, its arguments as compact JSON, its summary and its time.
  - **A failed step** (`ok: false`, including the loop's refusals of unseen refs) is marked "↻" in a muted colour, with the hover text "This call didn't work. The agent read why and carried on." That is always true: after any failed call the loop asks the model again.
  - **Cost:** a real tool failure also looks like a retry. Its summary still says what went wrong.
- **Answer text is plain text** (line breaks kept) with `**bold**` rendered as bold, and nothing else.
  - **Measured on the latest eval** (270 answers): 62 use bold, 60 use "- " or numbered lists, which read fine as plain text, and none use headings.
  - **Cost:** any other Markdown (a link, a table) shows its raw characters. A Markdown library can come later.
- **Sources:** under each finished answer.
  - **Each source** shows its label, with its ref in small grey type. A Wikipedia passage's label links to its article.
  - **The credit** "Plot text from Wikipedia, CC BY-SA 4.0" (linking to the licence) appears when a Wikipedia passage is among the sources.
  - **Cost:** none.
- **Stop:** the Send button reads Stop while an answer is pending. It is the browser's Ctrl-C. Cost: one more button state.
- **An empty chat shows the three design example questions as buttons.** A click asks it. Cost: none.
- **A new turn scrolls into view when it's asked;** the page doesn't follow the text while it streams, so reading above isn't interrupted. Cost: a long answer streams below the fold.
- **Styling:** one plain CSS file with colour variables, light or dark from the system setting, one centred column. No CSS framework. Cost: none.
- **Versions:**
  - **Exact pins, each at least two weeks old:** for example fastapi 0.165.0, not 0.165.1 (one day old), and uvicorn 0.54.0, not 0.55.0.
  - **TypeScript 6.0.3, not 7.0:** typescript-eslint 8.73 supports TypeScript below 6.1.
  - **openapi-typescript 7.13** declares TypeScript 5 as its peer. With 6.0.3 it generates correct types (checked on a schema shaped like ours), but `pnpm install` prints a peer warning.
  - **Cost:** that warning on every install.
- **Fewer test packages:** no `@testing-library/user-event` and no `jest-dom`. Tests use Testing Library's `fireEvent` and plain `expect`. Cost: tests read slightly less naturally.
- **Starlette's `TestClient` runs on the `httpx` the backend already has.** Starlette 1.10 prefers a new `httpx2` package and warns about `httpx`; pytest silences that one warning. Cost: when Starlette drops `httpx`, `httpx2` becomes a dev dependency.
- **React Router in its plain declarative form** (`<BrowserRouter>`, `<Routes>`): one route `/` and a "Page not found" catch-all. A header has the app's name and a Chat link; stage 7 adds three routes and links. Cost: none.
- **Make targets:**
  - **New:** `make serve`, `make web` and `make types`.
  - **Both halves:** `make check` and `make test` now cover the backend and the frontend.
  - **One half:** `check-backend`, `test-backend`, `check-frontend` and `test-frontend` run one side, for CI.
- **`.claude/launch.json`** lists `make serve` and `make web`, so the Claude app's built-in browser can start them. It is committed with the stage. Cost: a file only the Claude app reads.

---

## File structure

```
Makefile                                   # + serve, web, types; check/test cover both halves (modify)
README.md                                  # + "Chat in the browser" (modify)
.claude/launch.json                        # backend (make serve) and frontend (make web)
.github/workflows/backend.yml              # check-backend, test-backend, openapi.json up to date (modify)
.github/workflows/frontend.yml             # lint, types, tests, schema.d.ts up to date
backend/
  pyproject.toml                           # + fastapi, uvicorn; pytest filterwarnings (modify, + uv.lock)
  src/mcu_guide/
    api/__init__.py                        # what the API is
    api/schemas.py                         # request, event and health models: the API's contract
    api/stream.py                          # stream_turn: a turn in a worker thread, as events
    api/health.py                          # the four health checks
    api/app.py                             # create_app: the two routes
    cli.py                                 # + make_turn_runner, serve, openapi (modify)
  tests/
    test_api_schemas.py, test_api_stream.py, test_api_health.py, test_api_app.py
    test_cli.py                            # + serve, openapi (modify)
frontend/
  package.json, pnpm-lock.yaml, index.html, vite.config.ts, tsconfig.json, eslint.config.js
  src/
    main.tsx                               # React root, router
    App.tsx                                # header, routes, NotFound
    styles.css
    api/openapi.json                       # generated (make types)
    api/schema.d.ts                        # generated (make types)
    api/types.ts                           # short names for the generated types
    api/sse.ts                             # SseParser: text in, complete event data out
    api/chat.ts                            # streamChat: fetch + reader -> events
    api/health.ts                          # fetchHealth
    chat/chatState.ts                      # Turn, chatReducer, historyOf
    chat/useChat.ts                        # the reducer + streaming + abort
    chat/useHealth.ts                      # health result + recheck
    chat/ChatPage.tsx                      # page: top bar, health banner, turns, composer
    chat/TurnView.tsx                      # one turn: status, steps, answer, sources, stats
    test/fakeBackend.ts                    # fake fetch for /api/health and /api/chat
    api/sse.test.ts, api/chat.test.ts, chat/ChatPage.test.tsx
```

---

### Task 1: Backend dependencies and the API's contract

**Files:**
- Modify: `backend/pyproject.toml` (+ `uv.lock`)
- Create: `backend/src/mcu_guide/api/__init__.py`, `backend/src/mcu_guide/api/schemas.py`, `backend/tests/test_api_schemas.py`

**Interfaces:**
- Consumes: `ToolStep`, `AnswerDelta`, `TurnDone`, `Source`, `AgentEvent`, `event_payload` (`agent/events.py`).
- Produces in `api.schemas` (pydantic models, all fields required unless a default is shown):
  - `MAX_QUESTION_CHARS = 2000`
  - `ChatTurn`: `question: str`, `answer: str`.
  - `ChatRequest`: `history: list[ChatTurn] = []`, `question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_CHARS)]`.
  - `ChatSource`: `ref: str`, `label: str`, `url: str | None = None`.
  - `StepEvent`: `type: Literal["step"]`, then `ToolStep`'s fields (`round: int`, `tool: str`, `arguments: dict[str, Any]`, `summary: str`, `ok: bool`, `duration_ms: int`).
  - `AnswerDeltaEvent`: `type: Literal["answer_delta"]`, `text: str`.
  - `DoneEvent`: `type: Literal["done"]`, then `TurnDone`'s fields, with `sources: list[ChatSource]`.
  - `ErrorEvent`: `type: Literal["error"]`, `message: str`.
  - `ChatEvent = Annotated[StepEvent | AnswerDeltaEvent | DoneEvent | ErrorEvent, Field(discriminator="type")]`
  - `to_chat_event(event: AgentEvent) -> ChatEvent`: validates `event_payload(event)` with a module-level `TypeAdapter(ChatEvent)`.
  - `HealthCheck`: `name: str`, `ok: bool`, `message: str` (what was found, or what is wrong and how to fix it).
  - `HealthReport`: `ok: bool`, `chat_model: str` (the configured name, for the page header), `checks: list[HealthCheck]`.

- [ ] **Step 1: Add the dependencies.** In `backend/`, run `uv add "fastapi==0.165.0" "uvicorn==0.54.0"`. In `[tool.pytest.ini_options]` add `filterwarnings = ["ignore:Using `httpx` with `starlette.testclient` is deprecated"]`, with a comment saying why (see Decisions).
  - **Expected:** `uv sync` succeeds; `uv run python -c "import fastapi.sse"` works.

- [ ] **Step 2: Write the failing tests** in `tests/test_api_schemas.py`. Reuse the sample events of `tests/test_terminal.py` (copy `STEP`, `DONE`, `WIKI_SOURCE`; don't import across test modules).

```python
def test_wire_events_have_the_agent_events_fields() -> None:
    pairs = [(StepEvent, ToolStep), (AnswerDeltaEvent, AnswerDelta), (DoneEvent, TurnDone)]
    for model, event_class in pairs:
        assert set(model.model_fields) == {"type"} | {f.name for f in fields(event_class)}
    assert set(ChatSource.model_fields) == {f.name for f in fields(Source)}

def test_to_chat_event_keeps_every_value() -> None:
    done = replace(DONE, sources=(TITLE_SOURCE, WIKI_SOURCE))
    for event in [STEP, AnswerDelta("In 2008."), done]:
        wire = json.loads(to_chat_event(event).model_dump_json())
        assert wire == json.loads(json.dumps(event_payload(event)))

def test_chat_request_trims_and_limits_the_question() -> None:
    assert ChatRequest(question="  When?  ").question == "When?"
    assert ChatRequest(question="When?").history == []
    for bad in ["", "   ", "x" * (MAX_QUESTION_CHARS + 1)]:
        with pytest.raises(ValidationError):
            ChatRequest(question=bad)
```

- [ ] **Step 3: Run them.** `cd backend && uv run pytest tests/test_api_schemas.py -v`. **Expected:** FAIL (`mcu_guide.api` doesn't exist).

- [ ] **Step 4: Implement** `api/__init__.py` (a docstring: the HTTP API for the browser; it calls the same agent and services in-process) and `api/schemas.py`. The module docstring says these models are the API's contract, that the event models only describe `event_payload`'s output for OpenAPI, and why a test pins them to `agent/events.py`.

- [ ] **Step 5: Run the tests and the checks.** `uv run pytest tests/test_api_schemas.py -v && cd .. && make check`. **Expected:** PASS, clean.

---

### Task 2: A turn as an async event stream that stops when the browser leaves

**Files:**
- Create: `backend/src/mcu_guide/api/stream.py`, `backend/tests/test_api_stream.py`

**Interfaces:**
- Consumes: `to_chat_event`, `ChatEvent`, `ErrorEvent` (Task 1); `AgentEvent` (`agent/events.py`); `ChatModelError` (`agent/model.py`).
- Produces in `api.stream`:
  - `UNEXPECTED_ERROR = "The backend failed while answering ({name}). Its terminal shows the details."`
  - `async def stream_turn(turn: Generator[AgentEvent]) -> AsyncIterator[ChatEvent]`:
    - Starts a daemon `threading.Thread` that iterates `turn` inside `with closing(turn):` and hands each event to an `asyncio.Queue` with `loop.call_soon_threadsafe(queue.put_nowait, item)`. After the last event it hands over an end marker; an exception is handed over as the item itself.
    - Yields `to_chat_event(event)` for each event, in order.
    - A `ChatModelError` becomes `ErrorEvent(type="error", message=str(error))`, and the stream ends.
    - Any other `Exception` is logged with `logger.error(..., exc_info=error)` and becomes `ErrorEvent(message=UNEXPECTED_ERROR.format(name=type(error).__name__))`, and the stream ends.
    - `finally:` sets a `threading.Event` stop flag, with no `await` (cancellation may be in progress). The worker checks the flag after each event and returns, so `closing` closes the turn.
    - If the event loop is already closed when the worker hands over an item (`RuntimeError` from `call_soon_threadsafe`, at server shutdown), the worker stops quietly.
  - The module docstring explains the thread with a Swift comparison (a blocking job on a background queue that posts each result back to the main actor), and why the stop flag (measured, see Decisions).

- [ ] **Step 1: Write the failing tests** in `tests/test_api_stream.py`. They drive `stream_turn` with `asyncio.run`, no HTTP. A helper `collect(turn) -> list[ChatEvent]` runs `[event async for event in stream_turn(turn)]`.

```python
def scripted_turn(items: list[AgentEvent | Exception], closed: threading.Event) -> Generator[AgentEvent]:
    try:
        for item in items:
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        closed.set()

def test_events_stream_in_order_and_end_after_done() -> None:
    closed = threading.Event()
    events = collect(scripted_turn([STEP, AnswerDelta("In 2008."), DONE], closed))
    assert [event.type for event in events] == ["step", "answer_delta", "done"]
    assert closed.wait(1)

def test_a_model_error_becomes_an_error_event() -> None:
    error = ChatModelError("Ollama is not reachable at http://localhost:11434. Start it with `brew services start ollama`.")
    events = collect(scripted_turn([AnswerDelta("Partly"), error], threading.Event()))
    assert [event.type for event in events] == ["answer_delta", "error"]
    assert events[-1] == ErrorEvent(type="error", message=str(error))

def test_an_unexpected_error_becomes_a_generic_error_event_and_is_logged(caplog) -> None:
    events = collect(scripted_turn([RuntimeError("boom")], threading.Event()))
    assert events == [ErrorEvent(type="error", message=UNEXPECTED_ERROR.format(name="RuntimeError"))]
    assert any(record.exc_info and "boom" in str(record.exc_info[1]) for record in caplog.records)

def test_closing_the_stream_early_closes_the_turn() -> None:
    closed = threading.Event()
    produced = 0

    def endless() -> Generator[AgentEvent]:
        nonlocal produced
        try:
            while True:
                time.sleep(0.01)
                produced += 1
                yield AnswerDelta("more ")
        finally:
            closed.set()

    async def first_then_leave() -> None:
        stream = stream_turn(endless())
        await anext(stream)
        await stream.aclose()   # what the server does when the browser goes away

    asyncio.run(first_then_leave())
    assert closed.wait(1)
    assert produced < 10          # stopped after its current step, not at the end

def test_the_turn_runs_outside_the_event_loop_thread() -> None:
    threads: list[int] = []

    def turn() -> Generator[AgentEvent]:
        threads.append(threading.get_ident())
        yield DONE

    collect(turn())
    assert threads and threads[0] != threading.get_ident()
```

- [ ] **Step 2: Run them.** `uv run pytest tests/test_api_stream.py -v`. **Expected:** FAIL (no module).

- [ ] **Step 3: Implement `stream_turn`** as in Interfaces. The worker function is a private module function (`_run_turn`), not a closure, so the stop rule reads in one place.

- [ ] **Step 4: Run the tests and the checks.** `uv run pytest tests/test_api_stream.py -v && cd .. && make check`. **Expected:** PASS, clean. Run the file three times in a row, to catch a flaky thread test.

---

### Task 3: Health checks

**Files:**
- Create: `backend/src/mcu_guide/api/health.py`, `backend/tests/test_api_health.py`

**Interfaces:**
- Consumes: `HealthCheck`, `HealthReport` (Task 1); `schema_problem` (`db/schema_version.py`); `Title` (`db/models.py`); `Settings`.
- Produces in `api.health`:
  - `OLLAMA_TIMEOUT_S = 3.0`
  - `check_database(engine: Engine) -> HealthCheck` (name `"Database"`):
    - ok: `f"Connected. {count} titles."`
    - can't connect (`sqlalchemy.exc.OperationalError`): `f"Can't connect ({first line of the error}). Is Postgres running? Start it with \`brew services start postgresql@18\`."`
    - outdated schema: `schema_problem(engine)`'s text.
    - no titles: ``"The database has no titles yet. Run `make import wiki`."``
  - `check_ollama(http: httpx.Client, base_url: str, chat_model: str, embed_model: str) -> list[HealthCheck]`: three checks, named `"Ollama"`, `"Chat model"`, `"Embedding model"`, from one `GET {base_url}/api/tags`.
    - Ollama ok: `f"Running at {base_url}."`; unreachable (`httpx.TransportError`): ``f"Not reachable at {base_url}. Start it with `brew services start ollama`."``; another status: `f"Answered HTTP {status} at {base_url}."`
    - a model in the list: `f"{name} is pulled."`; missing: ``f"{name} isn't pulled. Run `ollama pull {name}`."``; Ollama not ok: `"Can't check while Ollama is down."`
    - Matching compares the configured name with each `models[].name`, reading a name without a tag as `name:latest` (Ollama's own rule).
  - `health_report(engine: Engine, http: httpx.Client, settings: Settings) -> HealthReport`: the four checks in order; `ok` only when all pass; `chat_model=settings.chat_model`.

- [ ] **Step 1: Write the failing tests** in `tests/test_api_health.py`. Ollama is faked with `httpx.Client(transport=httpx.MockTransport(handler))`; a helper `tags(*names)` answers `{"models": [{"name": n, "model": n} for n in names]}`.

```python
def test_database_check_counts_titles(session_factory, engine) -> None:
    seed_catalog(session_factory)
    assert check_database(engine) == HealthCheck(name="Database", ok=True, message="Connected. 6 titles.")

def test_database_check_reports_an_empty_database(session_factory, engine) -> None:
    check = check_database(engine)
    assert not check.ok and "make import wiki" in check.message

def test_database_check_says_how_to_start_postgres_when_unreachable() -> None:
    check = check_database(make_engine("postgresql+psycopg://localhost:1/nothing"))
    assert not check.ok and "brew services start postgresql@18" in check.message

def test_database_check_reports_an_outdated_schema(session_factory, engine, monkeypatch) -> None:
    seed_catalog(session_factory)
    monkeypatch.setattr(health, "schema_problem", lambda engine: "… Run `make migrate` first.")
    assert check_database(engine) == HealthCheck(name="Database", ok=False, message="… Run `make migrate` first.")

def test_ollama_checks_find_both_models() -> None:
    checks = check_ollama(client(tags("qwen3:8b", "nomic-embed-text:v1.5")), URL, "qwen3:8b", "nomic-embed-text:v1.5")
    assert [(c.name, c.ok) for c in checks] == [("Ollama", True), ("Chat model", True), ("Embedding model", True)]

def test_ollama_checks_name_a_missing_model_and_how_to_pull_it() -> None:
    _, chat, embed = check_ollama(client(tags("nomic-embed-text:v1.5")), URL, "qwen3:8b", "nomic-embed-text:v1.5")
    assert chat == HealthCheck(name="Chat model", ok=False, message="qwen3:8b isn't pulled. Run `ollama pull qwen3:8b`.")
    assert embed.ok

def test_ollama_checks_say_how_to_start_ollama_when_unreachable() -> None:
    ollama, chat, embed = check_ollama(refusing_client(), URL, "qwen3:8b", "nomic-embed-text:v1.5")
    assert ollama.message == f"Not reachable at {URL}. Start it with `brew services start ollama`."
    assert chat.message == embed.message == "Can't check while Ollama is down."
    assert not (ollama.ok or chat.ok or embed.ok)

def test_a_model_without_a_tag_matches_latest() -> None:
    _, chat, _ = check_ollama(client(tags("qwen3:latest")), URL, "qwen3", "qwen3:latest")
    assert chat.ok

def test_health_report_is_ok_only_when_every_check_passes(session_factory, engine) -> None:
    seed_catalog(session_factory)
    settings = Settings(chat_model="qwen3:8b", embed_model="nomic-embed-text:v1.5", ollama_base_url=URL)
    good = health_report(engine, client(tags("qwen3:8b", "nomic-embed-text:v1.5")), settings)
    assert good.ok and good.chat_model == "qwen3:8b" and len(good.checks) == 4
    assert not health_report(engine, client(tags("qwen3:8b")), settings).ok
```

`refusing_client()` uses a handler that raises `httpx.ConnectError("refused", request=request)`. Settings in the last test are built with the test module's own subclass that ignores `.env` (as `test_config.py` does), so the worktree's `.env` doesn't leak in.

- [ ] **Step 2: Run them.** `uv run pytest tests/test_api_health.py -v`. **Expected:** FAIL (no module).

- [ ] **Step 3: Implement** `api/health.py` as in Interfaces. Each check catches only the errors it expects; anything else propagates (a bug shows as a 500 with a traceback, not as a "check failed").

- [ ] **Step 4: Run the tests and the checks.** `uv run pytest tests/test_api_health.py -v && cd .. && make check`. **Expected:** PASS, clean.

---

### Task 4: The app, `mcu-guide serve` and `mcu-guide openapi`

**Files:**
- Create: `backend/src/mcu_guide/api/app.py`, `backend/tests/test_api_app.py`
- Modify: `backend/src/mcu_guide/cli.py`, `backend/tests/test_cli.py`, `Makefile`

**Interfaces:**
- Consumes: `stream_turn` (Task 2), `health_report`, `OLLAMA_TIMEOUT_S` (Task 3), the schemas (Task 1), `TurnRunner` (`agent/terminal.py`), `ChatMessage`.
- Produces in `api.app`:
  - `history_messages(turns: Sequence[ChatTurn]) -> list[ChatMessage]`: `ChatMessage("user", question), ChatMessage("assistant", answer)` per turn, in order.
  - `create_app(run_turn: TurnRunner, check_health: Callable[[], HealthReport]) -> FastAPI` (title `"MCU Guide"`, version `"0.1.0"`). The routes are closures over the two arguments, so the dependencies are plain arguments (no FastAPI `Depends`):
    - `POST /api/chat` (`response_class=EventSourceResponse`): `async def chat(request: ChatRequest) -> AsyncIterator[ChatEvent]`: builds `run_turn(history_messages(request.history), request.question)` and yields everything from `stream_turn(...)`, inside `async with aclosing(stream_turn(turn)) as events:`. Why `aclosing`: an `async for` that is left early doesn't close the generator it reads, so without it a stop that reaches the endpoint while it waits at its own `yield` would leave `stream_turn` (and the turn) open until garbage collection.
    - `GET /api/health` (`responses={503: {"model": HealthReport, "description": "Something the chat needs isn't working."}}`): `def health(response: Response) -> HealthReport`: sets `response.status_code = 503` when `not report.ok`.
- Produces in `cli`:
  - `make_turn_runner(session_factory: sessionmaker[Session], embedder: Embedder, model: ChatModel) -> TurnRunner`: the closure `chat_command` has today, moved out unchanged; `chat_command` uses it.
  - `SERVE_HOST = "127.0.0.1"`, `SERVE_PORT = 8000`
  - `serve_command(settings: Settings) -> int`: like `chat_command` (schema check first, returns 1 with "Run `make migrate` first" when outdated), plus an Ollama `httpx.Client` from `build_ollama_http(settings)` for the health check; calls `run_server(create_app(...), SERVE_HOST, SERVE_PORT)`, and closes the model, embedder, HTTP client and engine afterwards.
  - `run_server(app: FastAPI, host: str, port: int) -> None`: `uvicorn.run(app, host=host, port=port)`. "The tests replace this function."
  - `build_ollama_http(settings: Settings) -> httpx.Client`: `httpx.Client(timeout=OLLAMA_TIMEOUT_S)`. "The tests replace this function."
  - `openapi_schema() -> str`: `json.dumps(create_app(_not_running, _not_running).openapi(), indent=2) + "\n"`, where `_not_running(*args: object) -> NoReturn` raises if called (building the schema calls neither). `openapi_command() -> int` prints it.
  - Sub-commands `serve` ("Serve the chat API for the web app on http://127.0.0.1:8000.") and `openapi` ("Print the API's OpenAPI schema (for `make types`)."). The module docstring lists both.
- Produces in `Makefile`: `serve: cd backend && uv run mcu-guide serve`, with a `##` comment like the others.

- [ ] **Step 1: Write the failing tests.**

`tests/test_api_app.py`. Helpers in the file: `ScriptedRunner(script)`, a `TurnRunner` that records each `(list(history), question)` in `calls` and yields its script; `client(runner=ScriptedRunner([DONE]), report=GOOD) -> TestClient` around `create_app(runner, lambda: report)`; `GOOD`, a passing `HealthReport`. `sse_events(text) -> list[dict]` reads every `data:` line as JSON.

```python
def test_chat_streams_the_turns_events_as_server_sent_events() -> None:
    response = client(ScriptedRunner([STEP, AnswerDelta("In 2008."), DONE])).post("/api/chat", json={"question": "When?"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert [event["type"] for event in sse_events(response.text)] == ["step", "answer_delta", "done"]

def test_chat_passes_the_history_as_question_and_answer_messages() -> None:
    runner = ScriptedRunner([DONE])
    client(runner).post("/api/chat", json={"history": [{"question": "Q1", "answer": "A1"}], "question": " Q2 "})
    assert runner.calls == [([ChatMessage("user", "Q1"), ChatMessage("assistant", "A1")], "Q2")]

def test_chat_refuses_an_empty_or_too_long_question() -> None:
    runner = ScriptedRunner([DONE])
    for question in ["  ", "x" * (MAX_QUESTION_CHARS + 1)]:
        assert client(runner).post("/api/chat", json={"question": question}).status_code == 422
    assert runner.calls == []

def test_health_answers_200_when_ok_and_503_with_the_same_report_when_not() -> None:
    good = HealthReport(ok=True, chat_model="qwen3:8b", checks=[HealthCheck(name="Database", ok=True, message="Connected. 6 titles.")])
    bad = good.model_copy(update={"ok": False})
    assert client(report=good).get("/api/health").status_code == 200
    response = client(report=bad).get("/api/health")
    assert response.status_code == 503 and HealthReport.model_validate(response.json()) == bad

def test_the_openapi_schema_describes_the_chat_events() -> None:
    schema = create_app(ScriptedRunner([]), lambda: GOOD).openapi()
    assert {"StepEvent", "AnswerDeltaEvent", "DoneEvent", "ErrorEvent", "ChatRequest", "HealthReport"} <= set(schema["components"]["schemas"])
    assert "text/event-stream" in schema["paths"]["/api/chat"]["post"]["responses"]["200"]["content"]
```

`tests/test_cli.py`:

```python
def test_cli_serve_answers_through_the_real_loop(monkeypatch, session_factory) -> None:
    seed_catalog(session_factory)
    monkeypatch.setenv("DATABASE_URL", get_settings().test_database_url)
    model = FakeChatModel([call_tool("get_title", title="Copper Falcon Returns"), FakeReply("In 2010.")])
    monkeypatch.setattr(cli, "build_chat_model", lambda settings: model)
    monkeypatch.setattr(cli, "build_embedder", lambda settings: FakeEmbedder(dimensions=3))
    monkeypatch.setattr(cli, "build_ollama_http", lambda settings: ollama_listing_every_model(settings))
    served: list[tuple[FastAPI, str, int]] = []
    monkeypatch.setattr(cli, "run_server", lambda app, host, port: served.append((app, host, port)))

    assert main(["serve"]) == 0
    app, host, port = served[0]
    assert (host, port) == ("127.0.0.1", 8000)
    with TestClient(app) as http:
        events = sse_events(http.post("/api/chat", json={"question": "When did Copper Falcon Returns come out?"}).text)
        health = http.get("/api/health")
    assert [e["type"] for e in events][0] == "step" and events[0]["tool"] == "get_title"
    assert "".join(e["text"] for e in events if e["type"] == "answer_delta") == "In 2010."
    assert events[-1]["type"] == "done" and "title:movie:2" in [s["ref"] for s in events[-1]["sources"]]
    assert health.status_code == 200 and health.json()["checks"][0]["message"] == "Connected. 6 titles."

def test_cli_openapi_prints_the_schema(capsys) -> None:
    assert main(["openapi"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert {"/api/chat", "/api/health"} <= set(schema["paths"])
```

Also add `"serve"` to the parameter list of `test_cli_refuses_to_run_on_an_outdated_schema`. `sse_events` and `ollama_listing_every_model` (a `MockTransport` client whose `/api/tags` lists `settings.chat_model` and `settings.embed_model`) live in a small `tests/fakes/http_api.py` shared by both files.

- [ ] **Step 2: Run them.** `uv run pytest tests/test_api_app.py tests/test_cli.py -v`. **Expected:** the new tests FAIL; the old CLI tests still pass.

- [ ] **Step 3: Implement** `api/app.py`, the `cli.py` changes and the `serve` make target, as in Interfaces.

- [ ] **Step 4: Run the whole suite and the checks.** `cd .. && make check && cd backend && uv run pytest -q`. **Expected:** clean; 458 + the new tests pass.

- [ ] **Step 5: Smoke-run it.** `make serve` in the background, then `curl -s localhost:8000/api/health` and `curl -sN -X POST localhost:8000/api/chat -H 'content-type: application/json' -d '{"question":"Who directed Iron Man?"}'`. **Expected:** a health report with four passing checks; `data:` lines ending with a `done` event. Stop the server.

---

### Task 5: The frontend project and its stream client

**Files:**
- Create: `frontend/package.json`, `frontend/pnpm-lock.yaml`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/eslint.config.js`, `frontend/src/api/openapi.json`, `frontend/src/api/schema.d.ts`, `frontend/src/api/types.ts`, `frontend/src/api/sse.ts`, `frontend/src/api/chat.ts`, `frontend/src/api/health.ts`, `frontend/src/api/sse.test.ts`, `frontend/src/api/chat.test.ts`
- Modify: `Makefile`

**Interfaces:**
- Consumes: `mcu-guide openapi` (Task 4).
- Produces:
  - **`package.json`:** `"private": true`, `"type": "module"`, `"packageManager": "pnpm@11.3.0"`, `"engines": {"node": ">=26"}`. Scripts: `dev` (`vite`), `build` (`tsc --noEmit && vite build`), `lint` (`eslint .`), `typecheck` (`tsc --noEmit`), `test` (`vitest run`), `types` (`openapi-typescript src/api/openapi.json -o src/api/schema.d.ts`).
  - **Dependencies, exact versions** (`pnpm add --save-exact`):
    - `react` 19.3.1, `react-dom` 19.3.1, `react-router` 8.5.2;
    - dev: `vite` 8.3.8, `@vitejs/plugin-react` 6.3.0, `typescript` 6.0.3, `@types/react` 19.3.0, `@types/react-dom` 19.3.0, `eslint` 10.15.0, `typescript-eslint` 8.73.0, `eslint-plugin-react-hooks` 7.1.1, `vitest` 5.1.1, `jsdom` 31.0.0, `@testing-library/react` 16.3.3, `@testing-library/dom` 10.4.2, `openapi-typescript` 7.13.0.
  - **`tsconfig.json`:** one config, `strict`, `noUncheckedIndexedAccess`, `noUnusedLocals`, `noUnusedParameters`, `noFallthroughCasesInSwitch`, `noEmit`, `jsx: "react-jsx"`, `module: "ESNext"`, `moduleResolution: "bundler"`, `target: "ES2022"`, `lib: ["ES2023", "DOM", "DOM.Iterable"]`, `types: ["vite/client"]`; includes `src` and `vite.config.ts`.
  - **`vite.config.ts`:** the React plugin; `server: { port: 5173, strictPort: true, proxy: { "/api": "http://127.0.0.1:8000" } }`; `test: { environment: "jsdom" }` (with `/// <reference types="vitest/config" />`).
  - **`eslint.config.js`:** `tseslint.config()` with `tseslint.configs.recommendedTypeChecked` (it catches promises nobody awaits) and `reactHooks.configs.flat.recommended`, `parserOptions.projectService: true`; ignores `dist` and `src/api/schema.d.ts`.
  - **`api/types.ts`:** `ChatRequest`, `ChatTurn`, `ChatSource`, `StepEvent`, `AnswerDeltaEvent`, `DoneEvent`, `ErrorEvent`, `HealthReport`, `HealthCheck` as `components["schemas"][...]`, and `type ChatEvent = StepEvent | AnswerDeltaEvent | DoneEvent | ErrorEvent`.
  - **`api/sse.ts`:** `class SseParser { push(text: string): string[] }`: returns the `data` of every event completed by `text` (lines of one event joined with `"\n"`; one leading space after `data:` dropped). Comment lines (`:`) and other fields are ignored; `\r\n` counts as `\n`.
  - **`api/chat.ts`:**
    - `BACKEND_DOWN = "Can't reach the MCU Guide backend. Start it with \`make serve\`, then ask again."`
    - `class ChatRequestError extends Error` (its message is for people).
    - `async function* streamChat(request: ChatRequest, signal: AbortSignal): AsyncGenerator<ChatEvent>`: `POST /api/chat` with JSON; reads `response.body.pipeThrough(new TextDecoderStream())` and yields `JSON.parse` of each payload from an `SseParser`. A rejected `fetch` (not aborted) and HTTP 502 or 504 (Vite's proxy, when the backend is down) throw `ChatRequestError(BACKEND_DOWN)`; HTTP 422 throws ``ChatRequestError(`The question wasn't accepted: ${detail[0].msg}.`)``; any other status throws ``ChatRequestError(`The backend answered with HTTP ${status}. Its terminal shows the details.`)``. An abort rethrows the `AbortError`. A comment compares the loop with Swift's `for try await line in bytes.lines`.
  - **`api/health.ts`:** `type HealthResult = { kind: "report"; report: HealthReport } | { kind: "unreachable"; message: string }` and `fetchHealth(): Promise<HealthResult>`: 200 and 503 give the report from the body; anything else, or a rejected `fetch`, gives `{ kind: "unreachable", message: BACKEND_DOWN }`.
  - **`Makefile`:**
    - `web` (`cd frontend && pnpm install --frozen-lockfile && pnpm dev`)
    - `types` (`cd backend && uv run mcu-guide openapi > ../frontend/src/api/openapi.json` then `cd frontend && pnpm types`)
    - `check-backend` (today's `check`), `check-frontend` (`pnpm lint && pnpm typecheck`), `check: check-backend check-frontend`
    - `test-backend` (today's `test`), `test-frontend` (`pnpm test`), `test: test-backend test-frontend`

- [ ] **Step 1: Create the project.** Write `package.json`, `tsconfig.json`, `vite.config.ts` and `eslint.config.js` by hand (no template, so nothing unused comes along), then add the dependencies with `pnpm add --save-exact ...` and `pnpm add --save-exact -D ...` in `frontend/`. Run `make types`.
  - **Expected:** `pnpm install` finishes with only the openapi-typescript peer warning; `src/api/schema.d.ts` has `StepEvent` and `HealthReport` under `components.schemas`.

- [ ] **Step 2: Write the failing tests.**

`api/sse.test.ts`:

```ts
test("returns each complete event's data", () => {
  expect(new SseParser().push('data: {"a":1}\n\ndata: {"b":2}\n\n')).toEqual(['{"a":1}', '{"b":2}']);
});
test("joins an event split across chunks", () => {
  const parser = new SseParser();
  expect(parser.push('data: {"type":"answer_')).toEqual([]);
  expect(parser.push('delta","text":"Hi"}\n')).toEqual([]);
  expect(parser.push("\n")).toEqual(['{"type":"answer_delta","text":"Hi"}']);
});
test("ignores keep-alive comments and other fields", () => {
  expect(new SseParser().push(": ping\n\nevent: x\nid: 1\ndata: {}\n\n")).toEqual(["{}"]);
});
test("joins multi-line data with newlines", () => {
  expect(new SseParser().push("data: a\ndata: b\n\n")).toEqual(["a\nb"]);
});
test("accepts CRLF line endings", () => {
  expect(new SseParser().push("data: {}\r\n\r\n")).toEqual(["{}"]);
});
```

`api/chat.test.ts`, with `vi.stubGlobal("fetch", ...)` returning a `Response` around a `ReadableStream` of the given `Uint8Array` chunks:

```ts
test("posts the request and yields each event, even when chunks split an event or a character", async () => {
  const bytes = new TextEncoder().encode(
    'data: {"type":"answer_delta","text":"Mira — é"}\n\n: ping\n\ndata: {"type":"answer_delta","text":"!"}\n\n');
  const fetch = stubFetchWithChunks([bytes.slice(0, 40), bytes.slice(40, 45), bytes.slice(45)]); // 45 is inside "—"
  const events = await collect(streamChat({ history: [], question: "Who?" }, new AbortController().signal));
  expect(events).toEqual([{ type: "answer_delta", text: "Mira — é" }, { type: "answer_delta", text: "!" }]);
  expect(fetch).toHaveBeenCalledWith("/api/chat", expect.objectContaining({ method: "POST" }));
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ history: [], question: "Who?" });
});
test("says the backend is down when fetch fails or the proxy answers 502", ...);   // both reject with BACKEND_DOWN
test("explains a refused question", ...);   // 422 {detail:[{msg:"String should have at most 2000 characters"}]}
test("fetchHealth reads the report for 200 and 503, and says unreachable otherwise", ...);
```

Pick the split point by searching the bytes for the first byte of "—" and cutting one byte after it, rather than trusting a hand-counted index.

- [ ] **Step 3: Run them.** `cd frontend && pnpm test`. **Expected:** FAIL (no modules).

- [ ] **Step 4: Implement** `types.ts`, `sse.ts`, `chat.ts`, `health.ts`, and the Makefile targets.

- [ ] **Step 5: Run everything.** `make check && make test`. **Expected:** backend and frontend both clean and passing.

---

### Task 6: The chat page: a conversation that streams

**Files:**
- Create: `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/styles.css`, `frontend/src/chat/chatState.ts`, `frontend/src/chat/useChat.ts`, `frontend/src/chat/ChatPage.tsx`, `frontend/src/chat/TurnView.tsx`, `frontend/src/test/fakeBackend.ts`, `frontend/src/chat/ChatPage.test.tsx`

**Interfaces:**
- Consumes: `streamChat`, `ChatRequestError` (Task 5), the types (Task 5).
- Produces:
  - **`chat/chatState.ts`** (no React):
    - `type TurnStatus = "pending" | "done" | "failed" | "stopped"`
    - `interface Turn { id: number; question: string; steps: StepEvent[]; answer: string; sources: ChatSource[]; status: TurnStatus; error: string | null; done: DoneEvent | null }`
    - `interface ChatState { turns: Turn[]; nextId: number }`, `initialChatState`
    - `type ChatAction = { type: "asked"; question: string } | { type: "received"; event: ChatEvent } | { type: "ended" } | { type: "failed"; message: string } | { type: "stopped" } | { type: "reset" }`
    - `CONNECTION_LOST = "The connection to the backend broke before the answer was finished."`
    - `chatReducer(state: ChatState, action: ChatAction): ChatState`:
      - `asked` appends a pending turn.
      - `received`, `ended`, `failed` and `stopped` change only the last turn, and only while it is pending: `step` appends; `answer_delta` appends its text; `done` sets `answer`, `sources` and `done` and makes it `done`; `error` makes it `failed` with the message; `ended` makes it `failed` with `CONNECTION_LOST`; `failed` uses its message; `stopped` makes it `stopped`.
      - `reset` returns `initialChatState`.
    - `historyOf(turns: Turn[]): ChatTurn[]`: `{question, answer}` of the `done` turns.
  - **`chat/useChat.ts`:** `useChat(): { turns: Turn[]; pending: boolean; ask(question: string): Promise<TurnStatus>; stop(): void; newChat(): void }`.
    - `ask` builds the request from `historyOf(turns)`, dispatches `asked`, and runs `streamChat` with a new `AbortController` kept in a ref. It dispatches `received` per event unless the controller was aborted meanwhile, and `ended` when the stream closes. A thrown `ChatRequestError` dispatches `failed` with its message; any other error (not an abort) dispatches `failed` with `CONNECTION_LOST`. It resolves with how the turn ended.
    - `stop` aborts and dispatches `stopped`; `newChat` aborts and dispatches `reset`. An effect aborts the request when the page unmounts.
    - Comments compare `useReducer` with a Swift struct's `mutating func` and the effect's cleanup with a SwiftUI `.task` being cancelled when its view goes away.
  - **`chat/TurnView.tsx`:** `TurnView({ turn }: { turn: Turn })`: the question; then, while pending, "Thinking…" (no steps and no text yet) or "Looking things up…" (steps but no text yet); the steps as `<details>` with summary `Steps (n)`, each `✓` or `↻` (title "This call didn't work. The agent read why and carried on."), tool, compact JSON arguments, summary without its leading `"error: "`, and `${duration_ms} ms`; the answer (`trimStart()`, `**bold**` as `<strong>`, `white-space: pre-wrap`); when done, the sources (label, linked when it has a URL, ref in `<code>`; the credit "Plot text from Wikipedia, CC BY-SA 4.0" linking `https://creativecommons.org/licenses/by-sa/4.0/` when any ref starts with `wiki:`); and a stats line `"2 tool rounds · 5.1 s · prompt 1,301 tokens"` (`"1 tool round"`, or `"no tools used"` when `tool_calls` is 0; seconds with one decimal; the token count with `toLocaleString("en-US")`; the prompt part only when `prompt_tokens` isn't null).
  - **`chat/ChatPage.tsx`:** `ChatPage()`: a top bar with "New chat"; the turns; when there are none, "Ask anything about the MCU, or try one of these:" and three buttons with the design examples ("What should I watch before Endgame, in story order?", "What happens to Wanda across her appearances?", "Who plays Loki, and what else is he in?"); a composer: a `<textarea>` (label "Question", placeholder "Ask about Marvel movies and shows…", `maxLength` 2,000) and a Send button. Enter sends, Shift+Enter adds a line; a blank question or a pending answer sends nothing. A new turn is scrolled into view (`scrollIntoView`) when it's asked.
  - **`App.tsx`:** a header with "MCU Guide" and a `NavLink` "Chat"; `<Routes>` with `/` → `ChatPage` and `*` → "Page not found" with a link to the chat. **`main.tsx`:** `createRoot` with `<StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>`.
  - **`test/fakeBackend.ts`:** `installFakeBackend(options?: { health?: HealthReport | "down"; chat?: "down" | { status: number; body: unknown } }): FakeBackend`, which stubs `fetch` with `vi.stubGlobal`. `FakeBackend` has `health: HealthReport | "down"` (a test may change it between checks), `chatRequests: ChatRequest[]`, `healthCalls: number`, `lastSignal: AbortSignal | null`, and the latest chat stream's controls `send(event: ChatEvent)`, `sendText(text: string)`, `end()`. Each `/api/chat` request gets a fresh stream; by default `/api/health` answers 200 with a passing report; `"down"` answers 502 with an empty text body, as Vite's proxy does.

- [ ] **Step 1: Write the failing tests** in `chat/ChatPage.test.tsx`. Each renders `<MemoryRouter><App /></MemoryRouter>` after `installFakeBackend()`, types with `fireEvent.change`, sends with `fireEvent.keyDown(box, { key: "Enter" })`, and waits with `findBy*` after each `send`. `Element.prototype.scrollIntoView` is stubbed in `beforeEach`.

```ts
test("shows the example questions on an empty chat", ...);
// 3 buttons with the design questions; clicking one sends it (chatRequests[0].question).

test("shows Thinking… until the first event arrives", async () => {
  ask("When did Copper Falcon come out?");
  expect(await screen.findByText("Thinking…")).toBeTruthy();
  backend.send(step({ tool: "search" }));
  expect(await screen.findByText("Looking things up…")).toBeTruthy();
  expect(screen.queryByText("Thinking…")).toBeNull();
});

test("streams the answer as deltas arrive", async () => {
  ask("When?");
  backend.send({ type: "answer_delta", text: "Copper Falcon came" });
  expect(await screen.findByText("Copper Falcon came")).toBeTruthy();
  backend.send({ type: "answer_delta", text: " out in **2008**." });
  expect(await screen.findByText("2008", { selector: "strong" })).toBeTruthy();
  expect(screen.queryByText("Looking things up…")).toBeNull();
});

test("lists the steps in a collapsible list and shows a failed step as a retry", async () => {
  ask("When?");
  backend.send(step({ tool: "get_title", ok: false, summary: "error: Not run: title:movie:3 didn't come from a tool result for this question." }));
  backend.send(step({ tool: "search", ok: true, summary: "2 matches" }));
  const details = (await screen.findByText("Steps (2)")).closest("details")!;
  expect(details.open).toBe(false);
  expect(within(details).getByTitle("This call didn't work. The agent read why and carried on.").textContent).toBe("↻");
  expect(within(details).getByText(/^Not run: title:movie:3/)).toBeTruthy();
});

test("shows the sources with the Wikipedia credit after the answer", async () => {
  ask("When?");
  backend.send(done({ sources: [titleSource, wikiSource] }));
  expect((await screen.findByRole("link", { name: wikiSource.label })).getAttribute("href")).toBe(wikiSource.url);
  expect(screen.getByRole("link", { name: "Plot text from Wikipedia, CC BY-SA 4.0" })).toBeTruthy();
  expect(screen.getByText("1 tool round · 2.3 s · prompt 812 tokens")).toBeTruthy();
});
// and a second case: done with only titleSource -> no credit link.

test("sends the earlier questions and answers with a follow-up", async () => {
  ask("When did Copper Falcon come out?");
  backend.send(done({ answer: "In 2008." }));
  await screen.findByText("In 2008.");
  ask("Who directed it?");
  expect(backend.chatRequests[1]).toEqual({
    history: [{ question: "When did Copper Falcon come out?", answer: "In 2008." }], question: "Who directed it?" });
});

test("Enter sends, Shift+Enter adds a line, and a blank or second question isn't sent", ...);
// Shift+Enter -> no request; "   " + Enter -> no request; a question then Enter twice -> one request,
// and the button reads "Stop" while pending.
```

Helpers in the test file:
- `renderApp()` renders `<MemoryRouter><App /></MemoryRouter>`; `ask(text)` changes the "Question" box and presses Enter.
- `step(overrides)` builds a `StepEvent` (round 1, tool "search", arguments `{query: "Copper Falcon"}`, summary "2 matches", ok, 9 ms).
- `done(overrides)` builds a `DoneEvent` (answer "In 2008.", no sources, not incomplete, 1 tool round, 1 tool call, prompt 812 tokens, 2.345 s).
- `titleSource` and `wikiSource` use the invented "Copper Falcon" values of the backend tests.

- [ ] **Step 2: Run them.** `pnpm test`. **Expected:** FAIL.

- [ ] **Step 3: Implement** the files in Interfaces, and `styles.css`: colour variables for light and dark (`prefers-color-scheme`), one column of at most 48rem, the composer sticky at the bottom, muted colour for `↻` steps and refs.

- [ ] **Step 4: Run everything.** `make check && make test`. **Expected:** clean and passing.

- [ ] **Step 5: Look at it.** Start `make serve` and `make web` and open `http://localhost:5173` in the app's browser; ask one question. **Expected:** "Thinking…", steps, streamed text, sources. (Task 9 does the full check.)

---

### Task 7: Errors, health, Stop and New chat

**Files:**
- Create: `frontend/src/chat/useHealth.ts`
- Modify: `frontend/src/chat/ChatPage.tsx`, `frontend/src/chat/TurnView.tsx`, `frontend/src/chat/ChatPage.test.tsx`, `frontend/src/styles.css`

**Interfaces:**
- Consumes: `fetchHealth`, `HealthResult`, `BACKEND_DOWN` (Task 5), `useChat` (Task 6).
- Produces:
  - **`chat/useHealth.ts`:** `useHealth(): { result: HealthResult | null; recheck(): void }`: checks once when the page mounts (`null` while the first check runs).
  - **`ChatPage`** additions:
    - **The banner**, shown when `result` is unreachable or `!result.report.ok`: "Something the chat needs isn't working:", then each failing check as `${name}: ${message}`, or the unreachable message, and a "Check again" button.
    - **The model name** in the top bar from `result.report.chat_model`.
    - **The Stop button:** the Send button reads "Stop" while pending and calls `stop()`. "New chat" calls `newChat()`.
    - **A recheck** after `ask` resolves `"failed"`.
  - **`TurnView`** additions: a failed turn shows its `error` under any partial answer; a stopped turn shows "Stopped." under it.

- [ ] **Step 1: Write the failing tests** (add to `ChatPage.test.tsx`):

```ts
test("shows the health problems with a Check again button", async () => {
  backend = installFakeBackend({ health: report({ ollama: false }) });
  renderApp();
  expect(await screen.findByText(/Ollama: Not reachable at http:\/\/localhost:11434/)).toBeTruthy();
  backend.health = report({ ollama: true });
  fireEvent.click(screen.getByRole("button", { name: "Check again" }));
  await waitFor(() => expect(screen.queryByText(/Ollama: Not reachable/)).toBeNull());
});

test("says the backend is down when it can't be reached", async () => {
  backend = installFakeBackend({ health: "down", chat: "down" });
  renderApp();
  ask("When?");
  expect((await screen.findAllByText(BACKEND_DOWN)).length).toBe(2);   // the turn and the banner
});

test("an error event keeps the partial answer, shows the message, and leaves the turn out of the history", async () => {
  ask("When?");
  backend.send({ type: "answer_delta", text: "Copper Falcon" });
  backend.send({ type: "error", message: "Ollama is not reachable at http://localhost:11434. Start it with `brew services start ollama`." });
  expect(await screen.findByText(/brew services start ollama/)).toBeTruthy();
  expect(screen.getByText("Copper Falcon")).toBeTruthy();
  ask("Again?");
  expect(backend.chatRequests[1]?.history).toEqual([]);
  expect(backend.healthCalls).toBe(2);   // on load, and after the failure
});

test("a stream that ends without done says the connection broke", async () => {
  ask("When?");
  backend.send({ type: "answer_delta", text: "Half" });
  backend.end();
  expect(await screen.findByText(CONNECTION_LOST)).toBeTruthy();
});

test("Stop ends the answer and keeps it out of the history", async () => {
  ask("When?");
  fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
  expect(backend.lastSignal?.aborted).toBe(true);
  expect(await screen.findByText("Stopped.")).toBeTruthy();
  ask("Again?");
  expect(backend.chatRequests[1]?.history).toEqual([]);
});

test("New chat in the middle of an answer stops the request and clears the page", async () => {
  ask("When?");
  backend.send({ type: "answer_delta", text: "Copper" });
  fireEvent.click(await screen.findByRole("button", { name: "New chat" }));
  expect(backend.lastSignal?.aborted).toBe(true);
  expect(screen.queryByText("Copper")).toBeNull();
  expect(screen.getByRole("button", { name: "What should I watch before Endgame, in story order?" })).toBeTruthy();
});

test("a refused question shows why", ...);
// chat: {status: 422, body: {detail: [{msg: "String should have at most 2000 characters"}]}}
// -> "The question wasn't accepted: String should have at most 2000 characters."
```

- [ ] **Step 2: Run them.** `pnpm test`. **Expected:** the new tests FAIL.

- [ ] **Step 3: Implement** the Interfaces above.

- [ ] **Step 4: Run everything.** `make check && make test`. **Expected:** clean and passing.

---

### Task 8: CI, README and launch configuration

**Files:**
- Create: `.github/workflows/frontend.yml`, `.claude/launch.json`
- Modify: `.github/workflows/backend.yml`, `README.md`

**Interfaces:**
- Consumes: the make targets (Tasks 4–5).
- Produces:
  - **`backend.yml`:** `make check-backend` and `make test-backend` instead of `make check` and `make test`, plus a step "OpenAPI schema is up to date": `cd backend && uv run mcu-guide openapi | diff -u ../frontend/src/api/openapi.json -` (on failure the log says "run `make types`").
  - **`frontend.yml`:** on push and pull request; `ubuntu-latest`; `actions/checkout@v7`, `pnpm/action-setup@v6.1.1` (reads `packageManager`; `package_json_file: frontend/package.json`), `actions/setup-node@v7.1.0` (`node-version: 26`, `cache: pnpm`, `cache-dependency-path: frontend/pnpm-lock.yaml`); then in `frontend/`: `pnpm install --frozen-lockfile`, `pnpm lint`, `pnpm typecheck`, `pnpm test`, and "Types are up to date": `pnpm types && git diff --exit-code src/api/schema.d.ts`.
  - **`.claude/launch.json`:** `{"version": "0.0.1", "configurations": [{"name": "backend", "runtimeExecutable": "make", "runtimeArgs": ["serve"], "port": 8000}, {"name": "frontend", "runtimeExecutable": "make", "runtimeArgs": ["web"], "port": 5173}]}`.
  - **`README.md`:**
    - **The intro** says the agent now also answers in the browser.
    - **Prerequisites** gain Node 26 and pnpm (`brew install node pnpm`).
    - **A new section "Chat in the browser":** `make serve` and `make web` in two terminals, then open `http://localhost:5173`; what the page shows (Thinking…, steps with ✓ and ↻, sources and the Wikipedia credit, Stop and New chat, the health banner); that nothing is saved; that `make types` regenerates the frontend's types after an API change.
    - **"Tests and checks"** says `make check` and `make test` cover both halves.
    - **The plans list** gains plans 4–6.

- [ ] **Step 1: Write the files.**
- [ ] **Step 2: Check the workflows locally** as far as possible: run each workflow's commands by hand (`make check-backend test-backend`, the openapi diff, and in `frontend/` the install, lint, typecheck, test and types diff). **Expected:** all pass, and both diffs are empty. The first push confirms the workflows themselves.
- [ ] **Step 3: Read the README section** against what the page really does (after Task 9, fix any difference).

---

### Task 9: Try it in the browser

Not code. Run it the way the owner will, and write down what happened for the reading guide.

- [ ] **Step 1:** `preview_start` the `backend` and `frontend` configurations; open `http://localhost:5173`.
- [ ] **Step 2:** Ask the three design examples, each in a new chat, then one follow-up in the last chat ("Which of those came out first?"). For each, note the time to the first event and to `done`, the steps (any ↻), and the sources.
- [ ] **Step 3:** Press Stop in the middle of an answer; check in the backend's log and `ollama ps` that the model call ended (no tokens generated after the stop). Then New chat in the middle of another answer.
- [ ] **Step 4:** `brew services stop ollama`; ask a question; check the turn's message and the banner; "Check again"; `brew services start ollama`; "Check again" clears the banner.
- [ ] **Step 5:** Stop the backend; ask; check the message.
- [ ] **Step 6:** Fix what's wrong (test-first for code), then repeat the affected steps.

---

### Task 10: Whole-branch review

- [ ] **Step 1:** One fresh reviewer, on the most capable model, reads the whole branch against this plan and the spec (superpowers:requesting-code-review). It reports Critical, Important and Minor findings with file and line.
- [ ] **Step 2:** Fix the Critical and Important ones, test-first; list the Minor ones in the reading guide as fixed or deferred.
- [ ] **Step 3:** `make check && make test`; confirm nothing in `backend/src/mcu_guide/agent/` changed (`git diff --stat fa273b4 -- backend/src/mcu_guide/agent` is empty), so no eval is needed.

---

## Execution notes

Written during execution (2026-12-04). Built inline (superpowers:executing-plans), test-first, with one fresh whole-branch review at the end.

- **Differs from the plan:**
  - **The serve test sends its requests while the fake `run_server` runs.** The plan's version called the app after `serve` had closed its HTTP client.
  - **ESLint's own `defineConfig`** (from `eslint/config`), not `tseslint.config()`, which typescript-eslint 8.73 deprecates. The rules are the same.
  - **`@types/node` 26.6.6 (dev), added with the owner's OK after the PR opened.** Without it, Vite's, Vitest's and rolldown's type files didn't type-check (75 errors, all inside `node_modules`), so the branch first set `skipLibCheck: true`. With Node's types, `skipLibCheck` is gone and every type file is checked, the generated `schema.d.ts` included; no errors appeared. Version: the newest 26.x at least two weeks old (published 2026-10-28), matching the Node 26 that CI runs; no install scripts, and its one dependency, `undici-types` 8.9.0, is from July. Cost: the one `tsconfig.json` covers the page and the config files, so Node's globals (`process`, `Buffer`) type-check in page code too, where they don't exist.
  - **`streamChat` reads with `getReader()` in a loop,** not `for await` over the stream, because not every browser can iterate a stream.
  - **`fetch` sends `content-type: application/json`,** and a test checks it. Without it the body goes as text, and FastAPI wouldn't read it as JSON.
  - **`ask` returns as soon as `done` or `error` arrives,** so the health check after a failure runs at once.
  - **The hooks declare their functions as properties** (`stop: () => void`), because typescript-eslint's `unbound-method` refuses `onClick={chat.stop}` with method syntax.
  - **Enter doesn't send while an input method is composing** (for example Japanese input, where Enter picks the character).
  - **Tests the plan didn't list:** `chatState.test.ts` (the reducer without React), a health test for "Answered HTTP {status}", two stream tests (an abort passes through; any other status points at the backend's terminal), the CRLF test also split between CR and LF, and a test for the model name in the top bar.
  - **`tsconfig.json` includes `src` and `*.ts`, with `allowImportingTsExtensions`,** for `devProxy.ts` (below). Vite warned that an import without the extension won't work with its future config loader.
- **Task 9 found one bug (Review Focus 3): a backend killed in the middle of an answer left the turn waiting forever.**
  - **Cause:** Vite 8.3.8's proxy (http-proxy-3 1.23.3) pipes the backend's response to the browser, and nothing closes the browser's side when the backend's response breaks off. A fake backend that sends one event and dies showed it: curl straight to it ended in 2 s; through Vite it hung until curl's own timeout.
  - **Fix:** `frontend/devProxy.ts`, the proxy's `configure` hook in `vite.config.ts`. When the backend's response closes before it is complete, the hook breaks the browser's connection too. The page's "connection broke" path then runs. The hook takes Vite's own proxy type (`HttpProxy.ProxyServer`), so `vite.config.ts` passes it as is, with no cast.
  - **Its test runs a real Vite dev server** in front of a backend stand-in that sends one event and then dies, or finishes. Removing the `destroy()` call makes it fail after 2 s. The test reads with `node:http`, not `fetch`: Node's `fetch` takes everything received on a `connection: close` response as the whole body, so it can't tell a broken answer from a finished one. Browsers and curl can. (Before `@types/node`, the test drove the hook with hand-written fake streams, and `vite.config.ts` needed a cast.)
  - **No page-side timeout on the keep-alive** was added, since the bug is fixed at its source. A stall that isn't a closed connection (a hung proxy, a sleeping laptop) still waits.
- **Task 9's live check** (database `mcu_guide_stage6`, qwen3:8b; times from sending to `done`):
  - The Endgame example took 54 s (the model's load included), Wanda 18 s, Loki 6 s, and the follow-up 8 s. 2 of the 3 examples had one ↻ step.
  - Stop and New chat in the middle of an answer: Ollama logged the cancel in the same second.
  - Ollama stopped before a question, Ollama stopped in the middle of an answer, and the backend stopped: each turn and the banner said what the plan says, and "Check again" cleared the banner once Ollama ran again.
  - Ctrl-C on `make serve` waits for a running answer to finish (19 s, measured), and a second Ctrl-C stops at once. The README says so.
  - **The agent, seen in the page** (stage 5's territory; `agent/` is unchanged): refused refs as first steps; the Endgame answer began at title 11, because the watch-order tool returned "titles 11–40 of 84"; the Loki answer listed titles from memory after one search; the follow-up read "those" as the whole MCU. The history did reach the model: its prompt grew from 1,353 to 2,130 tokens.
- **Final review (Fable, fresh context):** no Critical or Important findings, nine Minor. Beyond the tests, it ran a throwaway uvicorn server: a client leaving closed the turn 50 ms later while the answer streamed, at the next event in a silent gap, and at the first event when none had come yet; `/api/health` answered in 15 ms while a turn was blocked. Two of its claims were checked live (Ollama dying mid-answer, Ctrl-C during an answer), and the README now describes the Ctrl-C wait.
  - **Not changed (rulings):** a 200 from Ollama without `models` stays a crash with a traceback; local DNS rebinding to `127.0.0.1:8000` (a trusted-host check would close it); no live announcement of the answer for screen readers, and no mobile layout.
  - **Deferred:**
    - no automated test leaves a real HTTP request early (the stream test calls `aclose()` directly), so a FastAPI or uvicorn upgrade needs a check by hand;
    - Ollama dying mid-answer shows "The connection to Ollama failed: RemoteProtocolError(…)", worded in `agent/model.py`;
    - `streamChat` doesn't cancel its reader after `done` or `error`;
    - any unexpected page error shows as "connection broke";
    - a failing `make types` leaves `openapi.json` empty;
    - nothing marks an answer as still being written once text has started, apart from the Stop button;
    - Ctrl-C waits for a running answer (`timeout_graceful_shutdown` would shorten it);
    - for stage 7: leaving `/` unmounts the chat and drops the conversation.
- **No eval:** `git diff --stat fa273b4 -- backend/src/mcu_guide/agent` is empty.
- **PR #6 review:** no Critical or Important findings. The owner chose three Minor ones to fix, each test-first:
  - **An event type the page didn't know emptied the page:** the reducer returned `undefined` for it. Now `ChatEvent` is built from every generated `*Event` model, an unknown event leaves the turn unchanged, and a `never` parameter makes the reducer stop compiling while a generated event type has no case. A backend test checks that every agent event has a wire model.
  - **The health banner stayed after the problem was fixed:** the page now also checks again after a finished answer while the banner shows a problem.
  - **With Postgres down, `make serve` (and every other command) stopped with a traceback,** while the page said "Start it with `make serve`". The commands' schema check now prints the health check's own message, "Is Postgres running? Start it with `brew services start postgresql@18`."
