# MCU Guide — design

Date: 2026-12-01
Status: approved by owner (2026-12-01)

Labels used below:
- **Decided** — the project owner chose this or explicitly approved it in the design conversation.
- **Proposed** — the author's call, open to correction. The builder may treat it as the default.
- **Builder** — left to whoever plans and builds it.

## 1. Intent

This is a practice project. The owner wants hands-on experience building a whole system: data import, backend and API, an AI agent, and a web frontend. **The AI agent is the main learning goal.** The backend and frontend should still be real work, not stubs. (Decided)

The owner will not write code by hand. They direct the work in chat, make decisions, and learn Python, FastAPI, React and TypeScript by **reviewing the code** as it's built. They are fluent in Swift and have some Python from college. TypeScript and React are new to them. (Decided)

The product is a small "MCU Guide": a chat agent that answers questions about Marvel films and TV shows from our own data, plus a few simple list pages. The owner is a Marvel fan, so the topic should keep them interested. (Decided)

It runs only on the owner's Mac. It will never be a production service. (Decided)

## 2. Goals, non-goals, anti-goals

### Goals
1. A chat agent, running on local models through Ollama, that answers MCU questions by calling tools against our own database and searching Wikipedia plot text (RAG). (Decided)
2. Answers show where they came from (which title or article), and the chat shows the steps the agent took: which tools it called, with what arguments, and a short view of what came back. (Sources: Decided. Visible steps: Proposed — this is the most useful thing to look at when learning how an agent behaves.)
3. A test set of about 25 questions with known answers, and a script that scores the agent. This makes it possible to compare models and instructions. (Decided)
4. Three simple list pages: movies and shows by release date, characters, actors. (Decided)
5. Code that a Swift developer can learn from by reading it: explicit, typed, small steps, short comments on the non-obvious "why". (Decided)

### Non-goals (for now)
Detail pages, saved chat history, a watchlist or any agent action that changes data, user accounts, deployment, mobile app. (Decided) These are candidates for later, once the agent works.

### Anti-goals (failure even if it technically works)
- The agent states facts that are not in our data, or hides that it didn't find something.
- The agent skips tools, for example because the whole dataset was put into its prompt.
- The project uses MCUAPI's own MCP server or search endpoint instead of building our own. That would skip the part the owner wants to practice. (Decided)
- Code that relies on framework magic, so the owner can't follow it by reading.
- Third-party data or secrets committed to the public repo.
- The list pages grow into a big frontend project before the agent is done.

## 3. Constraints

- **Hardware:** Apple M1 Pro, 16 GB unified memory, about 85 GB free disk. The chat model must fit alongside Postgres, the backend and a browser, which means roughly 8B-parameter models.
- **Containers:** Docker Desktop must not be used (Infinum licensing). Ollama must run natively anyway, because containers on macOS can't use the GPU. Postgres is installed with Homebrew, so no container runtime is needed. (Proposed) If containers are ever added, use Rancher Desktop or Podman.
- **Installed tools:** Node 26 with pnpm, Python 3.14 with uv. Ollama, Postgres and pgvector are not installed yet.
- **Language:** English only: the chat, the system prompt, the Wikipedia articles and the test questions. An English-focused embedding model is fine. (Decided)
- **Public repo** (`ivanvecko/practice-one`, personal account): never commit downloaded MCUAPI data or Wikipedia text, and never commit secrets. Our own small mapping files (for example Wikipedia article overrides) are fine.
- **External services:** MCUAPI allows 100 requests per minute per IP. Wikipedia and Wikidata expect a descriptive User-Agent. Don't send the owner's name or email: use a generic default, overridable in `.env`.

## 4. Approaches considered

### Data source
| Option | Why not chosen |
|---|---|
| OpenAlex research papers | Good mix of tools and RAG, but needs an API key with a daily allowance, and the owner preferred a topic they enjoy. |
| Formula 1 (OpenF1) | Great charts, but almost no text, so little RAG practice. |
| Open Food Facts | Messy data, good for cleaning practice, but the agent would mostly just filter. |
| MCUAPI alone | Too small (about 900 records) and too little text. The agent could skip tools, and RAG would have nothing to search. |
| **MCUAPI + Wikipedia** (chosen) | Structured, well-linked data for tool calls, plus full articles for RAG. Joining the two is real backend work. The owner is a Marvel fan. (Decided) |

