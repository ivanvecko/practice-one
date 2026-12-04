# MCU Guide — Plan 5: Improvement rounds (measured with the eval)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Improve the agent in rounds, one change per round, each measured with the full stage 4 eval, until it counts as "done" (spec §11) or the rounds below run out. Every round is recorded in `backend/evals/LOG.md`.

**Architecture:**
- **A round is one change plus one full eval** (`make eval ARGS="--repeat 5"`, seeds 1–5, 135 runs). The change is kept only if the eval shows it helps; otherwise its code is reverted and the round is still logged with its numbers.
- **Order:** first the fixes that don't depend on the model (conversation history, guessed refs, watch-order paging, retrieval), then the model comparison, then the prompt, written for the model that won.
- **Code changes inside a round are test-first,** with tests that never need Ollama, as in stages 3–4. The eval, its questions and its scorer don't change.

**Tech Stack:** Python 3.14 (uv), SQLAlchemy 2.1 with pgvector, the stage 3 agent (`run_turn`, `Toolbox`, `OllamaChatModel`) and the stage 4 eval (`mcu-guide eval`), Ollama 0.40.19 with `qwen3:8b` and `nomic-embed-text:v1.5`, plus up to two more chat models (see "Chat models to compare").

**Spec:** `docs/superpowers/specs/2026-12-01-mcu-guide-design.md`. This plan covers design stage 5 (§14): the improvement rounds and "agent done" in §11, within §2's anti-goals and §10's agent design. Plans 1–4 built stages 1–4; this plan starts from `main` at `1e8c7b7` (all four merged).

## Global Constraints

