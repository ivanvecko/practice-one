# practice-one: MCU Guide

A practice project: a chat agent that answers questions about Marvel films and TV shows from
our own database, running on local models through Ollama, in the terminal and in the browser,
plus three list pages: movies and shows, characters, and actors.

- Design: [docs/superpowers/specs/2026-12-01-mcu-guide-design.md](docs/superpowers/specs/2026-12-01-mcu-guide-design.md)
- Plans: [stage 1, MCUAPI import](docs/superpowers/plans/2026-12-01-mcu-guide-plan-1-data-import.md),
  [stage 2, Wikipedia](docs/superpowers/plans/2026-12-01-mcu-guide-plan-2-wikipedia.md),
  [stage 3, agent core](docs/superpowers/plans/2026-12-02-mcu-guide-plan-3-agent-core.md),
  [stage 4, eval](docs/superpowers/plans/2026-12-02-mcu-guide-plan-4-eval.md),
  [stage 5, improvement](docs/superpowers/plans/2026-12-03-mcu-guide-plan-5-improvement.md),
  [stage 6, chat in the browser](docs/superpowers/plans/2026-12-04-mcu-guide-plan-6-browser-chat.md),
  [stage 7, list pages](docs/superpowers/plans/2026-12-07-mcu-guide-plan-7-list-pages.md)