Marvel's official developer API is not an option: on 2026-12-01 its gateway returned HTTP 500 and the developer portal redirected to marvel.com.

### Stack
| Option | Trade-off |
|---|---|
| **A. Python (FastAPI) backend and agent + React/TypeScript web app** (chosen) | Python has the richest agent and RAG tooling and the owner has a base in it. The web frontend is a real stretch, and TypeScript feels familiar to a Swift developer. Cost: two languages to learn. (Decided) |
| B. Python backend and agent + SwiftUI app | Frontend in the owner's strongest language, but little new frontend learning. |
| C. TypeScript everywhere (Node + React) | One new language, but it leaves the Python agent ecosystem behind. |
| Swift everywhere (Vapor/Hummingbird) | Dropped: thin server-side AI and pgvector support. Time would go into plumbing instead of agent concepts. |

## 5. Data sources — what we found (checked 2026-12-01)

### MCUAPI (`https://mcuapi.up.railway.app/api/v1`, no key)
- Actively maintained: last commit 2026-11-25, API version 3.0.0, health OK.
- Counts: 75 movies, 57–60 TV-show seasons (the JSON mirror and the live API differ slightly), 377 characters, 377 people, 89 post-credit scenes, timeline entries per continuity.
- **Not just the MCU.** It also covers other continuities: 44 of the 75 movies and 42 of the 57 shows are `is_mcu: true`. The rest are X-Men (Fox), the Sony Spider-Man universe, Blade, Agents of S.H.I.E.L.D., and others.
- **TV shows are per season** (`season`, `number_episodes`, `last_aired_date`).
- **Which characters appear in which titles is only available from the live API** (`/characters/movie/{id}`, `/characters/tvshow/{id}`, `/characters/{id}/movies`, `/characters/{id}/tvshows`, `/people/{id}/characters`). The JSON mirror on jsDelivr (`cdn.jsdelivr.net/gh/AugustoMarcelo/mcuapi@master/data/*.json`) has the main records but not these links.
- `played_by` is a comma-separated string. 28 characters list several actors (recasts, for example "Edward Norton, Mark Ruffalo"), and the data doesn't say which actor appears in which title.
- Movie and TV-show IDs overlap (both start at 1).
- Text is short: one-paragraph overviews and one-sentence character descriptions.
- Images (`cover_url`, `image_url`) are hosted on Cloudinary and TMDB. We link to them and don't store them.
- Lists are paginated: `limit` of 100 at most, with `_links.next`.

### Wikipedia / Wikidata (no key)
- Title → article: search Wikidata for the IMDb ID (`haswbstatement:P345=<imdb_id>`), then read the item's `enwiki` link. Tested: `tt0371746` → "Iron Man (2008 film)".
- **33 of the 57 TV-show seasons and 3 movies have no IMDb ID**, so they need a fallback (see §7).
- Plain article text is available from the MediaWiki API (TextExtracts with `explaintext`), and sections are marked with `== Heading ==`.
- The text is CC BY-SA: credit it in the UI next to the sources, and keep it out of git.

## 6. Architecture

```
            ┌──────────── import (CLI, run by hand) ─────────────┐
 MCUAPI ───►│ fetch titles/characters/people/scenes/timeline      │
 (live API) │ fetch appearance links (throttled < 100 req/min)    │──► Postgres
 Wikidata ─►│ match titles → Wikipedia articles                   │    + pgvector
 Wikipedia ►│ fetch text → split into chunks → embed via Ollama   │
            └─────────────────────────────────────────────────────┘
                                                                        ▲
 Browser (React) ──HTTP──► FastAPI ──► services (queries) ─────────────┘
      │                      │
      │  SSE stream          └──► agent loop ──► Ollama (chat model)
      └──────────────────────────────┘  tools call the same services
```

- **One repository**, with `backend/` (Python, managed with uv) and `frontend/` (Vite + React + TypeScript, managed with pnpm). (Proposed)
- **Our database is the only source** for the API, the pages and the agent. Nothing at request time calls MCUAPI or Wikipedia. (Decided)
- **The agent's tools call the backend's service layer in-process**: the same query functions the REST endpoints use, without an HTTP hop. This keeps the "agent uses our backend" decision without extra plumbing. Splitting the agent into its own service can come later if wanted. (Proposed)

## 7. Data import