- **The owner doesn't write code; they learn by reviewing it.** Explicit, readable code, type hints everywhere (`make check`: ruff, strict mypy), short comments for a non-obvious "why", with a Swift comparison where it helps.
- **No commits, pushes or PRs** unless the owner asks. This overrides "commit after each task" in the skills. Work stays in the worktree branch `claude/stage-5-improve-9541f7`. A PR, when asked for, targets `main`.
- **One change per round,** then a full eval with `--repeat 5` (seeds 1–5). Compare rounds by pass rates over all 5 seeds, never by single runs. Evals run in the background, one at a time (16 GB Mac).
- **Don't tune the eval to the agent.** `backend/evals/questions.yaml`, the facts and the scorer stay as merged at `1e8c7b7`. A change needs the owner's OK first, and then the saved baseline is graded again with the new scorer.
- **Held-out questions:** the five `origin: owner` questions. No prompt or tool change is shaped around them. Their pass rate is reported apart in every round, as the honest check.
- **Anti-goals (§2):** no answers, title lists or facts in the system prompt; the agent must say when it didn't find something.
- **Six tools (§10, the owner's decision).** Changing how a tool works counts as a round. A 7th tool needs the owner's OK first.
- **Chat models:** no `ollama pull` before the owner's OK. The default `CHAT_MODEL` changes only if a round shows the new model is better.
- **Databases:** `mcu_guide_stage5` (a copy of `mcu_guide_stage4`, the baseline's database, so passage ids match the saved baseline) and `mcu_guide_stage5_test`, set in the git-ignored `.env`. Never write to `mcu_guide`, `mcu_guide_stage4` or `mcu_guide_stage4_test`. Re-chunking, if a round needs it, happens only in `mcu_guide_stage5`, and `LOG.md` says which rounds ran on which chunking.
- **`LOG.md` holds scores and notes only:** never Wikipedia text or quoted answers. Full results stay in the git-ignored `backend/evals/results/`.
- **No Ollama and no network in tests.** Tests use `FakeChatModel`, `FakeEmbedder` and the invented catalog.
- **Eval settings in every round,** unless the round is about them: `CHAT_NUM_CTX=12288`, `CHAT_THINK=false`, the model's own default temperature, and today = 2026-12-02 (from `questions.yaml`).
- **Docker Desktop must not be used.** Never put the owner's name or email in requests to outside services; the public repo URL in the local `HTTP_USER_AGENT` is the one approved exception.

## Review Focus

1. **A follow-up that only makes sense with the earlier turns** ("Which other movies is she in?") after the history moves into the system prompt.
   - **Expected:** the earlier questions and answers are in the system prompt, in order, and the message list holds only the system prompt and the new question.
   - **Test:** `test_earlier_turns_go_into_the_system_prompt` (Task 2).
2. **A ref the model did see, copied with brackets, quotes or spaces** (`"[title:movie:1]"`).
   - **Expected:** the call runs; it is not refused as an unseen ref.
   - **Test:** `test_a_seen_ref_is_accepted_with_brackets_or_quotes` (Task 3).
3. **A ref that reached the model only inside an error,** such as the candidate list of an ambiguous name.
   - **Expected:** it counts as seen, so the model can pick a candidate in the next round.
   - **Test:** `test_refs_in_an_error_result_count_as_seen` (Task 3).
4. **Paging through a story-order window.**
   - **Expected:** the paging hint repeats the continuity and `"story"`, so following it doesn't fall back to the default release order.
   - **Test:** `test_get_watch_order_says_how_to_see_earlier_titles` (Task 4).
5. **A plot search limited to TV seasons that share one article.**
   - **Expected:** no error, at most two passages from that article, and each passage lists every season's ref.
   - **Test:** `test_titles_that_share_an_article_get_at_most_two_passages` (Task 5).

## Decisions

The plan's rulings, where the spec or the brief left the call to the builder. Each says what it costs if it's wrong.

- **Round order: model-independent fixes first, then models, then the prompt.**
  - **Why:** the history, the guessed refs and the watch-order windows trap any model, so the model comparison is fairer on an agent without those traps. A prompt is tuned to one model's habits, so it comes after the choice.
  - **Cost:** if a fix helps qwen3:8b but not the winning model, the model round shows it (it re-measures everything), but there is no round left to undo it. The reading guide would say so.
- **Round 0 re-runs the unchanged agent** to measure the noise between two identical evals. The noise margin **N** is the larger of 4 points and the difference in overall pass between round 0 and the baseline. Cost: 17 minutes.
- **Keep rule.** Each round names its target metric and threshold in advance, set above the noise. A change is kept when:
  - the target reaches the round's threshold;
  - overall pass falls by no more than N;
  - the owner questions' pass falls by no more than 2 of 25 runs;
  - runs with the names flag rise by no more than 5.

  A borderline result is dropped: the simpler agent wins. Each round is compared with the **current best** (the last kept round), not with the baseline.
- **Dropping a round:** its code goes back to the snapshot taken before the round. Its patch is kept in the ledger folder, and `LOG.md` records its numbers like any other round.
- **History as a digest in the system prompt (round 1)** rather than re-sending past tool calls.
  - **Why:** the eval's fixed histories hold only questions and answers, so re-sent tool traces couldn't be measured without changing the eval. The stage 3 notes found the digest the one strategy that helped.
  - **Not an anti-goal breach:** the digest is the conversation the user already sees, not data pasted in, and it tells the model to look every fact up again.
  - **Cost:** the system prompt changes every turn, so Ollama re-reads it and the tool definitions (about 1,500 tokens, a second or two) on every later turn. Round 1 measures it.
  - **Known scoring effect:** names from earlier turns still count as unsupported (the owner's decision on PR #4's finding 5). A conversation answer that repeats a name from the history may get the names flag. It is reported, not fixed.
- **Unseen refs are refused in the loop, not in the `Toolbox` (round 2).**
  - **Why:** "seen" is per turn by nature, and the loop knows exactly what reached the model. It is also one place for both the chat and the eval.
  - **Cost:** a guessing model spends one more round. Three loop tests that pass refs they never saw switch to names.
- **Retrieval tuning is "number of results" (round 4):** at most 2 passages per article, and up to 2 per asked-for title (at most 8). No re-chunking, so chunk ids stay the baseline's. Cost: a one-film question searched without a title filter gets at most 2 passages from that film.
- **Models are compared at their own default temperature:** qwen3:8b 0.6, qwen3.5:9b 1.0 (with a presence penalty of 1.5), ministral-3:8b 0.15. Num_ctx and thinking stay the same for all three.
  - **Why:** that is how the owner would chat with them, the same reasoning as the baseline's.
  - **Cost:** part of a difference may come from the sampling defaults, not the model.
- **No 7th tool in stage 5 (proposed; the owner's call).** Two owner questions need a count across records: `most-movies-director` and `actors-several-characters`.
  - **Agent done can't be reached without one:** `actors-several-characters` is one of four continuity_recast questions. At 0/5 that category can reach at most 15/20 = 75%, below the 80% bar. `most-movies-director` at 0/5 leaves multi_step at most 25/30 = 83%.
  - **Why not add a tool anyway:** it would be built for two held-out questions, which spends the held-out check.
  - **Cost:** stage 5 ends "not done" for a known, written-down reason. A counting tool is a candidate for after stage 5, with the owner's OK.
- **No `--regrade` option.** The questions and the scorer don't change, so nothing needs re-grading. It gets built only if the owner OKs a change to either.
- **Hand checks every round,** written as notes in `LOG.md` without changing any verdict:
  - whether each `first-after-endgame` pass names Far From Home as *the first* (the fact passes on the name alone, per the PR #4 review);
  - which passes came without a tool call (`holland-birthday` passed 5/5 that way in the baseline).
- **A summary script in the ledger** (`round_summary.py`, not committed) prints a round's row from its results JSON. It adds what the report doesn't total: the tools flag, incomplete answers, design examples and owner questions. Every number in `LOG.md` comes from the report or this script.

## Chat models to compare

Checked on 2026-12-03 against the Ollama library pages and the registry manifests (exact bytes). All three support tool calling in Ollama.

| tag | download | size, quantization | why |
|---|---|---|---|
| `qwen3:8b` (now) | 5.23 GB | 8.2B, Q4_K_M | the baseline |
| `qwen3.5:9b` | 6.55 GB (5.63 GB weights + 0.92 GB vision projector) | 9.0B, Q4_K_M | **The next generation of the same family.** The tool format is the same, so the comparison shows what a newer model alone brings. It needs Ollama 0.30.0 or newer (we have 0.40.19). Its page was updated a month ago. |
| `ministral-3:8b` | 6.02 GB | 8.9B including its vision encoder, Q4_K_M | **A different family** (Mistral AI's December 2025 release) and training recipe. It has no thinking mode. |

- **Not proposed:**
  - `llama3.1:8b` (4.92 GB) is a 2024 generation.
  - `granite4:tiny-h` (4.23 GB) is a 7B mixture of experts with 1B active: fast, but weaker.
  - `rnj-1:8b` (5.1 GB) has a 32K context.
  - The newer 9B names on the library page are ones I couldn't verify.
- **Memory:** each model must show `100% GPU` in `ollama ps` during its smoke run, next to Postgres and the embedder. If one doesn't, it is logged and skipped.
- **Thinking:** with `CHAT_THINK=false` the loop sends `think: false`. If Ollama refuses that for ministral-3 (no thinking mode), the fix is its own small test-first change before that model's eval: send `think` only to models whose `ollama show` lists "thinking". It is noted in the round.

## How a round runs

Paths: the ledger folder is `.superpowers/sdd/2026-12-03-mcu-guide-plan-5-improvement/` (untracked; it holds `progress.md`, each round's eval log, patches and `round_summary.py`; moved out before any commit, as in stages 3–4).

1. **Snapshot:** `git diff > <ledger>/before-round-K.patch`.
2. **The change, test-first** (the task's steps). Then `make check && make test` pass.
3. **The eval, in the background:** `make eval ARGS="--repeat 5" > <ledger>/round-K.log 2>&1`. About 18 minutes with qwen3:8b. Nothing else uses Ollama meanwhile.
4. **Compare:** `cd backend && uv run python <ledger>/round_summary.py evals/results/<best>.json evals/results/<new>.json`. Then apply the keep rule (Decisions), and do the hand checks.
5. **If dropped:**
   - `git diff > <ledger>/dropped-round-K.patch`;
   - then `git checkout -- . && git apply <ledger>/before-round-K.patch`;
   - then `make test` passes again.
6. **`LOG.md` entry** (the format is in Task 1).
7. **Ledger:** one line in `progress.md` (round, kept or dropped, results file).

---

## File structure

```
backend/
  evals/LOG.md                      # + stage 5: the rounds table, then one entry per round (modify)
  src/mcu_guide/
    agent/prompt.py                 # round 1: digest of earlier turns; round 5: the rules (modify)
    agent/loop.py                   # round 1: messages; round 2: refuse unseen refs (modify)
    agent/tools.py                  # round 3: watch-order paging; round 4: plot result count (modify)
    services/refs.py                # round 2: find_refs (modify)
    services/plots.py               # round 4: at most 2 passages per article (modify)
    config.py                       # round 5, only if a model wins: default CHAT_MODEL (modify)
  tests/
    test_loop.py, test_refs.py, test_tools.py, test_plots_service.py, test_config.py   # (modify)
.env.example, README.md             # round 5, only if a model wins (modify)
docs/superpowers/plans/2026-12-03-mcu-guide-plan-5-improvement.md   # + Execution notes
```

---

### Task 1: Round 0 — the unchanged agent again (the noise margin)

**Hypothesis:** two evals of the same agent differ by a few points. That difference is the noise every later round must beat.
**The change:** none.

**Files:**
- Modify: `backend/evals/LOG.md`
- Create (ledger, untracked): `round_summary.py`, `progress.md`

- [ ] **Step 1: Write `round_summary.py`** in the ledger. Given one or more results JSON files, it prints one column per file with:
  - overall pass;
  - pass per category;
  - runs with each of the four flags;
  - each design example as x/5;
  - owner questions' pass;
  - conversation runs without tools;
  - incomplete answers;
  - minutes.

  It reads only the JSON; nothing from `mcu_guide`.
- [ ] **Step 2: Check it against the baseline.** `round_summary.py evals/results/20261202-165720-qwen3-8b.json` must print the same numbers as `LOG.md`'s baseline tables: 47%, 17 no tools, 41 names, 52 sources, and so on.
- [ ] **Step 3: The eval** (background): `make eval ARGS="--repeat 5"`, on `mcu_guide_stage5`.
- [ ] **Step 4: Set N** (Decisions) and write it into the plan's Execution notes.
- [ ] **Step 5: `LOG.md`.** Add a "Stage 5" heading with:
  - **one "Rounds at a glance" table**, one row per round. Columns: round, change, kept?, overall pass, the six category passes, the four flags, design examples (x/5 each), owner pass, conversation no-tools runs, minutes.
  - **a short entry per round:** setup (model, data and chunking, agent state), the report's category table, the keep or drop decision and why, the hand-check notes, and what changed in the failure notes.

  Round 0's entry also states N.

---

### Task 2: Round 1 — earlier turns as a digest in the system prompt

**Hypothesis:** conversations skip tools because the history shows earlier questions answered with no tool use, as worked examples. With the history moved into the system prompt, the message list looks like a fresh one-question chat, and fresh chats use tools.
**The one change:** `run_turn` sends `[system prompt with a digest of the earlier turns, the question]` instead of `[system prompt, earlier questions and answers as messages, the question]`.
**Target:** conversation runs without tools (baseline 12/15).
**Keep if:** they fall to 6/15 or fewer, plus the general keep rule.

**Files:**
- Modify: `backend/src/mcu_guide/agent/prompt.py`, `backend/src/mcu_guide/agent/loop.py:99-116`
- Test: `backend/tests/test_loop.py`

**Interfaces:**
- Produces: `system_prompt(today: date, earlier: Sequence[ChatMessage] = ()) -> str` and `EARLIER_HEADING: str` in `agent/prompt.py`.
- Consumes: `trim_history` (unchanged) for which turns go into the digest.

- [ ] **Step 1: Write the failing tests** in `test_loop.py`:
  - `test_earlier_turns_go_into_the_system_prompt`:
    - history = Q "When did Copper Falcon come out?" / A "In 2008.", then Q "Who played Mira Vale?" / A "Ada Stone." The question is "Which other movies is she in?".
    - Assert `[m.role for m in sent] == ["system", "user"]`, and `sent[1].content` is the question.
    - The system content has, in this order, `EARLIER_HEADING`, `"User: When did Copper Falcon come out?"`, `"You: In 2008."`, `"User: Who played Mira Vale?"`, `"You: Ada Stone."`. It still has `"Today's date is 2026-12-02."`.
  - `test_without_history_the_system_prompt_has_no_digest`: `system_prompt(TODAY) == SYSTEM_PROMPT.format(today="2026-12-02")`, and `EARLIER_HEADING` is not in it.
  - **Rewrite `test_history_is_trimmed_and_old_tool_messages_are_dropped`:**
    - Two messages are sent.
    - The digest holds `User: Q2` to `User: Q7` and `You: A2` to `You: A7`.
    - It holds neither `Q1` nor `A1` (as whole lines), and no tool message's content.
- [ ] **Step 2: Run** `cd backend && uv run pytest tests/test_loop.py -v`. **Expected:** the three tests FAIL (the history is still sent as messages).
- [ ] **Step 3: Implement.** The digest is appended after "Today's date…", one `User:` / `You:` line pair per turn. The heading's exact text:

  `EARLIER_HEADING = 'Earlier in this conversation (use it only to understand what the new question refers to, such as "she" or "that movie"; look every fact up again with the tools):'`

  - `run_turn` builds `[ChatMessage("system", system_prompt(today, trim_history(history))), ChatMessage("user", question)]`.
  - Update the module docstring's step 1 and the comment on `MAX_HISTORY_TURNS`.
- [ ] **Step 4: Run** `make check && make test`. **Expected:** all pass.
- [ ] **Step 5: The round** ("How a round runs", steps 3–7). Also note the change in seconds per conversation run.

---

### Task 3: Round 2 — refuse refs the model hasn't seen in this turn

**Hypothesis:** guessed refs make plot and detail lookups hit the wrong record. In the baseline, `tony-death`, `eternals-budget` and `wanda-arc` had 15 runs with a sources flag between them. An error that says "find the ref with search first" sends the model to `search`.
**The one change:** before running a call, the loop checks every argument that is a ref. If the ref hasn't appeared in this turn's question or in any tool result the model has read in this turn, the call isn't run, and the model gets an error.
**Target:** runs with the sources flag (now: the current best's count).
**Keep if:** they fall by more than 5, the plot category doesn't fall, and incomplete answers rise by no more than 5. The general keep rule also applies.

**Files:**
- Modify: `backend/src/mcu_guide/services/refs.py`, `backend/src/mcu_guide/agent/loop.py`
- Test: `backend/tests/test_refs.py`, `backend/tests/test_loop.py`

**Interfaces:**
- Produces: `find_refs(text: str) -> frozenset[str]` in `services/refs.py`: every title, character, actor and wiki ref in `text`, written as `format_ref` writes them. In `loop.py`: `UNSEEN_REF: str` (with a `{refs}` placeholder) and `_unseen_refs(arguments: Mapping[str, Any], seen: Set[str]) -> list[str]`.
- Consumes: `parse_ref`, `format_ref`.

- [ ] **Step 1: Write the failing tests:**
  - `test_refs.py`: `test_find_refs_lists_every_ref_in_a_text`:
    - `find_refs('{"ref":"title:movie:12","x":["character:3"]} wiki:5 and title:show:1')` returns `{"title:movie:12", "character:3", "wiki:5", "title:show:1"}`;
    - `find_refs("title:movie:12")` doesn't contain `"title:movie:1"`;
    - `find_refs("Iron Man")` is empty.
  - `test_loop.py` (these use a small `ResultTools` fake whose results are given per tool name; `ScriptedTools` stays as is):
    - `test_a_ref_the_model_has_not_seen_is_refused`: the first call is `get_title(title="title:movie:1")`.
      - The tools were never called.
      - The step has `ok=False`.
      - The tool message's content holds `"title:movie:1"` and `"search"`.
    - `test_an_unseen_ref_inside_a_list_is_refused`: `search_plots(question="q", titles=["title:movie:9"])` is refused the same way.
    - `test_a_ref_from_an_earlier_result_is_accepted`: `search` returns `'{"matches":[{"ref":"title:movie:1"}]}'`, then `get_title(title="title:movie:1")` runs.
    - `test_a_seen_ref_is_accepted_with_brackets_or_quotes`: after that search, `search_plots(question="q", titles=["[title:movie:1]"])` runs. *(Review Focus 2)*
    - `test_refs_in_an_error_result_count_as_seen`: the first result is `ok=False` with content `'{"error":"Several titles match: title:movie:1 X, title:movie:2 Y"}'`. Then `get_title(title="title:movie:2")` runs. *(Review Focus 3)*
    - `test_names_are_never_refused`: `get_title(title="Copper Falcon")` runs as the first call.
    - `test_a_ref_in_the_question_counts_as_seen`: the question holds `"title:movie:1"`, and `get_title(title="title:movie:1")` runs.
  - **Existing loop tests** whose first calls pass refs they never saw now use names. These are three tests, at lines 121 and 135, 145–147, and 318: `"Copper Falcon"` for the title, `"Mira Vale"` for `character:1`. Their assertions change to match.
- [ ] **Step 2: Run** `uv run pytest tests/test_refs.py tests/test_loop.py -v`. **Expected:** the new tests FAIL (`find_refs` doesn't exist; refs aren't checked).
- [ ] **Step 3: Implement.**
  - **`find_refs`** uses one pattern: the four ref shapes, with `(?!\d)` at the end so `title:movie:1` isn't found inside `title:movie:12`.
  - **In `run_turn`:**
    - `seen` starts as `find_refs(question)`.
    - A call with unseen refs gets `_refused(UNSEEN_REF.format(refs=", ".join(unseen)))` and doesn't run.
    - After each result goes into the messages, its refs are added to `seen`: `seen |= find_refs(result.content)`. That covers errors too, but not refusals; a result left out for lack of room is the `NO_ROOM` error, so its refs never count.
  - **`_unseen_refs`** checks every string value, and every string inside a list value, that `parse_ref` reads as a ref.
  - **The message:**

    `UNSEEN_REF = "Not run: {refs} didn't come from a tool result for this question. Find the ref with search first, or pass the exact name."`
- [ ] **Step 4: Run** `make check && make test`. **Expected:** all pass, including `test_eval_run.py`: a refused call has no recorded result, like the 5th call in a round.
- [ ] **Step 5: The round.** Note how many calls were refused (they show as `✗` steps in the JSON), and whether the model searched afterwards.

---

### Task 4: Round 3 — watch-order windows say how to see the rest

**Hypothesis:** the model reads one 30-title window and stops. `endgame-story-order` (0/5) never asked for the titles before its window, and `mcu-2021` (1/5) never paged to 2021. `first-after-endgame` (0/5) asked for "before" instead of "after". A result that says how many titles lie on each side, with the exact call to see them, and clearer before/after descriptions, should get the model to page and pick the right direction.
**The one change:** `get_watch_order` results gain `"earlier"` and `"later"` paging hints, and its descriptions explain them.
**Target:** watch_order pass (baseline 1/15).
**Keep if:** it reaches 4/15 or more, plus the general keep rule.

**Files:**
- Modify: `backend/src/mcu_guide/agent/tools.py` (`WatchOrderArgs`, the `get_watch_order` entry in `_TOOLS`, `_get_watch_order`)
- Test: `backend/tests/test_tools.py`

**Interfaces:**
- Produces, in a `get_watch_order` result:
  - `"earlier": {"titles": int, "next_call": {"continuity": str, "order": str, "before": "<first title's ref>"}}` when titles come before the window;
  - `"later": {"titles": int, "next_call": {"continuity": str, "order": str, "after": "<last title's ref>"}}` when titles come after it;
  - both left out otherwise.
- `_get_watch_order` passes `limit=WATCH_LIMIT` explicitly, with `WATCH_LIMIT` imported into `agent/tools.py`, so tests can make the window small with `monkeypatch.setattr("mcu_guide.agent.tools.WATCH_LIMIT", 2)`.

- [ ] **Step 1: Write the failing tests** in `test_tools.py`:
  - `test_get_watch_order_says_how_to_see_later_titles` (limit 2, release order):
    - `data["later"] == {"titles": data["total"] - 2, "next_call": {"continuity": "MCU", "order": "release", "after": data["titles"][-1]["ref"]}}`;
    - `"earlier" not in data`.
  - `test_get_watch_order_says_how_to_see_earlier_titles` (story order; Review Focus 4):
    - take the 4th story title's ref from a full call first, then set limit 2 and call with `before` = that ref;
    - the window is n 2–3;
    - `data["earlier"] == {"titles": 1, "next_call": {"continuity": "MCU", "order": "story", "before": data["titles"][0]["ref"]}}`.
  - `test_get_watch_order_story_with_not_placed`: add that `"earlier"` and `"later"` are both absent (the whole list fits).
  - `test_watch_order_definition_explains_paging`:
    - the tool's description contains `"next_call"`;
    - `after`'s description contains `"starting with the very next title"`;
    - `before`'s contains `"ending with the title right before it"`.
- [ ] **Step 2: Run** `uv run pytest tests/test_tools.py -v`. **Expected:** the four FAIL.
- [ ] **Step 3: Implement.** The exact texts:
  - **the tool:** `"The titles of one continuity in release order or in story (chronological) order, 30 at a time. A result with \"earlier\" or \"later\" has more titles on that side: call again with its next_call to see them."`
  - **after:** `"Only titles after this one (a ref or exact title), starting with the very next title."`
  - **before:** `"Only titles before this one (a ref or exact title), ending with the title right before it."`

  The counts:
  - `earlier.titles = found.first - 1`;
  - `later.titles = found.total - last`.
- [ ] **Step 4: Run** `make check && make test`. **Expected:** all pass.
- [ ] **Step 5: The round.** Note whether the model followed `next_call`, and in which direction.

---

### Task 5: Round 4 — retrieval: passages spread over articles (number of results)

**Hypothesis:** one article crowds out the others.
- `avengers-endings` searched four films and got 5 passages from two of them.
- `wanda-arc` got WandaVision passages only.

At most 2 passages per article, and up to 2 per asked-for title, give every film a chance.

**The one change:** `search_plots` (service) caps passages per article, and the tool asks for more passages when several titles are named.
**Target:** plot pass (baseline 8/35).
**Keep if:** it rises by 3 runs or more, plus the general keep rule.
**Chunking:** unchanged, the baseline's (1,200 characters; lead and story sections).

**Files:**
- Modify: `backend/src/mcu_guide/services/plots.py`, `backend/src/mcu_guide/agent/tools.py` (`_search_plots`, the description)
- Test: `backend/tests/test_plots_service.py`, `backend/tests/test_tools.py`

**Interfaces:**
- Produces, in `services/plots.py`:
  - `PASSAGES_PER_ARTICLE = 2`;
  - `MAX_PLOT_RESULTS = 8`;
  - `plot_result_limit(title_count: int) -> int`, which is `min(MAX_PLOT_RESULTS, max(PLOT_RESULTS, PASSAGES_PER_ARTICLE * title_count))`;
  - `search_plots(..., limit: int = PLOT_RESULTS, per_article: int = PASSAGES_PER_ARTICLE)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_plots_service.py`:
    - `test_at_most_two_passages_come_from_one_article`:
      - add a third Falcon chunk to the catalog session (section "Plot", vector `[0.0, 0.9, 0.1]`, the fake model);
      - query `[0.5, 1.0, 0.0]`;
      - with `per_article=2`, the chunk ids are `[PLOT_CHUNK, <new>, PREMISE_CHUNK]`;
      - with `per_article=3`, they are `[PLOT_CHUNK, <new>, INTRO_CHUNK, PREMISE_CHUNK]`.
    - `test_titles_that_share_an_article_get_at_most_two_passages` (Review Focus 5):
      - add two more Quiet Town chunks;
      - limit to `[QUIET_TOWN_S1, QUIET_TOWN_S2]` with `limit=8`;
      - 2 passages come back, each with `titles == (TitleRef(SHOW, 1), TitleRef(SHOW, 2))`.
    - `test_plot_result_limit_grows_with_the_titles_asked_for`: for 0, 1, 3, 4 and 6 titles, the limits are 5, 5, 6, 8 and 8.
  - `test_tools.py`: `test_search_plots_definition_says_how_many_passages`: the description contains `"at most 2 from one article"`.
- [ ] **Step 2: Run** `uv run pytest tests/test_plots_service.py tests/test_tools.py -v`. **Expected:** the new tests FAIL.
- [ ] **Step 3: Implement.**
  - **The cap:** a window function in a subquery, `row_number() over (partition by article_id order by distance, id)`, keeps rows with a rank of at most `per_article`. The outer query orders by distance and id, then applies the limit. A comment says what a window function is, since the owner meets it here first.
  - **`_search_plots`** passes `limit=plot_result_limit(len(searchable))`.
  - **The new description:**

    `"Search the Wikipedia plot text of movies and shows for the passages most relevant to a question about the story: what happens, who does what, how it ends. Returns up to 5 passages, at most 2 from one article; up to 8 when you name several titles."`
- [ ] **Step 4: Run** `make check && make test`. **Expected:** all pass.
- [ ] **Step 5: The round.** For `avengers-endings` and `wanda-arc`, note how many different articles the passages came from.

---

### Task 6: Round 5 — compare chat models (waits for the owner's OK to download)

> **Owner decision (2026-12-03):** pull and compare `qwen3.5:9b` only, not `ministral-3:8b`. The steps below apply to that one candidate.

**Hypothesis:** a newer model (`qwen3.5:9b`) or a different family (`ministral-3:8b`) sticks to tool results better (fewer names flags), and compares lists better (`civil-war-homecoming` 0/5, `hulk-recast` 0/5).
**The one change:** the chat model, chosen with `--model`. No agent code changes.
**Switch the default if:** the candidate's overall pass is at least max(N, 5 points) above the current model's on the same agent, its names flags are no higher, its owner questions' pass isn't lower, and its full eval takes at most twice as long. When both candidates qualify, the higher overall pass wins.

**Files:**
- Modify, only if a model wins: `backend/src/mcu_guide/config.py` (`chat_model` default), `.env.example` (`CHAT_MODEL` and its pull line with the size), `README.md` (the pull line), `backend/tests/test_config.py` (`test_chat_settings_have_defaults`), and the worktree's `.env`.

- [ ] **Step 1: The owner's OK on the downloads** (asked with this plan). Without it, this round is skipped and logged as skipped.
- [ ] **Step 2: Pull and check:**
  - `ollama pull qwen3.5:9b` and `ollama pull ministral-3:8b`;
  - `ollama show <tag>` lists "tools" for each.
- [ ] **Step 3: Smoke run each model:**
  - `ollama stop qwen3:8b`;
  - `make eval ARGS="--model <tag> --question black-panther-release --show-answers"`;
  - `ollama ps` shows `100% GPU`.
  - If Ollama refuses `think: false` for ministral-3, do the test-first fix described under "Chat models to compare" first.
- [ ] **Step 4: Full evals, one model at a time** (background): `make eval ARGS="--repeat 5 --model <tag>"`. Before switching models, run `ollama stop` on the previous one.
- [ ] **Step 5: Decide.** If a model wins:
  - write the failing `test_config.py` assertion for the new default first;
  - then change `config.py`, `.env.example`, `README.md` and `.env`;
  - then run `make check && make test`.
- [ ] **Step 6: `LOG.md`:** one row per model in the table, plus one entry comparing them. It covers speed (minutes) and the categories each model is better or worse at.

---

### Task 7: Round 6 — the prompt, rewritten for the chosen model

**Hypothesis:** after one `search`, the model lists titles from memory (`loki-actor`, `quill-avengers`, `idris-elba`: names flags in nearly every baseline run). That happens because nothing says that `search` doesn't tell which titles someone is in.
- **Tool routing:** saying which tool holds which fact should fix that.
- **Grounding:** "every name must come from this question's tool results" should cut the remaining memory answers.
- **Continuity:** "MCU first, then the others" in place of "prefer the MCU" should stop `wolverine-movies` from dropping the X-Men Wolverine, while `blade-mcu` still leads with the MCU film.

**The one change:** the rules in `SYSTEM_PROMPT`. Nothing else.
**Target:** runs with the names flag.
**Keep if:** they fall by at least a quarter, plus the general keep rule.

**Files:**
- Modify: `backend/src/mcu_guide/agent/prompt.py`
- Test: `backend/tests/test_loop.py` (`test_system_prompt_states_the_rules_and_todays_date`)

- [ ] **Step 1: Update the test first.**
  - It asserts these phrases:
    - `"get_appearances lists the titles"`;
    - `"must come from a tool result for this question"`;
    - `"start with the MCU"`.
  - It no longer asserts `"prefer the MCU"`.
  - Run it. **Expected:** FAIL.
- [ ] **Step 2: Rewrite the rules.** The draft below, for the owner to review with this plan, can be adjusted to the chosen model's habits from round 5. No titles, characters, actors or facts go in, apart from the existing continuity example.

  ```
  Rules:
  1. Look facts up with the tools before you answer, even when you think you know the answer.
     Every title, character, actor, date and number in your answer must come from a tool
     result for this question.
  2. If the tools don't find something, say that the MCU Guide's data doesn't have it. Never
     fill gaps from memory.
  3. Pick the tool that holds the fact:
     - search finds names and their refs. It doesn't tell which titles someone is in.
     - get_appearances lists the titles a character or actor is in.
     - get_cast lists who is in one title.
     - get_title gives one title's dates, phase, director, box office and post-credit scenes.
     - get_watch_order lists titles in release or story order.
     - search_plots finds what happens in a story.
  4. Tool results give each item a ref, such as "title:movie:1". Pass refs to the other
     tools, and only refs a tool gave you.
  5. The same name can exist in several continuities, for example Wolverine in the MCU and in
     the X-Men Universe. Say which continuity each fact comes from. When the question doesn't
     say which, start with the MCU, then cover the other continuities the tools found.
  6. When a character has "recast": true, name every actor in "played_by" and say that the
     data doesn't tell which actor played the role in which title. Don't name an actor for a
     title, even if you remember one.
  7. Answer in a few sentences or a short list. Don't mention refs or tool names in the answer.
  ```
- [ ] **Step 3: Run** `make check && make test`. **Expected:** all pass.
- [ ] **Step 4: The round.**

---

### Task 8 (only if triggered): Round 7 — leave introductions out of plot search

**Trigger:** after round 6, at least 3 failing plot runs are "retrieval" failures, where article introductions took the places of plot passages. The baseline notes saw this in `avengers-endings` and `bucky-winter-soldier`. Without the trigger, this round is skipped and the reading guide says why.
**The one change:** `search_plots` (service) searches only story sections (`section != LEAD_SECTION`). No re-chunking or re-embedding; the chunk ids stay.
**Target:** plot pass.
**Keep if:** it rises by 3 runs or more, plus the general keep rule.

- [ ] **Step 1: Failing test** in `test_plots_service.py`, `test_introductions_are_not_searched`: the query `[1.0, 0.0, 0.0]`, closest to `INTRO_CHUNK`, doesn't return `INTRO_CHUNK`.
- [ ] **Step 2: Implement** the filter and update the description's section list in `services/plots.py`. `make check && make test`.
- [ ] **Step 3: The round.**
- **Not planned: chunk size.** It would mean fetching every article again from Wikipedia (only chunks are stored, not the articles) and embedding them all again. The new text would also be newer revisions, which mixes two changes. It's proposed to the owner only if the failure notes point at passages cut in the wrong place.

---

### Task 9 (only if triggered): Round 8 — check a tool-less first reply once

**Trigger:** after round 6, 5 or more runs still answer without any tool call (the baseline had 17; `holland-birthday` passed 5/5 without one). Without the trigger, this round is skipped.
**The one change:** in `run_turn`, the first reply of a turn is held back until it is complete. If it calls no tool, the loop doesn't show it. Instead it adds that reply and the user message `NUDGE = "Check this with the tools before you answer."`, and asks once more. Every later reply streams as now.
**Target:** runs without tools.
**Keep if:** they fall by half or more, plus the general keep rule.
**Cost, for the reading guide:** a first reply without tools no longer streams; it appears whole, after the second call. Small talk ("thanks") costs one extra model call.

- [ ] **Step 1: Failing tests** in `test_loop.py`:
  - `test_an_answer_without_tools_is_checked_once`: the replies are "Paris." then a tool call then "Done.". Only "Done." is in the answer text, and the second call's last message is `NUDGE`.
  - `test_the_check_happens_only_once`: the replies are "A." and "B.". The answer is "B.", and the model was called twice.
  - `test_a_first_reply_with_tools_is_not_held_back`: unchanged streaming. The existing streaming tests still pass.
- [ ] **Step 2: Implement** in `loop.py`, with a comment on why the first reply waits. `make check && make test`.
- [ ] **Step 3: The round.**

---

## Milestone checkpoint (end of plan 5)

- [ ] `make check && make test` pass. Every round is in `LOG.md`, kept and dropped alike, with the "Rounds at a glance" table complete.
- [ ] **One fresh whole-branch review** (Opus, fresh context). Fix its Critical and Important findings test-first. If a fix changes what the agent does, run one more full eval and log it as "after review fixes".
- [ ] **Execution notes** at the end of this plan: where the built code differs from the plan, the value of N, and which chunking each round ran on.
- [ ] **Stop and hand over to the owner** with a reading guide:
  - **a table of every round:** the change, pass by category, the four flags, the design examples, and the owner questions' pass;
  - **what was kept and what was dropped,** with the numbers;
  - **whether the agent is done,** and what still fails and why (at least `actors-several-characters` and `most-movies-director`, see Decisions);
  - **which files to read first:**
    1. `agent/loop.py` (the digest and the ref check);
    2. `agent/prompt.py`;
    3. `agent/tools.py` (watch-order paging, plot limits);
    4. `services/plots.py` (the window function);
    5. `evals/LOG.md`;
  - **every ruling above** with its cost if wrong, and the minor items deferred;
  - **housekeeping:** whether to keep the pulled models (about 12.6 GB for both).
- [ ] **No commit or PR** until the owner asks. A PR targets `main`.
- [ ] **Next:** stage 6, the chat in the browser over SSE.

## Execution notes

Written during execution (2026-12-03). Every ruling is also in the ledger, with its cost if wrong.

- **N = 4 points.** Round 0 passed 64/135 against the baseline's 63/135, a difference of 1 point, so the floor of 4 decides.
- **Chunking:** every round ran on the baseline's chunking in `mcu_guide_stage5`. No round re-chunked or re-embedded anything.
- **Scorer change (the owner's OK, after round 2):** `says_not_found` now allows one adverb between "not" and the verb ("not explicitly provided"). It was built test-first. Every saved result was graded again with it, and the rounds compare re-graded numbers from then on. Only `eternals-budget` changed, and no keep-or-drop decision did.
  - **Differs from the plan:** the plan said a `--regrade` option would be built if the scorer changed. Instead, a ledger script (`regrade_not_found.py`, not committed) re-grades the saved files into `backend/evals/results/regraded/`, keeping the originals. It was a one-off for one pattern, so a permanent CLI option seemed more than needed.
- **Round 0** ran while `qwen3.5:9b` was downloading, so its minutes may read a little high. Speed comparisons use round 5's own numbers instead.
- **Round 1** also changed one eval test: `test_eval_run.py::test_history_goes_before_the_question` pinned the old message list. It now checks that the history reaches the model through the digest. The eval's own code didn't change.
- **Round 3** was kept as a whole, although qwen3:8b followed the paging hint (`next_call`) 0 times in 15. The gain came from the clearer after/before wording.
- **Round 4** added one test the plan didn't list (`test_search_plots_asks_for_two_passages_per_named_title`), because the fake catalog has too few chunks to show the limit through the real query. The round was dropped and its code reverted with `git apply -R` of its own patch. That's the same result as the plan's checkout-and-reapply, with fewer steps.
- **Round 5:**
  - **One model, not two:** only `qwen3.5:9b` was compared (the owner's decision), and `ministral-3:8b` wasn't pulled.
  - **A different build:** `ollama pull qwen3.5:9b` on this Mac gave a 7.64 GB MLX nvfp4 build, not the 6.55 GB gguf Q4_K_M build in the table above. It ran 100% on the GPU.
  - **Not switched:** it passed every switch check except time (74 min against 21, 3.5×). The owner, shown the numbers after stage 5, kept qwen3:8b (2026-12-04).
- **Round 6's draft** was written before round 5 and parked as a patch, so round 5 ran on round 3's prompt. Rule 3 got one line the plan's draft didn't have: `get_watch_order` lists 30 titles at a time, so call it again with `next_call` to see the rest. This was added because round 3 showed the hint was never followed.
- **Commits during the run:** the owner asked for a commit and push after round 4. Rounds 1–3, the scorer change and the log up to round 4 were committed (`15cfe2a`..`b76ad77`).
- **Round 6's first eval** was stopped by the owner at about 20 of 135 runs, and it wrote no results file. The eval was later run again from the start.
- **Round 6 was dropped,** so the prompt the plan calls "rewritten for the chosen model" isn't in the agent. The prompt is still round 1's, with the digest (which the PR #5 review moved into the question's message, below).
- **Rounds 7 and 8's triggers** ("after round 6") were checked on round 3's results, the current best, because that is the agent those rounds change. Round 6's results were a cross-check: round 8 triggers on both, and round 7 only on round 3, since round 6's plot runs barely called `search_plots`. The check is a ledger script, `trigger_check.py`. It counts a failing plot run as crowded when more than half of its passages are introductions.
- **Round 7** was dropped by its target (plot 15 → 15), although it fixed what `avengers-endings` reads and changed nothing else.
- **Round 8's draft** was written test-first while round 6's eval ran, and parked as a patch. Besides the plan's three tests, six `test_loop.py` tests and two `test_eval_run.py` tests that script a straight answer now script a second reply for the check. The third plan test passed before the change too. It is renamed `test_a_first_reply_with_tools_shows_its_text_before_the_tool_runs`, because the first reply *is* held back until it is complete; a fake model streams at once, so a test can't see that.
- **Round 8's cost differs from the plan's line under Task 9.** A first answer without tools isn't shown whole after the second call: it is never shown. The user sees nothing while it is written, then the second reply streams. A first reply with text and tool calls shows its text in one go when it is complete.
- **Void after the drops:** Review Focus 5 (round 4's test) and the reading-guide entries for "plot limits" and "the window function" (`services/plots.py`) point at round 4's code, which isn't in the branch.
- **Final review (Opus, fresh context):** no Critical findings. Two Important ones were fixed test-first or as text:
  - A refused ref counted as seen, because the refusal names it, so the same guess ran on the next try (the round 2 check had a hole). Now only a result a tool gave counts (`test_a_refused_ref_stays_unseen`). No saved run since round 2 took that path, so no eval was re-run.
  - Round 8's behaviour was described wrongly (above), in `LOG.md`, this plan, one test name and two docstrings.
- **Round 8 was kept** (runs without tools 10 → 0, nothing else lower), and then dropped by the owner after the PR #5 review (below).
- **Seeds make answers repeat:** with a fixed seed, the same prompt almost always gives the same answer word for word. Round 0 matched the baseline in 134 of 135 answers (one `wanda-arc` run differed). In rounds 7 and 8, every run whose prompt didn't change gave round 3's answer. So a round changes, in practice, only the runs whose prompts it changes. Gains in untouched questions after a changed tool description (round 4) come from the new prompt text, not from sampling.
- **PR #5 review (2026-12-04):** a read-only review found no bug that changes answers. It found four problems, and the owner chose fixes 1, 2 and 4, and dropping round 8. They are in commit `62afd7d`, each test-first; 458 tests pass.
  - **Round 8 dropped:** it changed none of the 135 eval answers, it hid the first reply, and the eval couldn't see when it fired. Finding 3 (record the check) is moot without it.
  - **Fix 1, the digest moved:** it goes into the question's message, not the system prompt. qwen3's template puts the tool list after the system prompt, so the round 1 layout made Ollama read the tool list again on every follow-up: 3.7–3.8 s against 0.3–0.5 s, measured. This also corrects round 1's LOG entry ("no slowdown shows") and the Decisions' estimate ("about 1,500 tokens, a second or two"); the tool list is about 730 tokens.
  - **Fix 2, paging in range:** paging hints count only titles inside after/before (`WatchList.earlier`/`later` in the service, which stage 7 reuses), and "later" keeps the before bound. The tool description didn't change.
  - **Fix 4, echoed refs:** a call's own refs don't count as seen when its error quotes them back.
  - **One full eval after the fixes** ("After the PR #5 review" in `LOG.md`): 80/135, the same as rounds 3 and 8, with no verdict or flag changed. 14 answers are worded differently, in `conv-pepper`, `conv-gamora` and `endgame-story-order`.
  - **The agent at the end of stage 5** is round 3's with these fixes. Rounds 1, 2 and 3 are kept; rounds 4, 6, 7 and 8 are dropped; round 5's model isn't switched.
  - **Deferred, from the review:**
    - the ref pattern is defined twice (`refs.py`, `grade.py`);
    - `_paging`'s docstring still claims that a ready-made call is easier for a small model;
    - the tool description says "30 at a time" instead of using `WATCH_LIMIT`.