So far the backend can copy all [MCUAPI](https://github.com/AugustoMarcelo/mcuapi) data into
Postgres, match every title to its English Wikipedia article, and store the articles' story
text as embedded chunks for plot search. On top of that, a chat agent answers questions with
six tools over that data, in the terminal and on a web page, and three list pages show the
data itself.

## Prerequisites (macOS)

- [Homebrew](https://brew.sh)
- Postgres 18 with pgvector, run as a background service:

  ```bash
  brew install postgresql@18 pgvector
  brew services start postgresql@18
  ```

  Homebrew doesn't put `postgresql@18` on your PATH. The Makefile finds it anyway. To use
  `psql` yourself, add `/opt/homebrew/opt/postgresql@18/bin` to your PATH.
- [uv](https://docs.astral.sh/uv/) (`brew install uv`). It installs Python 3.14 and the
  packages by itself.
- [Ollama](https://ollama.com), installed natively and run as a background service, with the
  embedding model (274 MB):

  ```bash
  brew install ollama
  brew services start ollama
  ollama pull nomic-embed-text:v1.5
  ```

- Node 26 or newer and [pnpm](https://pnpm.io), for the web app:

  ```bash
  brew install node pnpm
  ```

  pnpm then uses the exact version that `frontend/package.json` names.

No container runtime is needed. (Docker Desktop must not be used for this project. Ollama
runs natively anyway, because containers on macOS can't use the GPU.)

## First run

```bash
cp .env.example .env
make db-setup migrate import wiki
```

- `db-setup` creates the `mcu_guide` and `mcu_guide_test` databases.
- `migrate` creates the tables. Run it again after pulling a new stage: every command
  first checks that the database is at the newest migration, and stops with "Run `make
  migrate` first" if it isn't.
- `import` copies everything from MCUAPI. It takes a few minutes because it stays under
  MCUAPI's limit of 100 requests per minute. Run it again whenever you want fresh data: it
  updates existing rows and removes ones that MCUAPI no longer has.

  As a safety check, the import stops without changing anything if a table would lose
  more than 10 rows and more than 20% of its rows at once. That usually means MCUAPI sent
  incomplete data. If MCUAPI really did remove that many records, run
  `cd backend && uv run mcu-guide import --allow-mass-delete`.

- `wiki` finds each title's English Wikipedia article, keeps the lead and the story
  sections (Plot, Premise, Synopsis, Episodes), cuts them into chunks, and embeds the
  chunks with Ollama. It also keeps the address of each article's lead image (usually the
  poster). Run it after every `import`. Text that didn't change keeps its
  embedding. It's slow on purpose: Wikimedia allows only 10 requests a minute for a
  User-Agent without contact details, so a run takes about 50 minutes. If you put contact
  details in `HTTP_USER_AGENT` in your `.env` (see `.env.example`), the limit is 200 a
  minute and you can lower `WIKIMEDIA_MIN_REQUEST_INTERVAL_S` to 0.35.

### When `wiki` reports unmatched titles

Matching tries, in order: our own choice in
[`backend/data/wikipedia_overrides.yaml`](backend/data/wikipedia_overrides.yaml), then
Wikidata (by the title's IMDb id), then a Wikipedia search that is accepted only when one
result clearly is the title. Titles it can't place are listed under "Unmatched titles". To
fix one, add its MCUAPI id and the exact article name to the overrides file, or `null` if
the title has no article yet (for example an announced film), then run `make wiki` again.

### Embeddings only

`make embed` embeds the chunks that still need it, without asking Wikipedia anything. Use
it when `wiki` said Ollama wasn't running, or after changing `EMBED_MODEL` in `.env` (every
chunk is then embedded again with the new model).

## Chat in the terminal

The agent answers from our database and the stored Wikipedia text, using a local chat model
through Ollama. Pull the model once (5.2 GB), then start the chat:

```bash
ollama pull qwen3:8b
make chat
```

```text
you> Who directed Avengers: Secret Wars?
  · search {"query":"Avengers: Secret Wars","kind":"title"} → 6 matches: Avengers: Secret Wars (2027 movie, MCU), …
  · get_title {"title":"title:movie:40"} → Avengers: Secret Wars (2027 movie, MCU)
guide> Avengers: Secret Wars was directed by Joe Russo and Anthony Russo.
  Sources:
   - Avengers: Secret Wars (2027 movie, MCU) [title:movie:40]
  (2 tool rounds, 5.1s, prompt 1301 tokens)
```

- A line starting with `·` is one tool call: the tool, the arguments the model sent, and a
  one-line summary of the result. `✗` marks a call that failed. The model reads the error
  message and usually tries again.
- `Sources` lists, with their refs, the records and Wikipedia passages the tools looked up
  for the answer. For a name search that is its best match: "Hulk" lists Bruce Banner,
  not She-Hulk.
- The last line says how many rounds of tool calls the answer took (at most 6), how long it
  took, and how many tokens of context the model read in its last step.
- When 6 rounds aren't enough, or the tool results would no longer fit in the model's
  context (`CHAT_NUM_CTX`), the agent stops looking things up, answers with what it has,
  and says the answer may be incomplete.
- An answer stops at 1,024 tokens, about 750 words. A longer one ends with a note that it
  was cut off.
- `/new` starts a new conversation, and `/quit` or Ctrl-D leaves. Ctrl-C stops the current
  answer. The model sees the last 6 questions and answers, so a follow-up such as "and who
  directed it?" works.

A known weakness, to be measured in stage 4: after two or three questions in one
conversation, qwen3:8b often answers from its own memory instead of looking things up, and
then it can be wrong. The last line then says "no tools used". Use `/new` to start fresh.

The model needs about 6 GB of memory while it is loaded (`ollama ps` shows it). Ollama
unloads it after 5 idle minutes.

Settings in `.env` (see `.env.example`):

- `CHAT_MODEL`: the Ollama model, `qwen3:8b` by default. It has to support tool calls.
- `CHAT_NUM_CTX`: the context window in tokens, 12288 by default. A bigger one fits more
  tool results in one answer but needs more memory.
- `CHAT_THINK`: qwen3's thinking mode, `false` by default. It's slower, and lookups don't
  need it. It also keeps 2,048 more tokens of the context free for the thinking, so fewer
  tool results fit.

Everything runs on this Mac. During a chat nothing goes over the network except to the
local Ollama.

## Chat in the browser

The same agent answers on a web page. It needs Ollama and the chat model, like the terminal
chat. Start the backend and the web app, each in its own terminal:

```bash
make serve
```

```bash
make web
```

Then open <http://localhost:5173>. `make serve` runs the API on `http://127.0.0.1:8000`;
`make web` installs the frontend's packages the first time and runs Vite's dev server, which
forwards the page's `/api` requests to the API. Ctrl-C stops each one. While an answer is
being written, `make serve` first lets it finish; press Ctrl-C again to stop at once.

- While the agent works, the page says "Thinking…", then "Looking things up…" once it calls
  tools. The answer appears as the model writes it.
- "Steps (n)" opens the list of tool calls: the tool, its arguments, a one-line summary of
  the result, and how long it took. `✓` is a call that worked. `↻` is a call that didn't:
  the agent read why and carried on.
- Under a finished answer: its sources (a Wikipedia passage links to its article, with the
  credit "Plot text from Wikipedia, CC BY-SA 4.0") and a stats line like the terminal's,
  for example "2 tool rounds · 16.4 s · prompt 1,568 tokens".
- Enter sends, Shift+Enter adds a line. While an answer is on its way, the Send button reads
  Stop: like Ctrl-C in the terminal, it stops the answer, and the backend stops the turn
  after its current step. New chat stops any answer and starts over.
- When something the MCU Guide needs isn't working (Postgres, Ollama, a model, or the
  backend itself), a banner above every page says what, and how to fix it. "Check again"
  checks again; the page also checks after a failed answer, and, while the banner shows a
  problem, after a finished answer or a list page's answer. The banner never blocks
  sending.
- When an answer fails part-way (Ollama or the backend stops), the page keeps the text so
  far and says under it what went wrong.
- Nothing is saved. The conversation lives in the open tab: moving to a list page and back
  keeps it, a reload starts over. As in the
  terminal, the model sees the last 6 finished questions and answers; a failed or stopped
  answer isn't sent back.
- Answers show `**bold**` in bold. Any other Markdown shows its raw characters.

The page's TypeScript types for the API (`frontend/src/api/`) are generated from the
backend's schema. After changing the API's models (`backend/src/mcu_guide/api/schemas.py`),
run `make types` and commit the two changed files. CI fails when they are out of date.

## List pages

With `make serve` and `make web` running, the header links to four pages: Chat, Movies &
shows, Characters and Actors. The list pages read the database directly, without the model,
so they work while Ollama is stopped.

- **Movies & shows** (`/titles`): every movie and show season in release order, with titles
  that have no date yet at the end. Each row shows the poster, the kind and season, the
  release date (or "Date not announced"), the phase and the continuity; titles not out yet
  are tagged "Upcoming". Filters: MCU only (on by default) and All, Movies or Shows.
- **Characters** (`/characters`): every character by name, with the alias, the continuity
  when it isn't the MCU, and who played them. MCUAPI keeps a character's variants from
  other universes as characters of their own, with the same name, so a variant is tagged
  with its universe ("Earth-838 variant", or "Variant" when the data doesn't say). The
  search finds names and aliases that contain what you type, in any case: "spider" finds
  Peter Parker through his alias, Spider-Man, but a typo finds nothing. MCU only is on by
  default.
- **Actors** (`/actors`): everyone the data lists as playing a character, by name, with
  their characters (with a variant's universe, as on Characters) and how many titles those
  appear in. When a role was recast (Bruce Banner, for example), the data doesn't say who
  played it in which title, so the count reads "in up to N titles"; hovering it says why. The search works as on Characters.

Each page shows 50 rows at a time, with Previous and Next under the list. The filters, the
search and the page number are in the address (`/characters?q=thor&page=2`), so Back,
Forward, a reload and a copied link all show the same list. The search waits for typing to
pause before it asks.

Posters and portraits load straight from the sites MCUAPI links to (Cloudinary, Marvel's
CDN and TMDB); nothing is downloaded into the repo. MCUAPI has no poster for some titles,
among them every Netflix show. For those, and when MCUAPI's poster doesn't load, Movies &
shows uses the lead image of the title's Wikipedia article, from Wikimedia's image server.
A grey box stands in when a row has no image or none loads.

A database from before the lead images gets them with `make migrate wiki`. That's a full
wiki run: besides the images, it brings each article's text up to date and embeds the
chunks that changed. The agent then answers from newer Wikipedia text than the last eval
saw, so its score may move a little; `make eval` measures it again.

The chat lives above the pages: an answer keeps being written while you browse a list, and
a dot on the Chat link shows that one is on its way.

The list endpoints are `GET /api/titles`, `/api/characters` and `/api/actors`; FastAPI
describes them at <http://127.0.0.1:8000/docs> while `make serve` runs. As with the chat,
run `make types` after changing their models.

## Run the eval

The eval asks a fixed set of questions (`backend/evals/questions.yaml`) through the same
agent loop as `make chat`, and scores the answers. Like the chat, it needs Ollama and the
chat model.

```bash
make eval
```

Each question lists facts the answer must contain: words, or simple patterns. A run
**passes** when the answer has all of them, has nothing the question forbids, and, for a
question whose answer isn't in the data, says that the information wasn't found. Next to
the pass, four **grounding flags** show where an answer came from. They don't fail a run:
a right answer from the model's memory passes and is flagged.

- `no tools`: the agent called no tool at all, so the answer came from memory.
- `names`: the answer names a title or person from the database that no tool returned in
  this turn and that isn't in the question either.
- `sources`: a record the question expects the tools to find never came back.
- `tools`: a tool the question expects never ran successfully.

The report has a table per question and per category, shows the three design examples and
the conversation questions apart, and says whether the agent counts as done (every design
example passes, every category passes at least 80%, and no answer has unsupported names).

Options go in `ARGS`:

```bash
make eval ARGS="--category plot"                       # one category
make eval ARGS="--question loki-actor --show-answers"  # one question, with its tool calls and answer
make eval ARGS="--repeat 3"                            # each question 3 times (seeds 1, 2, 3)
make eval ARGS="--temperature 0"                       # another sampling temperature
make eval ARGS="--help"                                # all options, --model among them
```

With `--repeat`, each round uses the next seed, and the report shows how many runs of each
question passed. Ctrl-C stops the eval; the report then covers the runs that finished.
"Agent done" is judged only when every question of the file ran: with `--category` or
`--question` the report says "not judged".

If Ollama stops or times out, that run fails with the error and the eval goes on. The
report counts such runs in its header, lists them under "Errors", and then doesn't judge
"agent done". Any other error (a bug, the database gone) stops the eval, but only after
the report and the results file for the runs that finished.

The full results, with every answer, tool call and tool result, go to
`backend/evals/results/<date>-<time>-<model>.json`. Git ignores that folder, because the
tool results quote Wikipedia text. The scores and notes of each eval round go into
`backend/evals/LOG.md`, by hand.

## Tests and checks

```bash
make test    # backend: pytest against mcu_guide_test (no network, no Ollama); frontend: Vitest
make check   # backend: ruff lint + format check, mypy (strict); frontend: ESLint, TypeScript
make fmt     # fix the backend's formatting
```

`make test` and `make check` cover both halves. `make test-backend`, `make test-frontend`,
`make check-backend` and `make check-frontend` run one. The frontend's tests replace the
backend with a fake, so they need nothing running.

CI runs the same checks on every push and pull request (`.github/workflows/backend.yml` and
`.github/workflows/frontend.yml`).

## Data and secrets

Downloaded data (MCUAPI records, Wikipedia text and image addresses) lives only in your
local database and never goes into git. The posters are copyrighted; the pages link to
them where MCUAPI and Wikipedia keep them and never copy them (Wikipedia itself uses most
of them under fair use). Wikipedia text is licensed CC BY-SA; the web page credits it next to the
sources. The overrides file holds only our own title-to-article-name pairs. Test
fixtures are small and invented. `.env` and the eval results (`backend/evals/results/`) are
git-ignored.