A CLI command in the backend (for example `uv run mcu-guide import`) that is safe to re-run. Running it again updates existing rows instead of duplicating them. (Decided: an import command we can re-run to pick up MCUAPI changes.)

**When it runs (Proposed):** only when the owner runs it by hand. Nothing is scheduled.
- MCUAPI's data changes only now and then (last update 2026-11-23), so running the import about once a week, or whenever fresh data is wanted, is enough.
- The first run is the slowest, because every Wikipedia chunk has to be embedded. Later runs only re-embed text that changed.
- While someone is chatting or browsing, nothing calls MCUAPI or Wikipedia. The only internet traffic is the browser loading poster images from their image hosts.

1. **MCUAPI records:** fetch movies, TV shows, characters, people, post-credit scenes and the timeline from the live API, page by page. The live API is the main source because the mirror lags behind. The mirror can be a fallback if the API is down. (Proposed)
2. **Links:** fetch character↔title appearances from the live API, one call per title (about 130 calls, more if a title has over 100 characters). Throttle to stay under 100 requests per minute, and retry with backoff on HTTP 429. Character↔actor links come from splitting `played_by` on commas and matching the names to `people`. Whether to also confirm them with `/people/{id}/characters` (about 380 more calls) is up to the **Builder**. (Proposed)
3. **Upsert** everything into Postgres, keyed on the MCUAPI ID plus kind (movie or show), because the IDs overlap.
4. **Wikipedia matching**, in this order (Proposed):
   1. a manual override file `backend/data/wikipedia_overrides.yaml` (committed: it holds only our own title → article-name pairs)
   2. Wikidata lookup by IMDb ID
   3. Wikipedia search on the title, the year, and "film" or "TV series" or "season N"; accepted only when the match is unambiguous

   Unmatched titles are listed in the import report so we can add overrides. Seasons of the same show may share one article.
5. **Article text:** keep the lead section and the story sections (Plot, Premise, Synopsis, Episodes). Drop references and navigation. Whether to include Production and Reception is up to the **Builder**. Store the article's revision ID.
6. **Chunks and embeddings:** split each section into chunks that carry the title name and section name, and embed them with the Ollama embedding model. Re-embed only when a chunk's text hash or the embedding model changes. The model name is stored with each embedding. (Proposed)
7. **Import report:** counts, unmatched titles, errors and duration. Printed at the end, and optionally saved to an `import_runs` table (**Builder**).

## 8. Data model

Proposed tables. Exact columns, types and indexes are up to the **Builder**.

- `titles` — movies and TV-show seasons in one table, with `kind` (movie or show) and a unique (`kind`, `source_id`). Holds all the MCUAPI fields: release date, last aired date, season, episodes, duration, box office as an integer, phase, saga, continuity, `is_mcu`, multiverse designation, studio, director(s), overview, cover URL, IMDb ID, timeline order. Plus the Wikipedia article title and URL.
- `characters` — name, alias, description, image URL, continuity, `is_mcu` (taken from the continuity), `variant_of`, first appearance.
- `people` — actor name.
- `character_actors` — character ↔ person.
- `appearances` — character ↔ title.
- `post_credit_scenes` — title, description, stinger flag, teased title.
- `timeline_entries` — continuity branch, title, in-story order.
- `wiki_chunks` — title, section, chunk text, embedding (pgvector), embedding model, article revision, URL.

**Data access (Proposed):** SQLAlchemy 2.0, used so that every database access is visible in the code:
- Typed model classes (`Mapped[...]` fields). They read much like Swift structs or SwiftData `@Model` classes.
- Queries written as explicit `select()` statements, kept in a small service layer that the API, the agent tools and the import all share.
- Relationships set to `lazy="raise"`, so related rows are never loaded behind the scenes. Every load is an explicit query or an explicit `selectinload`.
- Raw SQL only where it is clearer, for example the pgvector similarity search and trigram search.

Migrations use Alembic. (Proposed)

## 9. Backend API

FastAPI, read-only except for chat. All list endpoints are paginated. (Proposed)

| Endpoint | Purpose |
|---|---|
| `GET /api/titles` | Filter by kind and continuity (MCU only by default). Sorted by release date ascending, with undated titles last. |
| `GET /api/characters` | Search by name or alias, MCU-only filter, actor names included. |
| `GET /api/people` | Search by name. Includes the characters each person played and their title count. |
| `POST /api/chat` | Takes the conversation so far and streams the answer as server-sent events. |
| `GET /api/health` | Database reachable, Ollama reachable, and the configured models pulled. |

