# MCU Guide — Plan 3: Agent core (tools, loop, terminal chat)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A chat agent that answers MCU questions by calling 6 tools against our own database and Wikipedia chunks, with a hand-written loop on a local Ollama model, and a `mcu-guide chat` terminal command that shows each step and the sources.

**Architecture:**
- **Services, then tools, then the loop.** `mcu_guide/services/` holds the query functions and returns typed, frozen dataclasses. The agent's tools call them in-process and turn their results into compact JSON. The REST endpoints in stage 7 will call the same functions.
- **The loop is a plain generator.** `run_turn(...)` yields events: one `ToolStep` per tool call, `AnswerDelta` pieces of the answer as the model writes them, and one `TurnDone` with the sources. The terminal prints them now. Stage 6 sends the same events as server-sent events (FastAPI's `StreamingResponse` accepts a plain iterator), so the loop doesn't change.
- **The model sits behind a small `ChatModel` protocol.** `OllamaChatModel` wraps the `ollama` library, and the tests use a `FakeChatModel` that replays scripted tool calls. No test needs Ollama.

**Tech Stack:** Python 3.14 (uv), SQLAlchemy 2.1, Postgres 18 with pgvector and pg_trgm, the `ollama` Python library 0.6.3, pydantic 2 (tool arguments), Ollama 0.40.19 (Homebrew service), chat model `qwen3:8b`, embedding model `nomic-embed-text:v1.5` (from stage 2).

**Spec:** `docs/superpowers/specs/2026-12-01-mcu-guide-design.md`. This plan covers design stage 3 (§14): §10 Agent (model and runtime, loop, tools, behaviour rules, conversation), with §6's "tools call the same services" and §9's endpoints in mind. The eval (§11) is stage 4; HTTP, SSE and the browser are stages 6 and 7. Plans 1 and 2 built stages 1 and 2, and this plan builds on their code and patterns.

## Global Constraints

- **The owner doesn't write code; they learn by reviewing it.**
  - Prefer explicit, readable code over clever code.
  - Use type hints everywhere: `make check` (ruff, mypy strict) must pass.
  - Add short comments only for a non-obvious "why", with a Swift comparison where it helps.
- **No commits** unless the owner asks. The owner's CLAUDE.md overrides the skill's "commit after each task". Work happens in the worktree branch `claude/stage-3-agent-core-e5dd37`, and changes stay in the working tree. Don't push or open a PR. A PR, when asked for, targets `main`. PR #2 merged on 2026-12-02 as `cf31af6`, and this branch starts from that commit.
- **Databases:** this worktree uses `mcu_guide_stage3` (a copy of `mcu_guide_stage2`, made with `createdb -T`) and `mcu_guide_stage3_test`, through a git-ignored `.env` in the worktree root. Never write to `mcu_guide` or `mcu_guide_stage2`.
- **Never commit Wikipedia text or MCUAPI records.** Test fixtures are small and invented. Reuse plan 2's invented names ("Copper Falcon", "Quiet Town", "Mira Vale").
- **No network and no Ollama in tests.** The Ollama adapter is tested through `httpx.MockTransport`. Everything else uses `FakeChatModel` and `FakeEmbedder`.
- **Docker Desktop must not be used.** Ollama runs natively as a Homebrew service.
- **Never put the owner's name or email in requests to outside services.**
- **Ollama facts (checked 2026-12-02):**
  - **Server:** Ollama 0.40.19, Homebrew service, `http://localhost:11434`. Only `nomic-embed-text:v1.5` is pulled.
  - **Library:** `ollama` 0.6.3 (PyPI, 2026-09-29). 0.6.4 came out on 2026-12-01.
    - `ollama.Client(host, timeout=..., **kwargs)` passes extra keyword arguments to `httpx.Client`, so `transport=httpx.MockTransport(...)` works in tests.
    - `client.chat(model, messages, tools=..., stream=True, think=..., options={...})` yields `ChatResponse` parts. Each part has `message.content`, `message.tool_calls` (each `.function.name` and `.function.arguments`), `done`, and on the last part `prompt_eval_count` and `eval_count`.
    - **Errors:** an HTTP error raises `ollama.ResponseError` with `.status_code` and `.error`. An `{"error": ...}` line in the middle of a stream raises `ResponseError` with status code -1. With `stream=True`, a refused connection comes out as a raw `httpx.ConnectError`. Only the non-streaming path turns it into `ConnectionError`.
    - **Messages:** a tool result is `{"role": "tool", "content": ..., "tool_name": ...}`.
  - **The `qwen3` chat template:**
    - It renders the tool definitions as JSON inside the system prompt.
    - It renders each tool result as a user turn wrapped in `<tool_response>`.
    - It renders system messages only at the start. A system message later in the list is not shown in its place.
    - An assistant message that has content renders only the content, so its tool calls are dropped.
    - `think: false` adds `/no_think` to the last user message.
- **Chat model facts (checked against the Ollama registry, 2026-12-02):**
  - **`qwen3:8b`:** the same build as `qwen3:8b-q4_K_M`. 8.2B parameters, Q4_K_M, a 5,225,387,677-byte download (5.2 GB). Default parameters: temperature 0.6, top_k 20, top_p 0.95. It can call tools and think.
  - **Memory estimate:** at 16-bit, Qwen3-8B's KV cache (36 layers, 8 KV heads, head size 128) takes 144 KiB per token, so 1.8 GB at a 12,288-token context. Task 9 checks the real figure with `ollama ps`.
- **Data facts (read-only checks of `mcu_guide_stage2`, 2026-12-02):**
  - **Continuities:** 12. The MCU has 86 titles (44 movies, 42 seasons).
  - **Timeline:** `timeline_entries.chronology_order` 0 means "not placed yet". Two MCU titles have it, and so do many in other continuities. The Sony Spider-Man Universe has titles that share an order number.
  - **Same names:**
    - "Blade" (the 1998 film and the undated MCU film).
    - "Daredevil" (the 2003 film, 3 Netflix seasons) and "Daredevil: Born Again" (3 seasons).
    - "Logan Howlett", alias "Wolverine", exists in both the MCU and the X-Men Universe.
  - **Recasts:** for example Bruce Banner, played by "Edward Norton, Mark Ruffalo". 58 names in `played_by` have no `people` row (stage 1), so the full actor list comes from `characters.played_by_raw`.
  - **Sizes:** the biggest cast is 41 characters (one film). The most titles for one character is 13. 4 titles have no Wikipedia article. Chunks are at most 1,200 characters (877 on average).
  - **Trigram scores:** with `greatest(similarity(name, q), word_similarity(q, name))`:
    - 'robert downey' gives "Robert Downey Jr." 1.00 and "Rob Delaney" 0.30.
    - 'scarlet johanson' gives "Scarlett Johansson" 0.71.
    - 'spiderman' gives each "Spider-Man: …" film 0.62.
    - 'Iron Man' gives "Iron Man", "Iron Man 2" and "Iron Man 3" each 1.00, and plain `similarity` breaks the tie.

## Review Focus

1. **The model passes a name instead of a ref, or a name that fits several records** ("Iron Man" to `get_title`; "Quiet Town" with two seasons; "Mira Vale" in two continuities).
   - **Expected:** a unique exact name works like its ref. An ambiguous name returns an error to the model that lists the candidates with their refs, years, seasons and continuities. Nothing is guessed, and nothing crashes.
   - **Tests:** `test_resolve_title_by_exact_name_and_by_ref`, `test_resolve_title_lists_candidates_when_ambiguous` (Task 2), `test_get_cast_accepts_exact_name` (Task 6).
2. **The model calls a tool that doesn't exist, or sends missing, empty, null or wrongly typed arguments** (`get_titel`, `{}`, `{"kind": null}`, `"titles": "title:movie:1"` instead of a list).
   - **Expected:** the problem goes back to the model as the tool's result. The step shows it as an error, and the turn continues.
   - **Tests:** `test_unknown_tool_is_an_error_result`, `test_missing_argument_is_an_error_result`, `test_null_and_empty_optional_arguments_use_defaults`, `test_single_string_is_accepted_for_a_list` (Task 6), `test_tool_error_goes_back_to_the_model_and_the_turn_continues` (Task 8).
3. **The model keeps calling tools** and never answers.
   - **Expected:** after 6 tool rounds, one more model call without tools, then the answer with a fixed "may be incomplete" note, and `incomplete=True`.
   - **Test:** `test_round_cap_forces_an_answer_and_marks_it_incomplete` (Task 8).
4. **The model returns an empty answer** (no text and no tool calls).
   - **Expected:** a fixed fallback sentence instead of a blank answer.
   - **Test:** `test_empty_answer_gets_fallback_text` (Task 8).
5. **Ollama isn't running, or the chat model isn't pulled.**
   - **Expected:** the chat prints one line that says how to fix it, and stays open. The half-finished turn doesn't go into the history.
   - **Tests:** `test_unreachable_ollama_says_how_to_start_it`, `test_missing_model_says_how_to_pull_it` (Task 7), `test_model_error_keeps_chat_open_and_history_clean` (Task 9).

## Decisions

These are the plan's own rulings, where the spec leaves the call to the builder or the brief asked for one. Each says what it costs if it's wrong.

- **Chat model: `qwen3:8b` (5.2 GB download), for the owner to approve before `ollama pull`.**
  - **Why:** it is the spec's own example. It is an 8B model with tool calling in Ollama, and it fits the 16 GB Mac with room for Postgres, the embedder and a browser (about 7 GB in memory at the chosen context, see `num_ctx`).
  - **Alternative for stage 5's model comparison:** `qwen3.5:9b`. It is newer but a 6.6 GB download, of which 0.9 GB is a vision part we don't need.
  - **Pinned:** `CHAT_MODEL=qwen3:8b` in the owner's `.env`, and the same value as the code default.
  - **Cost if wrong:** one `ollama pull` of another model and one line in `.env`.
- **Context: `CHAT_NUM_CTX=12288`, always sent as `options.num_ctx`.**
  - **Budget:**
    - System prompt and tool definitions: about 1,500 tokens.
    - The last 6 turns of question and answer: about 2,000.
    - A worst-case turn: about 6,000 (3 plot searches of 5 passages each, plus 3 small tools).
    - The answer.
  - **Memory:** 8,192 would be too tight for that worst case. 16,384 would add another 0.6 GB of cache on a 16 GB Mac.
  - **Cost if wrong:** one setting. The terminal shows each turn's prompt size, so stage 5 can tune it.
- **Thinking off: `CHAT_THINK=false`, sent as `think`.** qwen3 thinks by default, which adds hundreds of tokens of hidden reasoning before every tool call. That is slow on an M1 Pro. Stage 5 can compare.
  - **Cost:** possibly worse tool choices. That is what the eval will show.
- **Sampling: the model's own defaults** (for qwen3:8b: temperature 0.6, top_k 20, top_p 0.95). Stages 4 and 5 can pin them for repeatable evals. Cost: none now.
- **Text streams as the model writes it**, in every round, because the spec's loop says to stream the answer.
  - **Text before a tool call:** text the model writes before calling a tool is shown too. qwen3 usually writes none. A later round's text starts after a blank line.
  - **What the model sees:** that pre-tool text is left out of the assistant message sent back to the model. qwen3's template would otherwise drop the tool calls of a message that also has content.
  - **Cost:** a rare "Let me check." line in the answer.
- **Round cap:**
  - **Counting:** a round is one model reply that asks for tools, whatever the number of calls in it. Its tools run in order.
  - **At 6 rounds:** one last model call goes out without tools, with the user-role message `LIMIT_INSTRUCTION`. A user role is used because qwen3's template only shows system messages at the start.
  - **The note:** the loop itself appends `INCOMPLETE_NOTE` to the answer, so the "incomplete" notice never depends on the model remembering to say it.
- **Citations: each turn lists the sources its tools used, under the answer** (the spec's second option). There are no inline markers.
  - **Who picks the sources:** each tool names what it is based on.
    - `get_title` and `get_cast`: the title.
    - `get_appearances`: the character or actor.
    - `get_watch_order`: the continuity list.
    - `search_plots`: each article section it returned.
    - `search` names no source, because it only finds refs.
  - **Order:** first use, with no duplicates.
  - **Why:** an 8B model often garbles numbered markers. This list is exact and costs no prompt rules.
  - **Cost:** a listed plot passage may not have been used in the answer. Stage 5 can switch to markers if the eval shows the need.
- **Past tool results are not re-sent.** The history holds only the user's questions and the final answers, trimmed to the last `MAX_HISTORY_TURNS = 6` turns. Every new question gets fresh tool calls.
  - **Why:** old results would fill an 8B model's context, and the browser (stage 6) only keeps text. It also follows the anti-goal: answers come from this turn's tool results, not from memory.
  - **Cost:** a follow-up like "and who directed it?" needs one more `search` round.
- **Tool inputs take a ref or an exact name.**
  - **An exact name** matches case-insensitively, against title names, character names and aliases, or actor names.
  - **Ambiguous or no exact match:** an error that lists up to 5 candidates with refs. There is no fuzzy auto-pick, so the model never gets a silently wrong record.
  - **Cost:** sometimes one extra round.
- **Tool arguments are pydantic models.** Each one gives both the JSON schema the model sees and the validation, like Swift's `Codable` giving both the format and the decoding.
  - **Clean-up:** a shared base drops `null` and `""` values and ignores unknown keys, which small models send often. The schema loses pydantic's `title` keys.
  - **The definition test:** one test pins the exact definition of `get_title`, so the owner can see what the model receives.
- **Errors:**
  - **Expected problems** go back to the model as `{"error": "..."}`: an unknown tool, bad arguments, an unknown or ambiguous name, a title outside a list, or the embedder failing.
  - **Anything else** (a bug, or the database going down) is raised loudly. The terminal shows the traceback rather than letting the model say "I couldn't find it".
- **Compact tool results:**
  - **Format:** JSON without spaces, with `None` fields dropped. Empty lists are kept, because "no post-credit scenes" is a fact.
  - **Top-N:** `search` 10, `get_cast` 50, `get_watch_order` 30 per call, `search_plots` 5 passages, `get_appearances` 40 titles per character.
  - **Labels:** every item carries `ref` and a `label` that already includes year, kind and continuity, for example `"Copper Falcon (2008 movie, MCU)"`.
- **Source refs:**
  - **The forms:** `title:<movie|show>:<MCUAPI id>`, `character:<MCUAPI id>`, `actor:<MCUAPI id>`, `wiki:<chunk id>`, `continuity:<name>`.
  - **Why MCUAPI ids:** they are stable across re-imports and match what MCUAPI shows. Chunk ids are ours, stable while the chunk's text is unchanged.
- **Trigram search: the `pg_trgm` extension, added by migration `0003`, with no indexes.** A few hundred rows scan in well under a millisecond.
  - **Score:** `greatest(similarity, word_similarity)`, at least `MIN_SCORE = 0.4` (see the data facts).
  - **Ties:** higher plain `similarity` first, then MCU first, then label.
- **Watch order:**
  - **Release order:** the continuity's titles by release date, undated last.
  - **Story order:** `timeline_entries` with `chronology_order > 0`, then release date. Titles with order 0 or no entry are listed apart as `not_placed`.
  - **Window:** 30 items, moved with `after` and `before`.
- **`ollama==0.6.3`, pinned exactly.** 0.6.4 is one day old. Move up after it has been out a few weeks. Cost: none.
- **One read session per turn.** The CLI opens a session around each turn, and all its tool calls read in one transaction.

---

## File structure

```
Makefile                                   # + chat target (modify)
.env.example                               # + CHAT_MODEL, CHAT_NUM_CTX, CHAT_THINK (modify)
README.md                                  # + "Chat in the terminal" (modify)
backend/
  pyproject.toml                           # + ollama==0.6.3, pydantic (modify, + uv.lock)
  migrations/versions/0003_trigram_search.py
  src/mcu_guide/
    config.py                              # + 3 chat settings (modify)
    embeddings.py                          # + embed_query, query prefixes (modify)
    cli.py                                 # + `chat` sub-command (modify)
    services/__init__.py                   # docstring: shared by the agent now, REST later
    services/refs.py                       # source refs: format and parse
    services/summaries.py                  # TitleSummary, CharacterSummary, ActorSummary + labels
    services/lookup.py                     # QueryError, trigram search, resolve a name or ref
    services/titles.py                     # title details, cast, continuities, watch order
    services/appearances.py                # a character's or an actor's titles
    services/plots.py                      # vector search over wiki chunks
    agent/__init__.py
    agent/events.py                        # Source, ToolStep, AnswerDelta, TurnDone, event_payload
    agent/tools.py                         # argument models, definitions, Toolbox
    agent/model.py                         # ChatMessage, ToolCall, ChatModel, OllamaChatModel
    agent/prompt.py                        # the system prompt
    agent/loop.py                          # trim_history, run_turn
    agent/terminal.py                      # run_chat: the terminal conversation
  tests/
    fakes/catalog.py                       # seed_catalog: invented records for services and tools
    fakes/chat_model.py                    # FakeChatModel: scripted replies
    fakes/embedder.py                      # + embed_query, query_vectors (modify)
    test_refs.py, test_lookup.py, test_titles_service.py,
    test_appearances_service.py, test_plots_service.py
    test_tools.py, test_chat_model.py, test_loop.py, test_terminal.py
    test_config.py, test_schema.py, test_schema_version.py,
    test_embeddings.py, test_cli.py        # (modify)
```

---

### Task 1: Settings, dependencies and the trigram migration

**Files:**
- Create: `backend/migrations/versions/0003_trigram_search.py`
- Modify: `backend/pyproject.toml` (+ `uv.lock`), `backend/src/mcu_guide/config.py`, `.env.example`, `backend/tests/test_config.py`, `backend/tests/test_schema.py`, `backend/tests/test_schema_version.py`

**Interfaces:**
- Produces:
  - `Settings`, new fields:
    - `chat_model: str = "qwen3:8b"`
    - `chat_num_ctx: int = 12288`
    - `chat_think: bool = False`
  - **Migration `0003`** (`down_revision = "0002"`):
    - `upgrade()` runs `CREATE EXTENSION IF NOT EXISTS pg_trgm`.
    - `downgrade()` runs `DROP EXTENSION IF EXISTS pg_trgm`.

- [ ] **Step 1: Add the dependencies.** In `backend/`, run `uv add "ollama==0.6.3" "pydantic>=2.14"`. pydantic is already installed through pydantic-settings, and it becomes a direct dependency because the tools import it.
  - **Expected:** `uv sync` succeeds, and `uv.lock` changes.

- [ ] **Step 2: Write the failing tests.**
  - **`test_config.py`:** `test_chat_settings_have_defaults`. It checks the three defaults above (using the existing `SettingsWithoutEnvFile` subclass) and that `CHAT_MODEL=other:1b` set with `monkeypatch.setenv` wins.
  - **`test_schema.py`:**

    ```python
    def test_trigram_similarity_is_available(engine: Engine) -> None:
        with engine.connect() as connection:
            score = connection.scalar(text("SELECT similarity('Copper Falcon', 'Coper Falcon')"))
        assert score is not None and score > 0.5
    ```

  - **`test_schema_version.py`:** expect `"0003"` in both asserts.

- [ ] **Step 3: Run them.** Run `cd backend && uv run pytest tests/test_config.py tests/test_schema.py tests/test_schema_version.py -v`.
  - **Expected:** FAIL. The settings are missing, `similarity()` doesn't exist, and the revision is `0002`.

- [ ] **Step 4: Implement.**
  - **Settings:** add the three fields to `config.py`, each with a one-line comment: that the model must be pulled, why `num_ctx` is set, and that thinking is off for speed.
  - **Migration:** write `0003_trigram_search.py` by hand, with a docstring saying what pg_trgm is for (the `search` tool's typo-tolerant name search).
  - **`.env.example`:** document the three keys, with `ollama pull qwen3:8b`.

- [ ] **Step 5: Run the whole suite and migrate.** Run `uv run pytest -q && cd .. && make migrate`.
  - **Expected:** every test passes, and `mcu_guide_stage3` is at `0003`.
  - **Check:** `alembic downgrade 0002 && alembic upgrade head` also works against `mcu_guide_stage3`.
  - **CI:** the `pgvector/pgvector:pg18` image is built on the official Postgres image, which ships pg_trgm as a contrib extension. The first CI run after the push confirms it.

---

### Task 2: Test catalog, refs, summaries and name lookup

**Files:**
- Create: `backend/tests/fakes/catalog.py`, `backend/src/mcu_guide/services/__init__.py`, `services/refs.py`, `services/summaries.py`, `services/lookup.py`, `backend/tests/test_refs.py`, `backend/tests/test_lookup.py`

**Interfaces:**
- Consumes: the models (plans 1 and 2), `split_played_by` (`importer/records.py`).
- Produces in `services.refs`:
  - **Ref types:**
    - `@dataclass(frozen=True) class TitleRef: kind: TitleKind; source_id: int`
    - `@dataclass(frozen=True) class CharacterRef: source_id: int`
    - `@dataclass(frozen=True) class ActorRef: source_id: int`
    - `@dataclass(frozen=True) class ChunkRef: chunk_id: int`
    - `Ref = TitleRef | CharacterRef | ActorRef | ChunkRef`
  - `format_ref(ref: Ref) -> str`: gives `"title:movie:1"`, `"title:show:2"`, `"character:3"`, `"actor:4"` or `"wiki:5"`.
  - `parse_ref(text: str) -> Ref | None`:
    - **Tolerates:** surrounding spaces, square brackets and quotes, because models copy refs that way.
    - **`None`:** returned when the text isn't a ref, since it may be a name.
  - `continuity_ref(name: str) -> str` gives `"continuity:MCU"`. It is only ever formatted, never parsed.
- Produces in `services.summaries`. Each class has a `from_row(...)` classmethod that takes the ORM object.
  - `TitleSummary`: `id: int`, `ref: TitleRef`, `name: str`, `season: int | None`, `release_date: date | None`, `continuity: str`, `is_mcu: bool`.
    - **`label` property:**
      - A movie: `"Copper Falcon (2008 movie, MCU)"`.
      - A season: `"Quiet Town season 1 (2021 show, MCU)"`.
      - No date: `"Night Market (undated movie, MCU)"`.
  - `CharacterSummary`: `id: int`, `ref: CharacterRef`, `name: str`, `alias: str | None`, `continuity: str`, `is_mcu: bool`, `actors: tuple[str, ...]`.
    - **`actors`:** from `split_played_by(played_by_raw)`, so actors without a `people` row are kept.
    - **`label` property:** `"Mira Vale, alias Copper Falcon (MCU character)"`, or `"Town Mayor (MCU character)"` without an alias.
    - **`recast` property:** `len(actors) > 1`.
  - `ActorSummary`: `id: int`, `ref: ActorRef`, `name: str`.
    - **`label` property:** `"Rowan Pike (actor)"`.
  - `Summary = TitleSummary | CharacterSummary | ActorSummary`
- Produces in `services.lookup`:
  - **Errors:** `class QueryError(Exception)`. Its message, written for a person or the agent, says what went wrong and what to do. Every service raises it for expected problems.
  - **Types:** `class EntityType(StrEnum): TITLE = "title"; CHARACTER = "character"; ACTOR = "actor"`.
  - **Constants:** `SEARCH_LIMIT = 10`, `MIN_SCORE = 0.4`, `CANDIDATE_LIMIT = 5`.
  - **A search hit:** `@dataclass(frozen=True) class NameMatch: item: Summary; score: float`.
  - `search_names(session, query: str, types: Collection[EntityType] = tuple(EntityType), limit: int = SEARCH_LIMIT) -> list[NameMatch]`:
    - **One query per type:**
      - Titles score `title`.
      - Characters score the better of `name` and `alias`.
      - People score `name`.
    - **Score:** `greatest(similarity(col, q), word_similarity(q, col))`, at least `MIN_SCORE`.
    - **Sort:** score descending, then plain `similarity` descending, then MCU first, then `label`.
  - `resolve_title(session, text: str) -> TitleSummary`
  - `resolve_character_or_actor(session, text: str) -> CharacterSummary | ActorSummary`
  - **How both resolve:**
    1. **A ref of the right type:** look it up. A missing record raises `QueryError(f"Nothing has the ref '{text}'.")`. A ref of the wrong type raises `QueryError(f"'{text}' is not a title ref.")`, or "not a character or actor ref".
    2. **Otherwise an exact name:** a case-insensitive exact match on the allowed columns (a title name; a character name or alias; an actor name). Exactly one match is returned.
    3. **Several exact matches:** `QueryError(f"'{text}' matches several titles. Call again with one of these refs: {candidates}")`.
    4. **No exact match:** `search_names` on the allowed types.
       - **Hits:** `QueryError(f"Nothing is named exactly '{text}'. Closest matches: {candidates}. Call again with one of these refs.")`.
       - **No hits:** `QueryError(f"Nothing matches '{text}'. Try the search tool with another spelling.")`.
    - **Candidate format:** up to `CANDIDATE_LIMIT` items, as `"<ref> <label>"` joined by `"; "`.
- Produces (test support, `tests/fakes/catalog.py`):
  - `seed_catalog(session_factory: sessionmaker[Session]) -> None`. It inserts the records below with these fixed ids, and is shared by Tasks 2–6 and 9.
  - **Constants for the tests:** `FALCON_2008 = 1`, `FALCON_RETURNS = 2`, `FALCON_1998 = 3`, `NIGHT_MARKET = 4`, `QUIET_TOWN_S1 = 5`, `QUIET_TOWN_S2 = 6` (title ids), `MIRA_MCU = 1`, `MIRA_OLD = 2`, `MAYOR = 3`, `RIVAL = 4` (character ids), `PLOT_CHUNK = 2`.

| Table | Invented rows (id = MCUAPI source id unless noted) |
|---|---|
| titles | 1 movie "Copper Falcon" 2008-05-02, MCU, phase 1, "Infinity Saga", director "Dana Example", box office 585000000, 126 min, overview "Mira Vale builds a flying suit."; 2 movie "Copper Falcon Returns" 2010-05-07, MCU; 3 movie "Copper Falcon" 1998-08-21, continuity "Old Falcon Trilogy", `is_mcu` false; 4 movie "Night Market", no date, MCU; id 5 = show 1 "Quiet Town" season 1, 2021-01-15, last aired 2021-03-05, 9 episodes, MCU; id 6 = show 2 "Quiet Town" season 2, 2023-10-06, MCU |
| characters | 1 "Mira Vale", alias "Copper Falcon", MCU, played by "Rowan Pike, Ellis Thorne"; 2 "Mira Vale", alias "Copper Falcon", "Old Falcon Trilogy", played by "Casey Morrow"; 3 "Town Mayor", MCU, played by "Casey Morrow, Sam Unlisted" (no `people` row for Sam); 4 "Old Rival", MCU, played by "Jordan Vance" |
| people, character_actors | 1 Rowan Pike → 1; 2 Ellis Thorne → 1; 3 Casey Morrow → 2 and 3; 4 Jordan Vance → 4 |
| appearances | Mira (1): titles 1 and 2 main, title 5 cameo; Mira (2): title 3 main; Mayor: title 5 supporting, title 6 main; Rival: title 1 supporting |
| post_credit_scenes | title 1: "A stranger waits in the hangar." (teases title 2); title 1: "Mira eats a sandwich." (stinger) |
| timeline_entries | MCU: title 2 → 1, title 1 → 2, title 5 → 3, title 6 → 4, title 4 → 0; "Old Falcon Trilogy": title 3 → 1 |
| wiki | article 1 "Copper Falcon (2008 film)" ← title 1, chunks 1 Introduction `[1,0,0]`, 2 Plot `[0,1,0]` ("Mira Vale escapes the cave in a copper suit."), 4 Plot `[1,0,0]` with model `"old-embed"`; article 2 "Quiet Town (TV series)" ← titles 5 and 6, chunk 3 Premise `[0,0,1]`. Every other chunk uses model `"fake-embed"`. Title 2 has no article |

- [ ] **Step 1: Write the failing tests.**

`tests/test_refs.py`:

```python
def test_format_and_parse_round_trip() -> None:
    for ref in [TitleRef(TitleKind.SHOW, 2), CharacterRef(3), ActorRef(4), ChunkRef(5)]:
        assert parse_ref(format_ref(ref)) == ref
    assert format_ref(TitleRef(TitleKind.MOVIE, 1)) == "title:movie:1"

def test_parse_ref_tolerates_brackets_quotes_and_spaces() -> None:
    assert parse_ref(' ["title:movie:1"] ') == TitleRef(TitleKind.MOVIE, 1)

def test_parse_ref_returns_none_for_names_and_malformed_refs() -> None:
    for text in ["Iron Man", "title:film:1", "title:movie:x", "actor:", "wiki:1:2"]:
        assert parse_ref(text) is None
```

`tests/test_lookup.py`, where every test seeds `seed_catalog`:

```python
def test_search_tolerates_typos_and_finds_aliases(session_factory) -> None:
    labels = [m.item.label for m in search_names(s, "coper falcon")]
    assert labels[0] == "Copper Falcon (2008 movie, MCU)"   # ties with the alias; "C" sorts before "M"
    assert {"Copper Falcon (1998 movie, Old Falcon Trilogy)",
            "Mira Vale, alias Copper Falcon (MCU character)"} <= set(labels)

def test_search_can_be_limited_to_one_type(session_factory) -> None:
    assert {type(m.item) for m in search_names(s, "casey morow", [EntityType.ACTOR])} == {ActorSummary}

def test_search_drops_weak_matches(session_factory) -> None:
    assert search_names(s, "zebra") == []

def test_search_ranks_exact_names_before_longer_ones(session_factory) -> None:
    # "Copper Falcon" and "Copper Falcon Returns" both have word_similarity 1.0
    assert search_names(s, "Copper Falcon", [EntityType.TITLE])[-1].item.name == "Copper Falcon Returns"

def test_resolve_title_by_exact_name_and_by_ref(session_factory) -> None:   # Review Focus 1
    assert resolve_title(s, "copper falcon returns").id == FALCON_RETURNS
    assert resolve_title(s, "title:show:2").id == QUIET_TOWN_S2

def test_resolve_title_lists_candidates_when_ambiguous(session_factory) -> None:   # Review Focus 1
    with pytest.raises(QueryError) as error:
        resolve_title(s, "Quiet Town")
    assert "title:show:1 Quiet Town season 1 (2021 show, MCU)" in str(error.value)
    assert "title:show:2 Quiet Town season 2 (2023 show, MCU)" in str(error.value)

def test_resolve_title_suggests_closest_when_no_exact_name(session_factory) -> None: ...
    # "Coper Falcon Returns" -> QueryError naming title:movie:2, "Call again with one of these refs."
def test_resolve_title_rejects_missing_and_wrong_type_refs(session_factory) -> None: ...
    # "title:movie:99" -> "Nothing has the ref"; "actor:1" -> "is not a title ref"
def test_resolve_character_or_actor_by_alias_actor_name_and_ambiguity(session_factory) -> None: ...
    # "Ellis Thorne" -> ActorSummary; "Town Mayor" -> CharacterSummary;
    # "Copper Falcon" (alias of two characters) -> QueryError listing character:1 and character:2
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_refs.py tests/test_lookup.py -v`.
  - **Expected:** FAIL (module not found).

- [ ] **Step 3: Implement.**
  - **`services/__init__.py`:** a docstring saying these functions are the one place that reads the catalog, shared by the agent's tools now and the REST endpoints in stage 7.
  - **`refs.py`:** a regex per ref form.
  - **`summaries.py`.**
  - **`lookup.py`:** explicit `select()` statements with `func.similarity`, `func.word_similarity`, `func.greatest` and `func.lower`.
  - **`tests/fakes/catalog.py`:** plain ORM rows in one `session_factory.begin()` block.

- [ ] **Step 4: Run them.** Same command.
  - **Expected:** all PASS.

---

### Task 3: Title services: details, cast and watch order

**Files:**
- Create: `backend/src/mcu_guide/services/titles.py`, `backend/tests/test_titles_service.py`

**Interfaces:**
- Consumes: `TitleSummary`, `CharacterSummary`, `QueryError` (Task 2).
- Produces in `services.titles`:
  - **Details:**
    - `@dataclass(frozen=True) class SceneInfo: description: str; is_stinger: bool; teases: TitleSummary | None`
    - `@dataclass(frozen=True) class TitleDetails`:
      - `summary: TitleSummary`
      - `number_episodes: int | None`, `last_aired_date: date | None`
      - `phase: int | None`, `saga: str | None`, `directed_by: str | None`
      - `box_office_usd: int | None`, `duration_minutes: int | None`, `overview: str | None`
      - `scenes: list[SceneInfo]`: ordered by scene id.
    - `title_details(session, title_id: int) -> TitleDetails`
  - **Cast:**
    - `@dataclass(frozen=True) class CastMember: character: CharacterSummary; role_type: str | None`
    - `title_cast(session, title_id: int) -> list[CastMember]`: ordered main, supporting, cameo, then no role, and by name within each.
  - **Continuities:**
    - `continuity_names(session) -> list[str]`: the distinct `titles.continuity` values, sorted.
    - `find_continuity(session, text: str) -> str`: the stored name, matched case-insensitively. Otherwise it raises `QueryError(f"There is no continuity named '{text}'. Known continuities: {', '.join(names)}.")`.
  - **Watch order:**
    - `class WatchOrder(StrEnum): RELEASE = "release"; STORY = "story"`
    - `WATCH_LIMIT = 30`
    - `@dataclass(frozen=True) class WatchList`:
      - `continuity: str`, `order: WatchOrder`
      - `total: int`: the length of the whole ordered list.
      - `first: int`: the 1-based position of `items[0]`.
      - `items: list[TitleSummary]`
      - `not_placed: list[TitleSummary]`
    - `watch_order(session, continuity: str, order: WatchOrder, after_id: int | None = None, before_id: int | None = None, limit: int = WATCH_LIMIT) -> WatchList`:
      - **Release:** the continuity's titles by `release_date` (nulls last), then kind, season and id. `not_placed` is empty.
      - **Story:** each of the continuity's titles at its smallest `chronology_order > 0`, ordered by that, then release date and id. `not_placed` holds the continuity's titles with no such entry, by release date.
      - **The window:**
        - `after_id` keeps the items after that title.
        - `before_id` keeps the items before it.
        - Both keep the items between them.
        - Then the window keeps the first `limit` items, or the last `limit` items when only `before_id` is given.
      - **Errors:** a title that isn't in the ordered list raises `QueryError(f"{label} is not in the {continuity} {order} order list.")`.

- [ ] **Step 1: Write the failing tests** in `tests/test_titles_service.py`:

```python
def test_title_details_include_scenes_with_teased_title(session_factory) -> None:
    details = title_details(s, FALCON_2008)
    assert (details.directed_by, details.box_office_usd, details.phase) == ("Dana Example", 585000000, 1)
    assert [(x.description, x.is_stinger, x.teases and x.teases.id) for x in details.scenes] == [
        ("A stranger waits in the hangar.", False, FALCON_RETURNS), ("Mira eats a sandwich.", True, None)]

def test_show_details_have_season_episodes_and_last_aired(session_factory) -> None: ...

def test_cast_orders_by_role_and_keeps_every_actor_of_a_recast(session_factory) -> None:
    cast = title_cast(s, FALCON_2008)
    assert [(m.character.name, m.role_type) for m in cast] == [("Mira Vale", "main"), ("Old Rival", "supporting")]
    assert cast[0].character.actors == ("Rowan Pike", "Ellis Thorne") and cast[0].character.recast

def test_cast_keeps_actors_without_a_people_row(session_factory) -> None:
    # Town Mayor in Quiet Town season 2 -> actors ("Casey Morrow", "Sam Unlisted")

def test_find_continuity_is_case_insensitive_and_lists_names_when_unknown(session_factory) -> None: ...

def test_release_order_puts_undated_titles_last(session_factory) -> None:
    items = watch_order(s, "MCU", WatchOrder.RELEASE).items
    assert [t.id for t in items] == [FALCON_2008, FALCON_RETURNS, QUIET_TOWN_S1, QUIET_TOWN_S2, NIGHT_MARKET]

def test_story_order_follows_timeline_and_lists_unplaced_titles_apart(session_factory) -> None:
    result = watch_order(s, "MCU", WatchOrder.STORY)
    assert [t.id for t in result.items] == [FALCON_RETURNS, FALCON_2008, QUIET_TOWN_S1, QUIET_TOWN_S2]
    assert [t.id for t in result.not_placed] == [NIGHT_MARKET] and result.total == 4

def test_watch_order_window_after_before_and_between(session_factory) -> None:
    after = watch_order(s, "MCU", WatchOrder.RELEASE, after_id=FALCON_RETURNS, limit=2)
    assert ([t.id for t in after.items], after.first, after.total) == ([QUIET_TOWN_S1, QUIET_TOWN_S2], 3, 5)
    before = watch_order(s, "MCU", WatchOrder.RELEASE, before_id=QUIET_TOWN_S2, limit=2)
    assert [t.id for t in before.items] == [FALCON_RETURNS, QUIET_TOWN_S1] and before.first == 2
    # between FALCON_2008 and QUIET_TOWN_S2 -> [FALCON_RETURNS, QUIET_TOWN_S1]

def test_watch_order_rejects_a_title_from_another_continuity(session_factory) -> None:
    with pytest.raises(QueryError, match="is not in the MCU release order list"):
        watch_order(s, "MCU", WatchOrder.RELEASE, after_id=FALCON_1998)
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_titles_service.py -v`.
  - **Expected:** FAIL (module not found).

- [ ] **Step 3: Implement** `services/titles.py`.
  - **Style:** explicit `select()` statements. The cast is one join of `Appearance` and `Character`, ordered with a `case()` on `role_type`.
  - **The window:** built in Python on the ordered list, because it is at most a few hundred rows.

- [ ] **Step 4: Run them.** Same command.
  - **Expected:** all PASS.

---

### Task 4: Appearances of a character or an actor

**Files:**
- Create: `backend/src/mcu_guide/services/appearances.py`, `backend/tests/test_appearances_service.py`

**Interfaces:**
- Consumes: `TitleSummary`, `CharacterSummary`, `ActorSummary` (Task 2).
- Produces in `services.appearances`:
  - **Types:**
    - `@dataclass(frozen=True) class TitleAppearance: title: TitleSummary; role_type: str | None`
    - `@dataclass(frozen=True) class CharacterAppearances: character: CharacterSummary; titles: list[TitleAppearance]`. The titles are by release date (nulls last), then season.
    - `@dataclass(frozen=True) class ActorAppearances: actor: ActorSummary; characters: list[CharacterAppearances]`. The characters are by name, then continuity.
  - **Functions:**
    - `character_appearances(session, character_id: int) -> CharacterAppearances`
    - `actor_appearances(session, person_id: int) -> ActorAppearances`: the characters come through `character_actors`. Each character lists all its titles, because MCUAPI doesn't say which actor of a recast appears in which title.

- [ ] **Step 1: Write the failing tests:**

```python
def test_character_appearances_in_release_order_with_roles(session_factory) -> None:
    result = character_appearances(s, MIRA_MCU)
    assert [(a.title.id, a.role_type) for a in result.titles] == [
        (FALCON_2008, "main"), (FALCON_RETURNS, "main"), (QUIET_TOWN_S1, "cameo")]

def test_actor_appearances_cover_every_character_they_played(session_factory) -> None:
    result = actor_appearances(s, 3)   # Casey Morrow
    assert [(c.character.name, c.character.continuity) for c in result.characters] == [
        ("Mira Vale", "Old Falcon Trilogy"), ("Town Mayor", "MCU")]

def test_actor_of_a_recast_gets_all_titles_of_the_character(session_factory) -> None:
    result = actor_appearances(s, 2)   # Ellis Thorne, one of Mira Vale's two actors
    assert len(result.characters[0].titles) == 3 and result.characters[0].character.recast
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_appearances_service.py -v`.
  - **Expected:** FAIL.

- [ ] **Step 3: Implement** `services/appearances.py`.

- [ ] **Step 4: Run them.** Same command.
  - **Expected:** all PASS.

---

### Task 5: Query embeddings and plot search

**Files:**
- Create: `backend/src/mcu_guide/services/plots.py`, `backend/tests/test_plots_service.py`
- Modify: `backend/src/mcu_guide/embeddings.py`, `backend/tests/fakes/embedder.py`, `backend/tests/test_embeddings.py`

**Interfaces:**
- Consumes: `WikiChunk`, `WikiArticle`, `Title` (plan 2); `TitleRef` (Task 2).
- Produces in `embeddings`:
  - `QUERY_PREFIXES: dict[str, str] = {"nomic-embed-text": "search_query: "}` and `query_prefix(model: str) -> str`. They work like `document_prefix`.
  - **On `Embedder` (the protocol):** `embed_query(self, text: str) -> list[float]`.
  - **On `OllamaEmbedder`:** `embed_query` sends one prefixed input.
    - **Shared request code:** `embed_documents` and `embed_query` share a private `_embed(inputs: list[str]) -> list[list[float]]` that keeps today's errors and checks.
- Produces (test support): `FakeEmbedder` gains:
  - `query_vectors: dict[str, list[float]]`: a fixed vector per question. Any other text gets the hash vector.
  - `queries: list[str]`: records each question.
  - `embed_query`: raises `EmbeddingError` when `fail` is set.
- Produces in `services.plots`:
  - `PLOT_RESULTS = 5`
  - `@dataclass(frozen=True) class PlotPassage`:
    - `chunk_id: int`
    - `article_title: str`, `article_url: str`
    - `section: str`, `text: str`
    - `similarity: float`: `1 - cosine distance`.
    - `titles: tuple[TitleRef, ...]`: every title linked to the passage's article, by kind and source id.
  - `search_plots(session, query_vector: Sequence[float], model: str, title_ids: Collection[int] | None = None, limit: int = PLOT_RESULTS) -> list[PlotPassage]`:
    - **Which chunks:** only chunks whose `embedding_model == model`, so vectors from another model are never compared.
    - **`title_ids`:** limits the search to the articles those titles link to.
    - **Order:** cosine distance, then chunk id.
  - `titles_without_article(session, title_ids: Collection[int]) -> list[int]`
  - `embedded_chunk_count(session, model: str) -> int`

- [ ] **Step 1: Write the failing tests.**
  - **`test_embeddings.py`:**
    - `test_query_prefix_for_nomic_and_unknown_model`.
    - `test_embed_query_sends_one_prefixed_input`. It expects the body `{"model": ..., "input": ["search_query: Who?"], "truncate": False}` and returns that one vector.
  - **`test_plots_service.py`** (catalog seeded):

```python
def test_closest_chunks_first_and_only_from_the_same_model(session_factory) -> None:
    passages = search_plots(s, [0.0, 1.0, 0.1], "fake-embed")
    assert [p.chunk_id for p in passages][:1] == [PLOT_CHUNK]
    assert 4 not in [p.chunk_id for p in passages]          # the "old-embed" chunk
    assert passages[0].titles == (TitleRef(TitleKind.MOVIE, 1),)

def test_title_filter_limits_to_their_articles_and_shared_articles_list_every_title(session_factory) -> None:
    passages = search_plots(s, [1.0, 0.0, 0.0], "fake-embed", title_ids=[QUIET_TOWN_S1])
    assert [p.chunk_id for p in passages] == [3]
    assert passages[0].titles == (TitleRef(TitleKind.SHOW, 1), TitleRef(TitleKind.SHOW, 2))

def test_titles_without_article_and_embedded_chunk_count(session_factory) -> None:
    assert titles_without_article(s, [FALCON_2008, FALCON_RETURNS]) == [FALCON_RETURNS]
    assert (embedded_chunk_count(s, "fake-embed"), embedded_chunk_count(s, "other")) == (3, 0)
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_embeddings.py tests/test_plots_service.py -v`.
  - **Expected:** FAIL.

- [ ] **Step 3: Implement.**
  - **Distance:** `WikiChunk.embedding.cosine_distance(query_vector)`, from the pgvector comparator, as in stage 2's schema test.
  - **Titles per article:** one more query for the linked titles.
  - **Comment:** the module docstring explains why questions need the `search_query: ` prefix, while stored text has `search_document: `.

- [ ] **Step 4: Run them, then once against real data.** Run the same command. Then embed one question with the real `OllamaEmbedder` in `uv run python`, and print the top 3 `search_plots` results against `mcu_guide_stage3`.
  - **Expected:** the tests PASS, and the top passages come from the article the question is about.

---

### Task 6: The six tools

**Files:**
- Create: `backend/src/mcu_guide/agent/__init__.py`, `agent/events.py` (only `Source` in this task), `agent/tools.py`, `backend/tests/test_tools.py`

**Interfaces:**
- Consumes: everything in `services` (Tasks 2–5); `Embedder` (Task 5).
- Produces in `agent.events`:
  - `@dataclass(frozen=True) class Source: ref: str; label: str; url: str | None = None`
- Produces in `agent.tools`:
  - **Errors:** `class ToolError(Exception)`. Raised for expected problems. Its message goes back to the model.
  - **The result:** `@dataclass(frozen=True) class ToolResult`:
    - `content: str`: compact JSON for the model.
    - `summary: str`: one line for people.
    - `sources: tuple[Source, ...] = ()`
    - `ok: bool = True`
  - **Argument models:**
    - `class ToolArgs(BaseModel)` is the base:
      - `model_config = ConfigDict(extra="ignore", frozen=True)`.
      - A `model_validator(mode="before")` drops keys whose value is `None` or `""`, so defaults apply.
    - The models:
      - `SearchArgs(query: str, kind: Literal["any", "title", "character", "actor"] = "any")`
      - `TitleArgs(title: str)`, used by `get_title` and `get_cast`.
      - `AppearancesArgs(who: str)`
      - `WatchOrderArgs(continuity: str = "MCU", order: Literal["release", "story"] = "release", after: str = "", before: str = "")`
      - `PlotArgs(question: str, titles: list[str] = [])`. A `field_validator("titles", mode="before")` turns a single string into a one-item list.
    - Every field has `Field(description=...)`, with the copy in the table below.
  - **Definitions:**
    - `tool_definition(name: str, description: str, args: type[ToolArgs]) -> dict[str, Any]`: Ollama's `{"type": "function", "function": {"name", "description", "parameters"}}`. The parameters are `args.model_json_schema()` with every `"title"` key removed.
    - `TOOL_DEFINITIONS: list[dict[str, Any]]`: the six, in the table's order.
  - `to_json(payload: Mapping[str, Any]) -> str`: `json.dumps` with `separators=(",", ":")` and `ensure_ascii=False`. `None` values are dropped at any depth, and empty lists are kept.
  - **Limits:** `CAST_LIMIT = 50`, `TITLES_PER_CHARACTER_LIMIT = 40`.
  - `class Toolbox`, constructed with `__init__(self, session: Session, embedder: Embedder)`:
    - **`definitions` property:** returns `TOOL_DEFINITIONS`.
    - `run(self, name: str, arguments: Mapping[str, Any]) -> ToolResult`:
      - **Unknown name:** an error result.
      - **Arguments:** validated with the tool's model. A pydantic `ValidationError` becomes an error result: `"Invalid arguments for <tool>: <field>: <message>; ..."`.
      - **The call:** runs the tool. `QueryError`, `ToolError` and `EmbeddingError` become error results.
      - **Error results:** `ok=False`, `content=to_json({"error": message})`, `summary=f"error: {message}"`.
      - **Anything else** is raised.

| Tool | Description (exact copy) | Parameters (description copy) |
|---|---|---|
| `search` | Find movies, TV-show seasons, characters or actors by name. Tolerates typos. Returns up to 10 matches, each with a ref to pass to the other tools. | `query`: A name or part of one, for example "spiderman" or "Wolverine". `kind`: Only this kind of match. |
| `get_title` | Details of one movie or TV-show season: release date, phase, director, box office, continuity, overview and post-credit scenes. | `title`: A title ref from search, such as "title:movie:1", or the exact title. |
| `get_cast` | The characters in one movie or TV-show season, and the actors who play them. | `title`: (same as above) |
| `get_appearances` | Every movie and TV-show season a character or an actor appears in, with release dates. | `who`: A character ref ("character:12"), an actor ref ("actor:3"), or an exact character or actor name. |
| `get_watch_order` | The titles of one continuity in release order or in story (chronological) order, 30 at a time. Use after or before to see other parts of the list. | `continuity`: For example "MCU", "X-Men Universe" or "Sony Spider-Man Universe". `order`: "release" or "story". `after`: Only titles after this one (a ref or exact title). `before`: Only titles before this one. |
| `search_plots` | Search the Wikipedia plot text of movies and shows for the passages most relevant to a question about the story: what happens, who does what, how it ends. Returns up to 5 passages. | `question`: The question, in your own words. `titles`: Only search the plots of these titles (refs or exact titles). |

**What each tool returns.** Every item has `ref` and `label` from the summaries.

| Tool | `content` keys | `summary` example | `sources` |
|---|---|---|---|
| `search` | `matches: [{ref, label, played_by?}]` (`played_by` for characters) | `3 matches: Copper Falcon (2008 movie, MCU), …` (first 3 labels) or `no matches` | none |
| `get_title` | `ref, label, release_date, last_aired_date?, season?, episodes?, phase?, saga?, directed_by?, box_office_usd?, duration_minutes?, overview?, post_credit_scenes: [{description, stinger?, teases?: {ref, label}}]` | the title's label | the title |
| `get_cast` | `title: {ref, label}, cast: [{ref, name, alias?, role?, played_by, recast?}], more?` | `Copper Falcon (2008 movie, MCU): 2 characters` | the title |
| `get_appearances` | a character gives `character: {ref, label, played_by, recast?}, titles: [{ref, label, role?}], note?`. An actor gives `actor: {ref, label}, characters: [{ref, label, also_played_by?, titles: [...]}], note?` | `Mira Vale, alias Copper Falcon (MCU character): 3 titles` | the character or actor |
| `get_watch_order` | `continuity, order, total, from, to, titles: [{n, ref, label}], not_placed?` | `MCU in story order: titles 1–4 of 4` | `continuity:<name>`, labelled `"<name> titles in <order> order"` |
| `search_plots` | `passages: [{ref, article, section, titles, text}], no_plot_text_for?` (labels) | `2 passages, best: Copper Falcon (2008 film) — Plot (0.99)` | one per distinct article and section: `wiki:<chunk id>`, labelled `"Wikipedia: <article> — <section>"`, with the article URL |

- **Recast notes:**
  - **`recast: true`** is only present when there are several actors.
  - **`note`** is `"Several actors played this character; the data doesn't say who played it in which title."` for a character. The actor form uses the same note when any character has `also_played_by`.
- **`search_plots` errors:**
  - **No results, and `embedded_chunk_count == 0`:** raises `ToolError(f"No plot text has been embedded with {model} yet. Run `make embed`.")`.
  - **Every given title lacks an article:** returns empty `passages` and lists them in `no_plot_text_for`.
- **Limits:** when `get_cast` has more than `CAST_LIMIT` members, `more` is the number left out.

- [ ] **Step 1: Write the failing tests** in `tests/test_tools.py`. Use a `toolbox` fixture: `Toolbox(session, FakeEmbedder(dimensions=3, query_vectors={"How does Mira escape?": [0.0, 1.0, 0.0]}))` over the seeded catalog. `content` is read back with `json.loads`.

```python
def test_get_title_definition_is_exactly_what_the_model_sees() -> None:
    assert TOOL_DEFINITIONS[1] == {
        "type": "function",
        "function": {
            "name": "get_title",
            "description": "Details of one movie or TV-show season: release date, phase, director, "
            "box office, continuity, overview and post-credit scenes.",
            "parameters": {
                "type": "object",
                "properties": {"title": {"type": "string", "description": 'A title ref from search, '
                    'such as "title:movie:1", or the exact title.'}},
                "required": ["title"],
            },
        },
    }

def test_definitions_have_six_tools_and_describe_every_parameter() -> None: ...
    # names in table order; no "title" key anywhere; every property has a description

def test_search_returns_refs_labels_and_played_by(toolbox) -> None: ...
def test_get_title_returns_details_scenes_and_its_source(toolbox) -> None:
    result = toolbox.run("get_title", {"title": "title:movie:1"})
    data = json.loads(result.content)
    assert data["post_credit_scenes"][0]["teases"]["ref"] == "title:movie:2"
    assert "last_aired_date" not in data            # None fields are dropped
    assert result.sources == (Source("title:movie:1", "Copper Falcon (2008 movie, MCU)"),)

def test_get_cast_accepts_exact_name(toolbox) -> None:   # Review Focus 1
    data = json.loads(toolbox.run("get_cast", {"title": "Copper Falcon Returns"}).content)
    assert data["cast"][0] == {"ref": "character:1", "name": "Mira Vale", "alias": "Copper Falcon",
                               "role": "main", "played_by": ["Rowan Pike", "Ellis Thorne"], "recast": True}

def test_ambiguous_name_is_an_error_result_with_candidates(toolbox) -> None: ...   # "Quiet Town"
def test_get_appearances_for_character_and_actor_with_recast_note(toolbox) -> None: ...
def test_get_watch_order_story_with_not_placed_and_unknown_continuity_error(toolbox) -> None: ...

def test_search_plots_returns_passages_and_wiki_sources(toolbox) -> None:
    result = toolbox.run("search_plots", {"question": "How does Mira escape?"})
    assert json.loads(result.content)["passages"][0]["ref"] == "wiki:2"
    assert Source("wiki:2", "Wikipedia: Copper Falcon (2008 film) — Plot",
                  "https://wikipedia.test/wiki/Copper_Falcon_(2008_film)") in result.sources

def test_search_plots_names_titles_without_plot_text(toolbox) -> None: ...   # titles=["title:movie:2"]
def test_search_plots_when_nothing_is_embedded_says_run_make_embed(session_factory) -> None: ...

def test_unknown_tool_is_an_error_result(toolbox) -> None:   # Review Focus 2
    result = toolbox.run("get_titel", {})
    assert not result.ok and "Unknown tool 'get_titel'" in json.loads(result.content)["error"]

def test_missing_argument_is_an_error_result(toolbox) -> None:   # Review Focus 2
    result = toolbox.run("get_title", {})
    assert not result.ok and "Invalid arguments for get_title: title:" in result.content

def test_null_and_empty_optional_arguments_use_defaults(toolbox) -> None:   # Review Focus 2
    assert toolbox.run("search", {"query": "Night Market", "kind": None}).ok
    assert json.loads(toolbox.run("get_watch_order", {"after": "", "order": "story"}).content)["continuity"] == "MCU"

def test_single_string_is_accepted_for_a_list(toolbox) -> None:   # Review Focus 2
    assert toolbox.run("search_plots", {"question": "Who?", "titles": "title:show:1"}).ok

def test_embedder_failure_is_an_error_result(session_factory) -> None: ...   # FakeEmbedder(fail=True)
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_tools.py -v`.
  - **Expected:** FAIL (module not found).

- [ ] **Step 3: Implement** `agent/events.py` (`Source` only) and `agent/tools.py`.
  - **One private method per tool,** for example `_get_title(self, args: TitleArgs) -> ToolResult`.
  - **A dict maps each tool name** to its argument model and method.
  - **Comments:**
    - Why results are compact: an 8B model's context.
    - Why every item carries a ref.

- [ ] **Step 4: Run them.** Same command.
  - **Expected:** all PASS.

---

### Task 7: The chat model: protocol, Ollama adapter and fake

**Files:**
- Create: `backend/src/mcu_guide/agent/model.py`, `backend/tests/fakes/chat_model.py`, `backend/tests/test_chat_model.py`

**Interfaces:**
- Produces in `agent.model`:
  - **Messages:**
    - `@dataclass(frozen=True) class ToolCall: name: str; arguments: dict[str, Any]`
    - `@dataclass(frozen=True) class ChatMessage`:
      - `role: Literal["system", "user", "assistant", "tool"]`
      - `content: str`
      - `tool_calls: tuple[ToolCall, ...] = ()`
      - `tool_name: str | None = None`
  - **Streaming:** `@dataclass(frozen=True) class ModelChunk`:
    - `text: str = ""`
    - `tool_calls: tuple[ToolCall, ...] = ()`
    - `prompt_tokens: int | None = None`, `output_tokens: int | None = None`: set on the last chunk.
  - **Errors:** `class ChatModelError(Exception)`. The message says what to do.
  - **The protocol:** `class ChatModel(Protocol)`:
    - a property `name -> str`
    - `stream_chat(self, messages: Sequence[ChatMessage], tools: Sequence[Mapping[str, Any]]) -> Iterator[ModelChunk]`
    - `close(self) -> None`
  - `to_ollama_message(message: ChatMessage) -> dict[str, Any]`:
    - **Always:** `role` and `content`.
    - **With tool calls:** `"tool_calls": [{"function": {"name", "arguments"}}]`.
    - **A tool result:** `"tool_name"`.
  - `class OllamaChatModel`, constructed with `__init__(self, client: ollama.Client, model: str, num_ctx: int, think: bool)`:
    - **The request:** `stream_chat` calls `client.chat(model=..., messages=[to_ollama_message(m) ...], tools=list(tools), stream=True, think=think, options={"num_ctx": num_ctx})`.
    - **The chunks:** it yields one `ModelChunk` per part, with the counts from the part that has `done`.
    - **Ollama not reachable** (`httpx.ConnectError`, `ConnectionError`): `ChatModelError(f"Ollama is not reachable at {host}. Start it with `brew services start ollama`")`.
    - **`ResponseError` with status 404:** `ChatModelError(f"Ollama says: {error}. Download the model with `ollama pull {model}`")`.
    - **Other `ResponseError`, and `httpx.TransportError`:** `ChatModelError` with the status and text.
    - **`close()`:** closes the client.
- Produces (test support, `tests/fakes/chat_model.py`):
  - `@dataclass(frozen=True) class FakeReply: text: str = ""; tool_calls: tuple[ToolCall, ...] = ()`
  - `@dataclass(frozen=True) class FakeCall: messages: list[ChatMessage]; tool_names: list[str]`
  - `@dataclass class FakeChatModel`:
    - **Fields:** `replies: list[FakeReply]`, `name: str = "fake-chat"`, `fail: ChatModelError | None = None`, `calls: list[FakeCall]`.
    - **`stream_chat`:**
      - It records the call.
      - It raises `fail` if set.
      - Otherwise it pops the next reply and yields its text in two chunks (split at the middle space), then one chunk with the tool calls and `prompt_tokens=100 * len(calls)`.
      - Running out of replies is an `AssertionError` that names the call number.
  - `call_tool(name: str, **arguments: Any) -> FakeReply`, a helper for one tool call.

- [ ] **Step 1: Write the failing tests** in `tests/test_chat_model.py`, against `ollama.Client(host="http://ollama.test", transport=httpx.MockTransport(handler))`. The handler returns NDJSON lines (`application/x-ndjson`):

```python
def test_stream_chat_sends_model_messages_tools_think_and_num_ctx() -> None:
    # history with an assistant tool call and a tool result
    assert body["model"] == "qwen3:8b" and body["stream"] is True and body["think"] is False
    assert body["options"] == {"num_ctx": 12288}
    assert body["messages"][2] == {"role": "assistant", "content": "",
        "tool_calls": [{"function": {"name": "get_title", "arguments": {"title": "Copper Falcon"}}}]}
    assert body["messages"][3] == {"role": "tool", "content": '{"ref":"title:movie:1"}', "tool_name": "get_title"}
    assert body["tools"] == TOOL_DEFINITIONS

def test_stream_chat_yields_text_tool_calls_and_token_counts() -> None:
    chunks = list(model.stream_chat(...))
    assert "".join(c.text for c in chunks) == "Copper Falcon"
    assert [c.tool_calls for c in chunks if c.tool_calls] == [(ToolCall("search", {"query": "x"}),)]
    assert (chunks[-1].prompt_tokens, chunks[-1].output_tokens) == (812, 40)

def test_unreachable_ollama_says_how_to_start_it() -> None:   # Review Focus 5
    # the handler raises httpx.ConnectError
    with pytest.raises(ChatModelError, match="brew services start ollama"):
        list(model.stream_chat([ChatMessage("user", "Hi")], []))

def test_missing_model_says_how_to_pull_it() -> None:   # Review Focus 5
    # 404 {"error": "model 'qwen3:8b' not found"} -> ChatModelError matching "ollama pull qwen3:8b"

def test_error_line_in_the_stream_becomes_chat_model_error() -> None: ...
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_chat_model.py -v`.
  - **Expected:** FAIL (module not found).

- [ ] **Step 3: Implement** `agent/model.py` and the fake.
  - **Comment on the connection error:** say why both `httpx.ConnectError` and `ConnectionError` are caught. The library only converts the error on its non-streaming path.

- [ ] **Step 4: Run them.** Same command.
  - **Expected:** all PASS.

---

### Task 8: The system prompt and the loop

**Files:**
- Create: `backend/src/mcu_guide/agent/prompt.py`, `backend/src/mcu_guide/agent/loop.py`, `backend/tests/test_loop.py`
- Modify: `backend/src/mcu_guide/agent/events.py` (the events)

**Interfaces:**
- Consumes: `ChatModel`, `ChatMessage`, `ToolCall`, `ModelChunk` (Task 7); `ToolResult`, `Source`, `Toolbox` (Task 6).
- Produces in `agent.events`:
  - `@dataclass(frozen=True) class ToolStep`:
    - `round: int`: from 1.
    - `tool: str`, `arguments: dict[str, Any]`
    - `summary: str`, `ok: bool`
    - `duration_ms: int`
  - `@dataclass(frozen=True) class AnswerDelta: text: str`
  - `@dataclass(frozen=True) class TurnDone`:
    - `answer: str`
    - `sources: tuple[Source, ...]`
    - `incomplete: bool`
    - `tool_rounds: int`, `tool_calls: int`
    - `prompt_tokens: int | None`: from the last model call.
    - `duration_s: float`
  - `AgentEvent = ToolStep | AnswerDelta | TurnDone`
  - `event_payload(event: AgentEvent) -> dict[str, Any]`: `{"type": "step" | "answer_delta" | "done", **dataclasses.asdict(event)}`. This is what stage 6 sends as each server-sent event's data.
- Produces in `agent.prompt`:
  - `system_prompt(today: date) -> str`: the text below, with the date as `YYYY-MM-DD`.
- Produces in `agent.loop`:
  - **Constants:**
    - `MAX_TOOL_ROUNDS = 6`
    - `MAX_HISTORY_TURNS = 6`
    - `LIMIT_INSTRUCTION = "You have used all your tool calls for this question. Answer now with the facts you already have."`
    - `INCOMPLETE_NOTE = "(This answer may be incomplete: I stopped after 6 rounds of tool calls.)"`
    - `EMPTY_ANSWER = "I couldn't put an answer together. Please try asking another way."`
  - **`class ToolRunner(Protocol)`:**
    - a property `definitions -> Sequence[Mapping[str, Any]]`
    - `run(self, name: str, arguments: Mapping[str, Any]) -> ToolResult`
    - `Toolbox` fits it.
  - `trim_history(history: Sequence[ChatMessage], max_turns: int = MAX_HISTORY_TURNS) -> list[ChatMessage]`:
    - **Keeps:** only `user` and `assistant` messages without tool calls.
    - **Trims:** to the messages from the `max_turns`-th last user message onwards.
  - `run_turn(model: ChatModel, tools: ToolRunner, history: Sequence[ChatMessage], question: str, today: date) -> Iterator[AgentEvent]`

**The system prompt (exact copy):**

```
You are MCU Guide. You answer questions about Marvel movies and TV shows.
You only know what your tools return. They read the MCU Guide's own database (records from MCUAPI) and plot text from English Wikipedia.

Rules:
1. Look facts up with the tools before you answer, even when you think you know the answer.
2. Use only facts from tool results. If the tools don't find something, say that the MCU Guide's data doesn't have it. Never fill gaps from memory.
3. Tool results give each item a ref, such as "title:movie:1". Pass refs to the other tools.
4. The same name can exist in several continuities, for example Wolverine in the MCU and in the X-Men Universe. Say which continuity each fact comes from. When the question doesn't say, prefer the MCU.
5. When a character has "recast": true, name every actor in "played_by" and say that the data doesn't tell which actor played the role in which title. Don't guess.
6. For questions about what happens in a story, use search_plots.
7. Answer in a few sentences or a short list. Don't mention refs or tool names in the answer.

Today's date is {today}.
```

**What `run_turn` does:**
1. **Builds the messages:** `[system(system_prompt(today)), *trim_history(history), user(question)]`.
2. **Each round,** calls `model.stream_chat(messages, tools.definitions)` and goes through its chunks:
   - **Text:** each non-empty piece is yielded as an `AnswerDelta`. If earlier rounds already produced text, the first piece of a new round is preceded by `AnswerDelta("\n\n")`.
   - **Tool calls** are collected, and the last non-`None` `prompt_tokens` is kept.
3. **If the reply has tool calls** (and tools were offered):
   - **Model-facing message:** append `ChatMessage("assistant", "", tool_calls=...)`. The text is left out; see Decisions.
   - **Run each call in order:**
     - append `ChatMessage("tool", result.content, tool_name=call.name)`;
     - yield `ToolStep`;
     - collect `result.sources`, without duplicates by `ref`, in first-seen order.
   - **Count the round.** At `MAX_TOOL_ROUNDS`, the next call gets `tools=[]` and a user message `LIMIT_INSTRUCTION`. Tool calls in a reply when no tools were offered are ignored.
4. **Otherwise the reply is the answer:**
   - **Empty:** if all text so far is blank, yield `AnswerDelta(EMPTY_ANSWER)`.
   - **Cap reached:** yield `AnswerDelta("\n\n" + INCOMPLETE_NOTE)`.
   - **Finish:** yield `TurnDone`, whose `answer` is all `AnswerDelta` text joined, and stop.
5. **`ChatModelError` propagates.** The caller decides what to show.

- [ ] **Step 1: Write the failing tests** in `tests/test_loop.py`.
  - **Tools:** most tests use a small `ScriptedTools` fake in the test file. It has the real `TOOL_DEFINITIONS`, returns a fixed `ToolResult` per tool name, and records the calls.
  - **The end-to-end test** uses the real `Toolbox` over the seeded catalog.
  - **The date:** `TODAY = date(2026, 12, 2)`.

```python
def test_answer_without_tools_streams_text_and_finishes() -> None:
    events = list(run_turn(FakeChatModel([FakeReply("Hello there, fan.")]), tools, [], "Hi", TODAY))
    assert "".join(e.text for e in events if isinstance(e, AnswerDelta)) == "Hello there, fan."
    assert events[-1] == TurnDone("Hello there, fan.", (), False, 0, 0, 100, ANY)

def test_tool_call_runs_and_its_result_goes_back_to_the_model() -> None:
    model = FakeChatModel([call_tool("get_title", title="title:movie:1"), FakeReply("It came out in 2008.")])
    events = list(run_turn(model, tools, [], "When did Copper Falcon come out?", TODAY))
    step = events[0]
    assert (step.round, step.tool, step.arguments, step.ok) == (1, "get_title", {"title": "title:movie:1"}, True)
    second = model.calls[1].messages
    assert second[-2] == ChatMessage("assistant", "", (ToolCall("get_title", {"title": "title:movie:1"}),))
    assert second[-1].role == "tool" and second[-1].tool_name == "get_title"
    assert events[-1].sources == (TITLE_SOURCE,)

def test_several_calls_in_one_round_run_in_order_and_sources_are_deduplicated() -> None: ...

def test_tool_error_goes_back_to_the_model_and_the_turn_continues() -> None:   # Review Focus 2
    # the model calls "get_titel", then answers -> ToolStep.ok is False; the tool message holds {"error": ...}

def test_round_cap_forces_an_answer_and_marks_it_incomplete() -> None:   # Review Focus 3
    model = FakeChatModel([call_tool("search", query="x")] * 6 + [FakeReply("Partial answer.")])
    done = list(run_turn(model, tools, [], "Q", TODAY))[-1]
    assert done.incomplete and done.tool_rounds == 6 and done.answer.endswith(INCOMPLETE_NOTE)
    assert model.calls[6].tool_names == [] and model.calls[6].messages[-1] == ChatMessage("user", LIMIT_INSTRUCTION)

def test_empty_answer_gets_fallback_text() -> None:   # Review Focus 4
    assert list(run_turn(FakeChatModel([FakeReply("")]), tools, [], "Q", TODAY))[-1].answer == EMPTY_ANSWER

def test_text_before_a_tool_call_is_shown_but_not_sent_back() -> None:
    # replies: FakeReply("Let me check.", (ToolCall(...),)), FakeReply("Done.")
    # answer == "Let me check.\n\nDone."; calls[1] assistant message content == ""

def test_history_is_trimmed_and_old_tool_messages_are_dropped() -> None:
    # 8 turns of user/assistant plus a stray tool message -> first call's messages:
    # system, then the last 6 user/assistant pairs, then the new question (14 messages)

def test_system_prompt_states_the_rules_and_todays_date() -> None:
    prompt = model.calls[0].messages[0]
    assert prompt.role == "system" and "Today's date is 2026-12-02." in prompt.content
    assert "prefer the MCU" in prompt.content

def test_model_error_propagates() -> None: ...   # FakeChatModel(fail=ChatModelError("down"))

def test_events_serialize_to_json() -> None:
    for event in [step, AnswerDelta("x"), done]:
        json.dumps(event_payload(event))
    assert event_payload(AnswerDelta("x")) == {"type": "answer_delta", "text": "x"}

def test_turn_end_to_end_with_real_tools(session_factory) -> None:
    # seeded catalog; the model calls search("Copper Falcon Returns"), then get_cast("title:movie:2"),
    # then answers -> two ok ToolSteps; the get_cast result sent back contains "Rowan Pike";
    # sources == (Source("title:movie:2", "Copper Falcon Returns (2010 movie, MCU)"),)
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_loop.py -v`.
  - **Expected:** FAIL.

- [ ] **Step 3: Implement** the events, `prompt.py` and `loop.py`.
  - **`run_turn`:** keep it one readable function, with a small helper for one model round.
  - **Docstring:** explains the "a generator yields events" idea with a Swift comparison (an `AsyncSequence` the caller iterates with `for await`).

- [ ] **Step 4: Run them.** Same command.
  - **Expected:** all PASS.

---

### Task 9: Terminal chat, CLI, Makefile and README; first real chat

**Files:**
- Create: `backend/src/mcu_guide/agent/terminal.py`, `backend/tests/test_terminal.py`
- Modify: `backend/src/mcu_guide/cli.py`, `backend/tests/test_cli.py`, `Makefile`, `README.md`

**Interfaces:**
- Consumes: `run_turn`, the events, `ChatMessage`, `ChatModelError` (Tasks 7 and 8); `Toolbox` (Task 6); `build_embedder` and `schema_is_current` (`cli.py`).
- Produces in `agent.terminal`:
  - `TurnRunner = Callable[[Sequence[ChatMessage], str], Iterator[AgentEvent]]`
  - `run_chat(run: TurnRunner, model_name: str, read_line: Callable[[str], str] = input, out: TextIO = sys.stdout) -> None`:
    - **Greeting:** `MCU Guide chat ({model_name}). Ask about Marvel movies and shows. /new starts over, /quit or Ctrl-D leaves.`
    - **Prompt:** `you> `. Empty lines are skipped.
    - **`/new`:** clears the history and prints `Started a new chat.`
    - **`/quit` and `EOFError`:** leave. A `KeyboardInterrupt` at the prompt leaves too.
    - **A step:** `  · <tool> <arguments as compact JSON> → <summary>`, with `✗` instead of `·` when `ok` is false.
    - **Answer text:** printed as it arrives, after `guide> `, flushing `out` after each piece.
    - **On `TurnDone`:**
      - **Sources:** `  Sources:` and one `   - <label> [<ref>]` line per source. Then `   Wikipedia text is CC BY-SA.` when any source is a `wiki:` ref.
      - **Stats:** `  (<n> tool rounds, <s>s, prompt <tokens> tokens)`, or `(no tools used, …)` when there were no tool calls.
      - **History:** the question and answer are appended.
    - **`ChatModelError` during a turn:** prints `Chat model error: <message>` on a new line. The history is unchanged, and the chat continues.
    - **`KeyboardInterrupt` during a turn:** prints `(stopped)`, keeps the history unchanged, and continues.
- Produces in `cli.py`:
  - **The `chat` sub-command** runs `chat_command(settings)`:
    - It checks the schema.
    - It builds the embedder and the chat model once.
    - Each turn runs in its own read session: `with session_factory() as session: yield from run_turn(model, Toolbox(session, embedder), history, question, date.today())`.
    - It calls `run_chat`, closes everything, and returns 0.
  - **Test seam:** `build_chat_model(settings: Settings) -> ChatModel` builds an `OllamaChatModel` with `ollama.Client(host=settings.ollama_base_url, timeout=300.0)`. The long timeout covers loading the model into memory on the first question.
  - **Makefile:** `chat` runs `cd backend && uv run mcu-guide chat`.

- [ ] **Step 1: Write the failing tests.** `tests/test_terminal.py` uses a scripted `read_line` (raising `EOFError` at the end), `io.StringIO`, and a `TurnRunner` built from scripted events:

```python
def test_chat_shows_steps_streams_answer_and_lists_sources() -> None:
    output = chat_with(["When did Copper Falcon come out?"], events=[STEP, AnswerDelta("In "), AnswerDelta("2008."), DONE])
    assert '  · get_title {"title":"title:movie:1"} → Copper Falcon (2008 movie, MCU)' in output
    assert "guide> In 2008." in output
    assert "   - Copper Falcon (2008 movie, MCU) [title:movie:1]" in output

def test_wikipedia_sources_get_the_licence_line() -> None: ...
def test_history_grows_by_question_and_answer_and_new_clears_it() -> None: ...
def test_quit_and_end_of_input_leave() -> None: ...

def test_model_error_keeps_chat_open_and_history_clean() -> None:   # Review Focus 5
    # first turn raises ChatModelError("Ollama is not reachable ... brew services start ollama"),
    # second turn succeeds -> output has "Chat model error: Ollama is not reachable";
    # the second turn received an empty history

def test_ctrl_c_during_an_answer_stops_only_that_turn() -> None: ...
```

`tests/test_cli.py` (added):

```python
def test_cli_chat_answers_with_tools_against_the_test_database(monkeypatch, capsys, session_factory) -> None:
    # seed_catalog; DATABASE_URL -> test database; build_embedder -> FakeEmbedder(dimensions=3);
    # build_chat_model -> FakeChatModel([call_tool("get_title", title="Copper Falcon Returns"), FakeReply("In 2010.")]);
    # builtins.input -> one question, then EOFError
    assert main(["chat"]) == 0
    out = capsys.readouterr().out
    assert "· get_title" in out and "[title:movie:2]" in out
```

- [ ] **Step 2: Run them.** Run `uv run pytest tests/test_terminal.py tests/test_cli.py -v`.
  - **Expected:** FAIL.

- [ ] **Step 3: Implement** `agent/terminal.py`, the `chat` sub-command and the Makefile target.

- [ ] **Step 4: Run the whole suite and the checks.** Run `make check && make test`.
  - **Expected:** everything passes.

- [ ] **Step 5: Update the README.**
  - **A "Chat in the terminal" section:** `ollama pull qwen3:8b`, then `make chat`.
  - **What a step line and the sources mean.**
  - **The commands:** `/new` and `/quit`.
  - **The settings:** `CHAT_MODEL`, `CHAT_NUM_CTX` and `CHAT_THINK`.
  - **The model works offline:** nothing leaves the Mac during a chat.

- [ ] **Step 6: Pull the chat model** (only after the owner approves the tag).
  - **Pull:** run `ollama pull qwen3:8b` (5.2 GB), then add `CHAT_MODEL=qwen3:8b` to this worktree's `.env`.
  - **Check:** `ollama show qwen3:8b` lists `tools` among the capabilities.

- [ ] **Step 7: First real chat** against `mcu_guide_stage3`. Ask at least these, one per line, in `make chat`:
  1. "Who played the Hulk?" (a recast: both actors, no guessing)
  2. "In what order should I watch the Iron Man movies by story?"
  3. "What happens at the end of Avengers: Endgame?" (search_plots)
  4. "Which continuity is the Wolverine in Logan from?" (several continuities)
  5. "Who directed Avengers: Secret Wars?" (an upcoming title with little data)
  - **During the chat,** run `ollama ps` in another terminal and note the model's memory size and the GPU share.
  - **Record:** for each question, the steps, the sources, the time and the prompt tokens. Also record anything the agent got wrong. These are inputs for stage 4's eval, not things to fix now, unless one shows a bug in the code.
  - **Check `prompt_tokens`:** compare the first and second question of one chat. Check whether Ollama's `prompt_eval_count` counts the whole prompt or only the part not already cached. Write down which, and say it in the reading guide.

- [ ] **Step 8: Write "Execution notes"** at the end of this plan: where the code differs from the plan, and why, as plan 2 did.

---

## Milestone checkpoint (end of plan 3)

- [ ] `make check && make test` pass. A real chat has answered the five questions above.
- [ ] **One fresh whole-branch review** (Opus) before the hand-over. Fix the Important findings with a test that fails first.
- [ ] **Stop and hand over to the owner** with a short reading guide:
  1. `agent/loop.py` (the loop: rounds, the cap, what is sent back to the model) and `agent/events.py` (what stage 6 will stream)
  2. `agent/prompt.py` (the behaviour rules)
  3. `agent/tools.py` (the six definitions, compact results, refs, sources, error results)
  4. `services/lookup.py` (trigram search and "a ref or an exact name")
  5. `services/titles.py`, `services/appearances.py`, `services/plots.py` (the queries the REST endpoints will reuse)
  6. `agent/model.py` (the Ollama adapter and its error messages) and `agent/terminal.py`

  Also include:
  - **How to run the chat.**
  - **The real-chat results.**
  - **The rulings above,** with what each costs if it's wrong.
  - **The deferred minor items,** for example:
    - noticing a repeated identical tool call;
    - a cap on calls per round;
    - checking at startup that the chat model is pulled;
    - inline citation markers.
- [ ] **No commit or PR** until the owner asks. A PR targets `main`.
- [ ] **Next:** Plan 4 (eval: question set and scoring script) is written after this milestone is reviewed.

## Execution notes (2026-12-02)

Where the built code differs from the plan above, and why. Each point has a test.

- **Test setup:** the seeded invented catalog is one shared fixture, `catalog_session` in `conftest.py`, used by the service, tool and loop tests. The plan had one fixture per test file.
- **What ollama 0.6.3 actually sends** (found by recording the HTTP body):
  - **Empty content:** it drops empty values from messages, so the tool-call turn goes out without `content`. Ollama reads a missing content as `""`, so qwen3's template still sees the tool calls. `test_chat_model` pins the real body, and a separate test pins `to_ollama_message` keeping `"content": ""`.
  - **Defaults:** it removes `"default"` from tool schemas before sending. `tool_definition` now leaves out `"default"` as well as pydantic's `"title"` labels, so `TOOL_DEFINITIONS` is exactly what the model gets. A parameter named `title` stays. Defaults still apply in the argument models when the model leaves an argument out.
- **"Not reachable" message:** the host comes from the failed request's URL (`httpx.ConnectError.request`), not from a private attribute of `ollama.Client`. The constructor is as planned.
- **Gaps the plan left open, filled:**
  - **`more_titles`:** a character's titles cut by `TITLES_PER_CHARACTER_LIMIT` are counted here. It is named apart from `get_cast`'s `more`, so the model can't read it as "more characters".
  - **Actor summary:** `get_appearances` for an actor is summarized as "Ellis Thorne (actor): 1 character, 3 titles". The count is of distinct titles.
  - **Empty watch-order window:** for example after the last title. It keeps `total`, drops `from`/`to`, and the summary says "no titles in that part of the list (N in all)".
  - **`not_placed` has no cap.** The real MCU data has 2 unplaced titles.
- **The terminal chat:**
  - **`TurnRunner` returns a generator,** so a turn stopped with Ctrl-C is closed at once, together with its database session.
  - **Defaults resolved late:** `run_chat`'s `read_line` and `out` default to `None`, and resolve to `input` and `sys.stdout` when the chat starts. A default written in the signature is fixed at import, so pytest's output capture and a patched `input` would never reach it.
  - **Text before a tool step:** when a tool step arrives after some answer text, the answer line ends, and the next text starts a fresh `guide> ` line.
- **Python 3.14 syntax:** `ruff format` writes `except EOFError, KeyboardInterrupt:` without parentheses (PEP 758). A comment there says so.
- **`search` now carries `recast: true`** on characters played by several actors, like `get_cast` does. The first real chat answered "Who played the Hulk?" from `search` alone. Prompt rule 5 keys on that flag, so without it the rule could never fire.

### First real chat (qwen3:8b on `mcu_guide_stage3`)

- **Model:** `ollama show` lists `tools` among qwen3:8b's capabilities. Loaded, it needs 6.0 GB, 100% on the GPU, with a 12,288-token context (from `ollama ps`).
- **`prompt_tokens` is the whole prompt.** The same prompt sent twice gave 982 both times, not a small "uncached" count, and two extra short messages gave 998. The system prompt and the six tool definitions alone are about 980 tokens.
- **Each question in a fresh chat** (`/new` between them):

| Question | Steps | Sources | Time, prompt | What was wrong |
|---|---|---|---|---|
| Who played the Hulk? | search | none (search has no sources) | 5.5 s, 1,206 | Both actors named, but no "the data doesn't say who played it where"; invented which films each was in |
| Iron Man movies by story | get_watch_order (MCU, story) | MCU titles in story order | 16.6 s, 2,029 | Listed the first 18 titles of the whole MCU instead of picking the Iron Man films |
| End of Avengers: Endgame | search_plots with a guessed ref `title:movie:11` | Wikipedia: Avengers: Age of Ultron — Plot | 20.8 s, 2,065 | Guessed a ref without searching, so it described Age of Ultron |
| Wolverine in Logan | search | none | 3.3 s, 1,171 | Right (X-Men Universe), from the search labels |
| Who directed Secret Wars? | search, get_title | Avengers: Secret Wars (2027 movie, MCU) | 5.1 s, 1,301 | Right (Joe and Anthony Russo) |

- **The same five questions in one conversation:** questions 3–5 used **no tools** and were answered from memory. Question 5 got a different invented director in each of three runs ("Jonathan Fried", "Jon Favreau"). A scratch experiment ran the five questions in one conversation, one run per history strategy:
  - **Each other strategy, still 3 of 3 later questions without tools:**
    - the trimmed history (the plan's design);
    - a "look this up" reminder on each question;
    - earlier tool calls kept with short placeholder results;
    - earlier tool calls kept with their full results;
    - thinking mode on, which was also 5–15× slower.
  - **Only one strategy helped:** the earlier questions and answers as a text digest inside the system prompt, with the conversation reduced to the new question. Questions 4 and 5 then used tools; question 3 still didn't.
  - **Not fixed here:** one sample per strategy at temperature 0.6 is not a measurement. This is the first thing stage 4's eval should measure, and the digest is the strategy to compare first. The terminal marks such answers with "no tools used", and the README says to use `/new`.

### Final review (Opus, fresh context)

No Critical findings; two Important ones, both fixed with a test that failed first. The suite has 295 tests passing.

1. **Season names in the tools' own label form didn't resolve.** On the real data, "Loki season 2" got "Nothing matches", and an ambiguous exact name listed only 5 candidates, so seasons 6–7 of Agents of S.H.I.E.L.D. were never offered. The fixes:
   - `resolve_title` now accepts "<name> season N" and a whole copied label such as "Copper Falcon (1998 movie, Old Falcon Trilogy)".
   - An ambiguous exact name lists every match.
   - Title search also scores a season by its "<name> season N" form.
2. **Answers built from `search` alone showed no sources** (spec §10, Decided). `search` now names its best match as a source, or several when they tie exactly: "Hulk" lists Bruce Banner, not She-Hulk; "Wolverine" lists both Logan Howletts. `NameMatch` gained `similarity` for this, which replaced the private `_Scored`.

The nine Minor findings are deferred and listed in the hand-over. The reviewer agreed with leaving the multi-turn finding to stage 4, on two conditions:
- plan 4 adds multi-turn eval cases;
- a history strategy is chosen before stage 6, whose browser chat is multi-turn.