The OpenAPI schema FastAPI generates is used to generate TypeScript types for the frontend, so the two sides can't drift apart. (Proposed)

## 10. Agent

### Model and runtime
- Ollama runs natively. Defaults: an 8B tool-calling chat model (for example Qwen3 8B) and a small embedding model. The **Builder** confirms the exact tags against the Ollama library at setup time. Both are set in `.env` (`CHAT_MODEL`, `EMBED_MODEL`), so the eval can compare models. (Decided: about 8B for 16 GB.)
- Set the context length (`num_ctx`) explicitly. Ollama's default is small, and tool results plus chat history will exceed it.

### Loop (written by hand, no agent framework) (Decided)
Using the `ollama` Python library:
1. Send the system prompt, the conversation and the tool definitions.
2. If the model asks for tool calls, run them, append the results, and repeat.
3. When the model answers in text, stream it to the client.
4. Stop after a maximum number of tool rounds (**Builder**, about 6). If the limit is reached, the agent answers with what it has and says the answer is incomplete.

Each step (tool name, arguments, short result summary) is sent to the client as its own event, so the chat page can show it. A framework such as PydanticAI may be added later as a comparison, but not in the first build.

### Tools (6, kept few for a small model) (Decided)
| Tool | Returns |
|---|---|
| `search` | Titles, characters or actors by name, tolerant of typos (Postgres trigram similarity is fine). |
| `get_title` | Details for one title: release date, phase, director, box office, continuity, post-credit scenes. |
| `get_cast` | The characters in a title and who plays them. |
| `get_appearances` | Every title a character or actor appears in, with dates. |
| `get_watch_order` | Titles in release order or in-story order, for a continuity, optionally limited to "before/after title X". |
| `search_plots` | The most relevant Wikipedia chunks for a question, optionally limited to given titles. This is the RAG tool. |

Tool results must be compact: top-N items and only the fields that matter, so they fit the context window of an 8B model. Every item carries a stable source reference (for example `title:movie:1` or `wiki:<chunk id>`).

### Behaviour rules (system prompt)
- Answer only from tool results. If nothing is found, say so.
- When a name exists in several continuities (for example Wolverine), say which continuity each fact comes from. Prefer the MCU when the question doesn't say.
- For recast characters, list all the actors and don't guess who played them in a given title.
- Cite sources. How citations are shown (numbered markers mapped to source references, or simply all sources the tools used in that turn) is up to the **Builder**, as long as the user can see which titles and articles an answer was based on.

### Conversation
The browser keeps the conversation and sends it with each request. The backend trims it to the last N turns. Chats are not saved when the page is closed. (Decided) Whether past tool results are re-sent in later turns is up to the **Builder**.

## 11. Evaluation (Decided)

- `backend/evals/questions.yaml`: about 25 questions. Each has expected facts (strings or simple patterns), optionally the tools it's expected to use, and a category:
  - simple lookup
  - multi-step (needs several tool calls)
  - watch order
  - plot (RAG)
  - several continuities or recasts
  - not in the data (the agent should say it doesn't know)
- **Who writes the questions** (Decided):
  - Claude drafts about 20 questions from general MCU knowledge, not by looking at the imported data, so the set isn't shaped by what the agent can already find.
  - The owner adds about 5 of their own in chat. These are the questions the agent was never tuned on.
  - The owner reviews the full list once. Stage 4 pauses for this.
  - Claude checks against the database that the "not in the data" questions really have no answer there.
- A script runs every question through the real agent. It prints a score table (per question and per category) with tool calls and timings, and saves the full results as JSON in `backend/evals/results/`. That folder is git-ignored because it contains text taken from Wikipedia.
- **Grounding checks** (Proposed). Matching expected facts can't catch made-up facts, so the first version also runs these automatic checks:
  - **"Not in the data" questions** pass only if the answer says it couldn't find the information.
  - **Expected sources:** the source references the answer is expected to rely on must appear in that turn's tool results.
  - **No tools:** any answer given with zero tool calls is flagged.
  - **Unsupported names:** any title, character or actor named in the answer that exists in our database but wasn't returned by a tool in that turn is flagged as possibly made up. This is a simple, cheap check against hallucination.
- An optional model-graded check (using an LLM to score answers) is a later step.
- The first run is recorded as the baseline. Later changes to the prompt or model are compared against it.

### Improvement rounds and "agent done" (Proposed)
After the baseline, the agent gets improvement rounds before the browser work starts. Each round changes one thing and re-runs the eval:
- compare at least two chat models
- at least one round of prompt changes
- at least one round of retrieval tuning: chunk size, number of results, or which sections are kept

Each round's result is recorded in a short results log (`backend/evals/LOG.md`, committed: scores and notes only, no Wikipedia text).

**The agent counts as done** when all three example questions from the design conversation pass, and every category scores at least 80% with no unsupported-name flags. If that isn't reached after the rounds above, stop anyway and write down what still fails and why. The goal is learning, not a perfect score.

## 12. Frontend

Vite + React + TypeScript with React Router. Data is fetched through a small typed API client, using TanStack Query for the list pages. (Proposed)
- **Why TanStack Query:** it handles loading, errors and caching, which would otherwise be hand-written `useEffect` code. That kind of code is harder to read and easy to get wrong, and TanStack Query is the common choice in React projects.
- **Chat stream:** read with plain `fetch` and a stream reader, because that code is short and shows clearly how streaming works.

The styling approach is up to the **Builder**: keep it simple and readable.

| Page | Content |
|---|---|
| **Chat** (`/`) | Main page. Answers stream in as they're written, with a collapsible list of steps (tool calls) per answer, the sources under each answer with Wikipedia credit, a "new chat" button, and clear errors when the backend or Ollama is down. |
| **Movies & shows** (`/titles`) | Sorted by release date, with upcoming and undated titles at the end. Poster, title, kind (season number for shows), date, phase, continuity. Filters: MCU only (on by default), movies/shows. |
| **Characters** (`/characters`) | Image, name, alias, played by. Search box and MCU-only filter. |
| **Actors** (`/actors`) | Name, the characters they played, and how many titles they appear in. Search box. |

No detail pages. (Decided) Showing only MCU titles by default, with a toggle for the other continuities, is the author's call. (Proposed)

## 13. Quality and testing (Proposed)

- **Backend:** pytest against a separate test database. Fixtures are small hand-written records, not copies of MCUAPI data. Import tests use recorded or fake HTTP responses. Agent-loop tests use a fake model client with scripted tool calls, so tests don't need Ollama. The eval script is the check that uses the real model.
- **Types and style:** type hints throughout, checked with a type checker (mypy or pyright, **Builder**). Ruff for lint and formatting. On the frontend, strict TypeScript, ESLint, and a few Vitest component tests.
- **CI:** a small GitHub Actions workflow that runs lint, type-check and tests on pull requests (free for public repos). The eval is not run in CI because it needs Ollama.

## 14. How the work is delivered (Decided, with the stage order Proposed)

- Work in small stages. Each stage is something the owner can review in one sitting. At the end of each stage, stop and give a short reading guide: which files to read first, what to look for, and how to run it.
- Commit or open a pull request only when the owner asks.
- Proposed stage order, agent first because it's the main goal and the pages are explicitly secondary:
  0. **Setup:** repo layout, uv project, Vite app, Postgres and pgvector via Homebrew, Ollama and models, `.env.example`, README with run instructions, CI.
  1. **MCUAPI import:** schema, migrations, import of records and links.
  2. **Wikipedia:** matching, text, chunks and embeddings.
  3. **Agent core:** tools, loop, and a small terminal chat for trying it.
  4. **Eval:** set and script, then a baseline run.
  5. **Improve the agent:** improvement rounds until the agent counts as done (§11).
  6. **Chat in the browser:** streaming endpoint and chat page (the first frontend work).
  7. **List pages:** API endpoints and the three pages.

## 15. Known data limits

- For recast characters, MCUAPI doesn't say which actor played the role in which title.
- Many TV seasons have no IMDb ID, so some Wikipedia matches will need manual overrides.
- One movie and one show have no release date.
- Overviews and descriptions are short. Most plot answers depend on the Wikipedia match being right.
- The MCUAPI mirror and the live API can differ by a few records.

## 16. Left to the builder

Exact model tags; context length; library choices marked **Builder** above; chunk size and overlap; how many chunks `search_plots` returns; trimming of the conversation; how citations are shown; folder layout inside `backend/` and `frontend/`; Postgres version; task-runner choice (Makefile, `just`, or package scripts).
