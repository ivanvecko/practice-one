# Eval log

One entry per round: the baseline first, then each stage 5 improvement round (one change per round, then a re-run). Scores and notes only: never Wikipedia text or quoted answers. Those stay in the git-ignored `results/` folder.

How to read the numbers:
- **pass:** every expected fact is in the answer (and nothing from `forbid`). A not_in_data question passes only when the answer says the data doesn't have it.
- **The four flags** are counted apart from pass, in runs:
  - **no tools:** the answer came without any tool call.
  - **names:** the answer names a title, character or actor from our database that neither the question nor any tool result in that turn contains, which is a sign of answering from memory.
  - **sources:** an expected record never showed up in the tool results.
  - **tools:** no call of an expected tool returned a result without an error.
- **Model errors** (Ollama stopped, timed out) fail their run. The report counts them in its header, lists them under "Errors", and doesn't judge "agent done" when there are any.
- **Agent done (spec §11):** all three design examples pass in every run, every category scores at least 80%, and no run has the names flag. It is judged only on a finished run of the whole question file.

---

## Baseline (2026-12-02)

**Setup**
- **Agent:** as on PR #3's tip, b84a8b3 (branch `claude/stage-4-eval-60dca5`; the eval code is uncommitted on top). The only change to the agent is that `build_chat_model` takes a temperature and a seed; with neither set it behaves as before.
- **Model:** qwen3:8b, the model's default temperature. Embeddings: nomic-embed-text:v1.5.
- **Data:** `mcu_guide_stage4`.
- **Runs:** seeds 1–5. The agent is told today is 2026-12-02.
- **Size:** 27 questions x 5 seeds = 135 runs, 17.4 min of model and tool time. The wall clock was the same, 17 min 23 s.
- **Command:** `make eval ARGS="--repeat 5"`.

**Categories**

| category | questions | runs | pass | no tools | names | sources |
|---|---:|---:|---:|---:|---:|---:|
| lookup | 3 | 15 | 100% | 0 | 0 | 0 |
| multi_step | 6 | 30 | 60% | 2 | 17 | 7 |
| watch_order | 3 | 15 | 7% | 0 | 3 | 10 |
| plot | 7 | 35 | 23% | 5 | 19 | 20 |
| continuity_recast | 4 | 20 | 25% | 0 | 2 | 0 |
| not_in_data | 4 | 20 | 80% | 10 | 0 | 15 |
| **all** | 27 | 135 | **47%** | 17 | 41 | 52 |
| all except review | 22 | 110 | 44% | 17 | 30 | 52 |

**Design examples**

| id | category | pass | facts | names | sources | tools |
|---|---|---:|---:|---:|---:|---:|
| endgame-story-order | watch_order | 0/5 | 33% | 0/5 | 5/5 | 0/5 |
| wanda-arc | plot | 1/5 | 20% | 4/5 | 5/5 | 5/5 |
| loki-actor | multi_step | 3/5 | 80% | 5/5 | 0/5 | 5/5 |

**Conversations** (a fixed two-turn history before the question)

| id | category | pass | no tools | names |
|---|---|---:|---:|---:|
| conv-pepper | multi_step | 5/5 | 2/5 | 2/5 |
| conv-gamora | plot | 0/5 | 5/5 | 5/5 |
| conv-hemsworth-age | not_in_data | 2/5 | 5/5 | 0/5 |

**By origin**

| origin | questions | runs | pass |
|---|---:|---:|---:|
| claude | 17 | 85 | 51% |
| review | 5 | 25 | 60% |
| owner | 5 | 25 | 20% |

**Agent done: not done.**
- Design examples: endgame-story-order 0/5, wanda-arc 1/5, loki-actor 3/5.
- Below 80%: multi_step 60%, watch_order 7%, plot 23%, continuity_recast 25%.
- 41 runs with unsupported names.

### Failure notes for stage 5

Each failing question, with the kind of failure it looks like (from the full results):
- **from memory:** no tool call, or names no tool returned.
- **retrieval:** the right tool, but the passages or records didn't hold the fact.
- **tool use:** a wrong tool, ref or argument, the round cap, or a full context.
- **scoring:** a right answer the facts missed.

| question | pass | kind | what happened |
|---|---:|---|---|
| endgame-story-order | 0/5 | tool use | Read one window of the story order (titles 11–40 of 84) and never asked for the part before it, where The First Avenger and Captain Marvel are. Each run first tried "Endgame", which isn't an exact title. |
| wanda-arc | 1/5 | tool use, retrieval | 4 runs searched plots limited to guessed refs (title:movie:1–5, the Hulk and Iron Man films); 1 run searched without titles and got WandaVision passages only. Never used get_appearances. The rest came from memory. |
| loki-actor | 3/5 | from memory | Stopped after `search`; the titles in every answer came from memory, the 3 passes too. |
| civil-war-homecoming | 0/5 | tool use | Called get_cast for both movies. Both results list Steve Rogers, but every answer kept only Peter Parker and Tony Stark. The tools were right; the model compared the two lists wrongly. |
| first-after-endgame | 0/5 | tool use | Asked for titles *before* Endgame instead of after, then named a 2019 title from before it. |
| mcu-2021 | 1/5 | tool use, from memory | Asked for windows that can't reach 2021 (page 1 of the release order, or one title), then named 2021 titles from memory, some of them wrong. |
| tony-death | 3/5 | tool use, from memory | Every run limited search_plots to a guessed, wrong ref (Civil War or another film). The Endgame record never came back (sources 5/5), so the 3 passes came from memory. |
| bucky-winter-soldier | 4/5 | retrieval | In one run the passages didn't mention Hydra (the best match was another film's introduction), and the answer gave a different origin from memory. |
| avengers-endings | 0/5 | tool use, retrieval | 2 runs used get_title, which has no plot, and took Doomsday for Age of Ultron. 3 runs searched the plots of all four films at once: the 5 passages came from only two of them (The Avengers and Endgame), several from introductions. |
| wolverine-movies | 0/5 | tool use | 4 runs followed only the MCU Wolverine and never the X-Men Universe one the search also returned; 1 run stopped after `search`. |
| hulk-recast | 0/5 | from memory | `search` showed both actors and the recast flag. The answers assigned actors to films from memory instead of saying the data doesn't say who played the Hulk where. |
| eternals-budget | 4/5 | from memory | One run gave a remembered budget. Every run called get_title on a guessed, wrong ref (sources 5/5). A timing run before the baseline also invented a box-office figure, which no check catches. |
| conv-gamora | 0/5 | from memory | No tool call in any run after the history. |
| conv-hemsworth-age | 2/5 | from memory | No tool call; 3 runs gave an age or a birth date from memory. |
| most-movies-director | 0/5 | tool use | Searched names for "director", then said the data doesn't have it. Directors are only in get_title, one movie per call, and counting 38 movies takes more calls than the loop allows (6 rounds of 4). |
| multiverse-first | 0/5 | tool use | Searched names, took the 2022 title with "Multiverse" in it, and never searched the plot text. |
| actors-several-characters | 0/5 | tool use | Searched actors for a whole sentence, found nothing, and said the data doesn't have it. No tool lists actors by how many characters they play. |
| kang-last-movie | 0/5 | from memory | Found Kang's one movie correctly (search, then get_appearances) but never searched its plot. The ending came from memory and is vague. |

**Passed, but from memory** (pass counts that overstate the agent):
- `quill-avengers` 5/5 and `idris-elba` 5/5 have the names flag in every run. The movie lists came from memory after one `search`. For `idris-elba`, no answer named the one movie the data has (Thor: Love and Thunder); the widened fact accepts the remembered ones.
- `tony-death`: all three passes are memory answers (above).
- `holland-birthday` 5/5 and `conv-pepper` 2 of 5 answered without a tool call.

**Scoring:** no baseline failure is a scoring problem, and no run ended in a model error. Two not-found phrasings ("isn't in the data", "not provided") were fixed before the baseline. After the final review widened the not-found phrases and ignored markdown underscores, the saved answers were graded again: no verdict changed. The same after the PR #4 review fixes (an order-aware story-order fact, more not-found wordings, wider forbid lists, names after a line break in a passage): no verdict or flag changed, so the tables above stand.

**Where stage 5 might start**, ordered by how many runs each pattern touches:
1. **Answering from memory after one tool call:** 41 runs with unsupported names. The prompt could require a records tool (get_appearances, get_cast, search_plots) before any list of titles.
2. **Guessed refs:** search_plots and get_title called with a ref the model never got from `search`: wrong in all 5 runs of `tony-death` and `eternals-budget`, and in 4 of `wanda-arc`. Either refuse unseen refs or make the prompt insist on `search` first.
3. **Watch-order windows:** wrong direction (before/after) and not paging to the start.
4. **Conversations without tools:** 12 of 15 conversation runs used no tools. This is the history strategy the stage 3 notes flagged.
5. **Capability gaps:** "most movies by a director" and "actors with several characters" need a tool that counts across records.

**Repeatability:** a seed gives very nearly the same run on this Mac, but not an exact copy (seen in the smoke run). Compare rounds by pass rates over all 5 seeds, not by single runs.

---

## Stage 5: improvement rounds

Each round changes one thing, then runs the whole eval with seeds 1–5 (`make eval ARGS="--repeat 5"`). Plan: `docs/superpowers/plans/2026-12-03-mcu-guide-plan-5-improvement.md`.

- **Data:** `mcu_guide_stage5`, a copy of the baseline's `mcu_guide_stage4`. Every round runs on the baseline's chunking (chunks of up to 1,200 characters, from the lead and the story sections; `nomic-embed-text:v1.5`), unless its entry says otherwise.
- **Keep rule:** a change is kept when its round's target reaches the threshold the plan set in advance. Besides that:
  - overall pass may fall by at most N;
  - the owner questions' pass may fall by at most 2 of 25 runs;
  - runs with the names flag may rise by at most 5.

  Each round is compared with the current best, not with the baseline. Dropped rounds are listed too.
- **N, the noise margin,** is 4 points (round 0).
- **Scorer change (2026-12-03, agreed by the owner):** an answer that says the data has something "not explicitly provided" (or "not directly listed", "not specifically stated") now counts as saying the data doesn't have it. Before, an adverb between "not" and the verb hid it from the scorer. Every saved result was graded again with the change.
  - Only `eternals-budget` changed: +1 run in round 1, and +5 in each of rounds 2, 3 and 4. In the baseline and round 0 one run now counts as "not found" but still fails, because it also gives a remembered budget.
  - No keep-or-drop decision changed.
  - The table and the round entries below use the new grades.

### Rounds at a glance

Pass rates are per category over 5 seeds. Flags are counted in runs. The design examples are endgame-story-order / wanda-arc / loki-actor.

| round | change | kept | pass | lookup | multi_step | watch_order | plot | recast | not_in_data | no tools | names | sources | tools | design | owner | conv no tools | min |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| base | stage 4 baseline | – | 47% | 100% | 60% | 7% | 23% | 25% | 80% | 17 | 41 | 52 | 50 | 0/1/3 | 20% | 12/15 | 17.4 |
| 0 | none (the same agent again) | – | 47% | 100% | 60% | 7% | 26% | 25% | 80% | 17 | 42 | 52 | 50 | 0/2/3 | 20% | 12/15 | 17.8 |
| 1 | earlier turns as a digest in the system prompt | yes | 50% | 100% | 60% | 7% | 23% | 25% | 100% | 10 | 35 | 48 | 43 | 0/1/3 | 20% | 5/15 | 18.3 |
| 2 | refuse refs the model hasn't seen in this turn | yes | 53% | 100% | 60% | 7% | 34% | 25% | 100% | 10 | 31 | 33 | 48 | 0/0/3 | 20% | 5/15 | 19.2 |
| 3 | watch order: clearer after/before, paging hints | yes | 59% | 100% | 70% | 27% | 43% | 25% | 100% | 10 | 30 | 26 | 42 | 0/0/5 | 20% | 5/15 | 21.0 |
| 4 | plot search: at most 2 passages per article | no | 64% | 100% | 80% | 40% | 46% | 25% | 100% | 10 | 22 | 31 | 43 | 0/2/4 | 20% | 5/15 | 20.3 |
| 5 | chat model qwen3.5:9b (round 3's agent) | no (3.5× slower) | 67% | 100% | 73% | 60% | 49% | 40% | 95% | 11 | 13 | 15 | 25 | 0/1/5 | 24% | 2/15 | 74.0 |
| 6 | the prompt's rules rewritten (tool routing, grounding, MCU first) | no | 53% | 93% | 67% | 27% | 31% | 10% | 100% | 11 | 42 | 27 | 65 | 0/0/5 | 20% | 5/15 | 19.3 |
| 7 | plot search leaves out article introductions | no | 59% | 100% | 70% | 27% | 43% | 25% | 100% | 10 | 31 | 26 | 42 | 0/0/5 | 20% | 5/15 | 21.0 |
| 8 | a first answer without tools is sent back once to be checked | yes, then dropped (owner, after review) | 59% | 100% | 70% | 27% | 43% | 25% | 100% | 0 | 30 | 16 | 42 | 0/0/5 | 20% | 0/15 | 22.3 |
| review | PR #5 review: round 8 dropped, digest in the question, watch-order paging inside the asked range, echoed refs stay unseen | yes (the agent now) | 59% | 100% | 70% | 27% | 43% | 25% | 100% | 10 | 30 | 26 | 42 | 0/0/5 | 20% | 5/15 | 20.3 |

### Round 0: the same agent again (2026-12-03)

- **Setup:** the agent as merged (`main` at 1e8c7b7), qwen3:8b at its default temperature, on `mcu_guide_stage5`.
- **Result:** 64 of 135 runs passed, against the baseline's 63. One run changed: a `wanda-arc` run passed (2/5 instead of 1/5). One more run had the names flag. Every other question and flag is the same.
- **What it means:**
  - With the same seeds, an eval repeats almost exactly, so the noise margin N stays at the plan's floor of 4 points.
  - The floor is there for a bigger source of noise. Any change to the prompt or the tools sends the model down a different random path, much like new seeds. From the per-question pass rates, two evals on different seeds would differ by about 3 points (one standard deviation).
- **Hand checks:**
  - `holland-birthday` passed 5/5 without a tool call;
  - `conv-pepper` and `conv-hemsworth-age` have 2 passes each without one;
  - `first-after-endgame` had no passes to check.

### Round 1: earlier turns as a digest in the system prompt (2026-12-03): kept

- **Change:** the earlier questions and answers no longer go to the model as messages of their own. They go into the system prompt, under a heading that says to use them only to understand the new question and to look every fact up again. The model then sees one system message and the new question (`agent/prompt.py`, `agent/loop.py`).
- **Target:** conversation runs without a tool call, at most 6 of 15. **Result: 5/15** (was 12/15). Kept.
- **The rest, against round 0:**
  - Overall pass rose from 64 to 67 of 135.
  - Runs with the names flag fell from 42 to 35, and those with the sources flag from 52 to 48.
  - The owner questions held at 5/25.
  - not_in_data rose from 80% to 100% (`conv-hemsworth-age` 2/5 → 5/5, `eternals-budget` 4/5 → 5/5).
  - plot fell by one run (`tony-death` 3/5 → 2/5), within the noise.
- **The conversations:**
  - `conv-pepper` now calls get_appearances in every run, with no flags (5/5).
  - `conv-gamora` calls search_plots in every run, but the passages rarely hold the facts asked for (1/5), so it is now a retrieval failure, not a memory one.
  - `conv-hemsworth-age` passes 5/5, but still without a tool call: it says the data has no age without checking.
- **Time:** conversation runs now take 8.2 s on average (3.6 s before), mostly because they look things up. Other runs are unchanged (8.1 s).
  - **Corrected after the PR #5 review:** this entry first said that no slowdown shows. There was one, hidden inside that 8.2 s.
  - qwen3's template puts the tool list after the system prompt. So a system prompt that changes every turn makes Ollama read the tool list (about 730 tokens) again before every follow-up. Measured on the owner's Mac, that is 3.7–3.8 s per turn, against 0.3 s before.
  - The review moved the digest into the question's message (see "After the PR #5 review" below).
- **Hand checks:** `holland-birthday` and `conv-hemsworth-age` passed 5/5 each without a tool call. `first-after-endgame` had no passes to check.

### Round 2: refuse refs the model hasn't seen in this turn (2026-12-03): kept

- **Change:** before a tool runs, the loop checks every argument that is a ref. A ref is fine if it appeared in the question or in a tool result the model read in this turn, errors included. Any other ref gets the error "didn't come from a tool result for this question; find the ref with search first, or pass the exact name", and the tool doesn't run (`agent/loop.py`, `services/refs.py`).
- **Target:** runs with the sources flag, down by more than 5. **Result: 48 → 33.** Plot didn't fall, and no answer became incomplete. Kept.
- **What happened:**
  - 26 calls were refused, in `tony-death`, `bucky-winter-soldier`, `eternals-budget`, `conv-gamora` (5 each), `wanda-arc` (4) and `mcu-2021` (2).
  - Every refused call was followed by a `search`, as the error asks.
  - **Found later (final review):** the refusal names the guessed ref, and the check counted refusals as results the model had read. So the same guess would have run on a second try. No saved run since this round took that path (checked in every results file), so the numbers stand. The fix only counts results a tool gave.
  - `tony-death` went from 2/5 to 5/5 with no flags: its passages now come from the Endgame article.
  - `bucky-winter-soldier` went to 5/5, and `conv-gamora` to 2/5 (from 1/5).
  - Names flags fell from 35 to 31. Overall pass rose from 67 to 71. The owner questions held at 5/25.
- **`eternals-budget` now finds the right record:** the guessed ref is refused, then the run searches "Eternals" and reads its details. Every answer says the budget isn't in the data and adds the data's box office figure (5/5).
  - With the merged scorer this round showed 0/5, because the answers say "not explicitly provided". That miss led to the scorer change above.
- **`wanda-arc` went 1/5 → 0/5:** its runs now search plots without guessed refs, but the passages don't cover enough of her films (round 4 is about that).
- **Time:** 19.2 min. A refusal costs one more round: one model call plus a search.
- **Hand checks:** `holland-birthday` and `conv-hemsworth-age` passed 5/5 each without a tool call. `first-after-endgame` had no passes to check.

### Round 3: watch order with clearer after/before and paging hints (2026-12-03): kept

- **Change:** two changes to get_watch_order (`agent/tools.py`).
  - The after and before descriptions now say the list starts with the very next title, or ends with the title right before it.
  - A result that stops short of the full list now says how many titles are left on each side ("earlier" or "later") and gives the exact call that fetches them (`next_call`). The tool description says so too.
- **Target:** watch_order at least 4/15. **Result: 4/15** (was 1/15). Kept.
- **Where the gain came from:**
  - `first-after-endgame` went from 0/5 to 4/5, with no flags on the passing runs. Each passes the exact name, `after: "Avengers: Endgame"`, and reads the next title.
  - The paging hints did not help. 15 results carried a `next_call`, and the model followed none of them.
  - `mcu-2021` went from 1/5 to 0/5. Every run reads the first 30 titles in release order, which end before 2021, then names 2021 titles from memory (names flag 5/5).
- **The rest, against round 2:**
  - Overall pass rose from 71 to 80 of 135.
  - Runs with the sources flag fell from 33 to 26, and names flags from 31 to 30. The owner questions held at 5/25.
  - multi_step rose from 18 to 21 runs (`loki-actor` 3/5 → 5/5, `civil-war-homecoming` 0/5 → 1/5). plot rose from 12 to 15 (`conv-gamora` 2/5 → 5/5).
  - Those questions don't use get_watch_order. A changed tool description changes every prompt, which sends the model down new random paths (see round 0), so treat those gains as noise.
- **Time:** 21.0 min.
- **Hand checks:**
  - `holland-birthday` and `conv-hemsworth-age` passed 5/5 each without a tool call.
  - The four `first-after-endgame` passes name Spider-Man: Far From Home from the tool result.

### Round 4: plot search returns at most 2 passages per article (2026-12-03): dropped

- **Change:** search_plots returned at most 2 passages from one article, and up to 8 passages (2 per title) when the model named several titles (`services/plots.py`, `agent/tools.py`).
- **Target:** plot up by 3 runs or more. **Result: 15 → 16 of 35.** Dropped, and the code is back to round 3.
- **What the cap did:**
  - It worked as built. No result had more than 2 passages from one article (19 of 19 searches did in round 3), and a search returned passages from 1.9 articles on average (was 1.3).
  - `wanda-arc`, a design example, went from 0/5 to 2/5. Its searches name 3 to 8 of her titles, and now get passages from several of them.
  - Searches that name one title got 2 passages instead of 5, because one article can give only 2. `tony-death` went from 5/5 to 4/5.
  - `avengers-endings` got 8 passages per search, from all four films, but all of them introductions: each article's two closest chunks are its introduction. It stayed at 0/5.
- **The rest, against round 3:**
  - Overall pass rose from 80 to 86 of 135, and names flags fell from 30 to 22.
  - Most of the gain is in questions that don't search plots (`civil-war-homecoming` 1/5 → 5/5, `first-after-endgame` 4/5 → 5/5). A changed tool description reshuffles every answer (see round 0), so the plan's rule judges a round by its own target.
- **For later rounds:**
  - A cap that applies only when several articles compete would keep 5 passages for one title.
  - `avengers-endings` points at round 7 (leave introductions out of plot search). In round 3 its searches returned 15 introductions.
- **Time:** 20.3 min.

### Round 5: qwen3.5:9b in place of qwen3:8b (2026-12-03): not switched

- **Change:** the chat model only. Round 3's agent ran with `--model qwen3.5:9b` at its default temperature, with thinking off and a 12,288-token context. The owner approved this one candidate (not ministral-3:8b).
- **The build:** on this Mac, `ollama pull qwen3.5:9b` gives a 7.64 GB MLX build (nvfp4), not the 6.55 GB gguf one the registry lists. It ran 100% on the GPU.
- **Switch rule:** pass at least 5 points higher, names flags no higher, owner questions' pass not lower, and the full eval at most twice as long.
- **Result: not switched.** It passed every part but time: 74.0 min against 21.0, 3.5 times as long (about 31 s a question against 9). qwen3:8b stays the default, and the later rounds run on it.
- **Against round 3** (the same agent on qwen3:8b):
  - Overall pass rose from 80 to 90 of 135. The owner questions rose from 5/25 to 6/25.
  - Runs with the names flag fell from 30 to 13, sources flags from 26 to 15, and tools flags from 42 to 25. Only 11 calls were refused for unseen refs (32 before).
  - It follows the paging hints: 7 of 20 watch-order results with a `next_call` were followed (none on qwen3:8b). `mcu-2021` went from 0/5 to 5/5.
  - Other gains: `civil-war-homecoming` 1/5 → 5/5, `wolverine-movies` 0/5 → 2/5, `kang-last-movie` 0/5 → 2/5, and `wanda-arc` 0/5 → 1/5. continuity_recast rose from 25% to 40%.
  - Conversation runs without a tool call fell from 5/15 to 2/15.
- **Where it did worse:**
  - `idris-elba` fell from 5/5 to 2/5. In the failing runs the model made up an actor ref from the character's ref, and the loop refused it. It then wrote what it would do next instead of calling a tool, and the turn ended there.
  - `most-screen-time` fell from 5/5 to 4/5. Three of its passes came without a tool call.
- **What it would take:** the quality gain is the largest of any round so far. The time rule was set in advance because a chat answer that takes three times as long is a different product. Switching was put to the owner after stage 5: **they kept qwen3:8b (2026-12-04).**
- **Hand checks:**
  - Passes without a tool call: `holland-birthday` once, `conv-hemsworth-age` twice, `most-screen-time` three times.
  - The four `first-after-endgame` passes name Spider-Man: Far From Home from the tool result.

### Round 6: the prompt's rules rewritten (2026-12-03): dropped

- **Change:** the rules in the system prompt only (`agent/prompt.py`), on qwen3:8b:
  - a list of which tool holds which fact ("search finds names and their refs; it doesn't tell which titles someone is in");
  - every title, character, actor, date and number must come from a tool result for this question;
  - "start with the MCU, then cover the other continuities" in place of "prefer the MCU";
  - one line on watch-order paging (30 titles at a time; call again with `next_call`).
- **Target:** runs with the names flag down by a quarter (30 → 22 or fewer). **Result: 30 → 42.** Dropped, and the code is back to round 3.
- **The rest, against round 3:** overall pass fell from 80 to 71 of 135, more than N. Runs missing a tool the question needs rose from 42 to 65. The owner questions stayed at 5/25.
- **Why it did worse:**
  - The tool list steered plot questions about one film to `get_title`, whose line names the facts it holds. `tony-death` and `bucky-winter-soldier` called `search_plots` in 0 of 10 runs (10 of 10 in round 3), and answered from memory: names flags in 5/5 and 4/5. `bucky-winter-soldier` fell from 5/5 to 2/5.
  - `blade-mcu` fell from 5/5 to 2/5. In 4 runs the model answered from `search`'s labels and never read the title's record. 3 of them missed that the MCU film isn't out yet. "Cover the other continuities" may have helped this, since those answers list the Blade trilogy next to the MCU film.
  - The paging line didn't help: 0 of 13 paged watch-order results were followed (0 of 15 in round 3). `mcu-2021` rose from 0/5 to 1/5.
- **Run note:** the first eval of this round was stopped by the owner after about 20 of 135 runs and wrote no results. The numbers above are from a second, full eval.
- **Time:** 19.3 min.
- **Hand checks:**
  - `holland-birthday` and `conv-hemsworth-age` passed 5/5 each without a tool call.
  - The three `first-after-endgame` passes name Spider-Man: Far From Home as the first.

### Round 7: plot search leaves out article introductions (2026-12-03): dropped

- **Trigger:** in round 3 (the current best, since round 6 was dropped), 4 failing `avengers-endings` runs got 3 or 4 introductions among their 5 passages. The plan's trigger is 3 such runs.
- **Change:** `search_plots` (`services/plots.py`) searches only the story sections (Plot, Premise, Synopsis, Episodes), never an article's introduction. Nothing was re-chunked or re-embedded.
- **Target:** plot up by 3 runs or more. **Result: 15 → 15 of 35.** Dropped, and the code is back to round 3.
- **What it did:**
  - It worked as built: introductions in plot results fell from 25 to 0.
  - `avengers-endings` stayed at 0/5, but for a new reason. Its single search for the four films now returns plot passages, and in 4 of 5 runs they hold 3 of the 4 endings the question checks (in round 3, at most 2). The answers still used at most 2. The failure moved from retrieval to the answer.
  - Only three questions got different passages: `avengers-endings` (15 introductions in round 3), `tony-death` and `bucky-winter-soldier` (5 each). Every other answer was the same as in round 3, word for word, because fixed seeds repeat the same answer for the same prompt. `tony-death` and `bucky-winter-soldier` still passed 5/5; `bucky-winter-soldier` got one names flag.
- **For later:** this change is harmless, and it fixes what the model reads. One search for four films returns only 5 passages, though, so it could go together with round 4's per-title cap.
- **Time:** 21.0 min.
- **Hand checks:**
  - `holland-birthday` and `conv-hemsworth-age` passed 5/5 each without a tool call.
  - The four `first-after-endgame` passes name Spider-Man: Far From Home as the first.

### Round 8: a first answer without tools is sent back once to be checked (2026-12-03): kept, then dropped by the owner (2026-12-04)

- **Dropped after the PR #5 review:**
  - **What it bought:** it changed none of the 135 final answers (all are word for word round 3's). Its gains were flags on 10 runs that already passed, and the target moves almost by construction.
  - **What it cost:**
    - a hidden first reply, at worst up to the 1,024-token cap, which is about 45 s at qwen3:8b's 22.5 tokens a second on the owner's Mac;
    - an extra call on small talk;
    - no word-by-word text before a tool call;
    - nothing in the eval records when it fires.
  - The owner dropped it, and the code is back to round 3's loop. The entry below is kept as it was written.
- **Trigger:** 10 runs in round 3 answered without any tool call (the plan's trigger is 5).
- **Change:** in `run_turn` (`agent/loop.py`), the first reply of a turn waits until it is complete. If it calls no tool, it isn't shown: the loop adds it, then the user message "Check this with the tools before you answer.", and asks once more. Every later reply streams as before.
- **Target:** runs without tools down by half or more. **Result: 10 → 0.** Kept.
- **The rest, against round 3:**
  - Overall pass, names flags, tools flags and the owner questions are unchanged (80, 30, 42, 5/25). Sources flags fell from 26 to 16: the checked runs now cite what they looked up.
  - Every final answer is word for word the same as in round 3. In the 10 checked runs (`holland-birthday` and `conv-hemsworth-age`, 5 each), the model gave the same answer after the tools confirmed it, with `search` (and `get_appearances`) behind it.
- **The target is met almost by construction:** every first answer without tools is now sent back, so the "no tools" flag counts only runs where the model ignores the check. The evidence that the check helps is the sources flags (26 → 16) with the same final answers.
- **Cost:**
  - A first answer without tools is never shown: the user sees nothing while the model writes it, and then the second reply streams as usual. A long answer from memory can mean several seconds of silence.
  - A first reply that has text and tool calls doesn't stream live any more: its text appears in one go when the reply is complete.
  - Time: `holland-birthday` went from 0.9 to 3.8 s a run and `conv-hemsworth-age` from 1.8 to 8.9 s, about 50 s for the 10 runs. The full eval took 22.3 min (21.0 before); the rest is timing noise in runs whose answers didn't change.
  - Small talk ("thanks") costs at least one extra model call, and the check may push the model into a lookup it doesn't need.
- **Hand checks:**
  - No pass came without a tool call.
  - The four `first-after-endgame` passes name Spider-Man: Far From Home as the first.

### After the PR #5 review (2026-12-04)

- **Changes** (commit `62afd7d`), each test-first:
  - **Round 8 is dropped** (the owner's decision), so the loop is round 3's again.
  - **The digest moved** from the system prompt into the question's message. It comes after the digest heading and before "New question: …" (`agent/prompt.py` `question_message`). The system prompt and the tool list are now the same in every turn.
  - **Watch-order paging stays in range.** get_watch_order's paging hints count only titles inside after/before, and "later" keeps the before bound (`services/titles.py`, `agent/tools.py`). The tool's description is unchanged.
  - **Echoed refs stay unseen.** A ref in a call's own arguments doesn't become "seen" when the call's error quotes it back (`agent/loop.py`).
- **Result: 80 of 135, the same as rounds 3 and 8.**
  - Every category, flag, design example and owner question matches round 3, and no run's verdict or flags changed.
  - Conversation runs without tools: 5/15. Round 1's target (at most 6) still holds.
- **What moved:** 14 answers are worded differently, all with the same verdict.
  - `conv-pepper` and `conv-gamora`, 5 each: because the digest moved.
  - `endgame-story-order`, 4 of 5:
    - its last watch-order result no longer offers the titles after Endgame;
    - the calls are the same;
    - it still reads only the 30 titles just before Endgame (0/5).
  - The other 24 questions gave round 3's answers word for word. That includes `first-after-endgame`, whose results lost their "earlier" hint.
  - 32 runs had a ref refused, as in round 3, and the echo rule never fired.
- **Time:** 20.3 min (round 3: 21.0, round 8: 22.3).
  - Conversation runs average 9.0 s (10.0 s in round 3). In the eval they now share Ollama's cache with the question before them.
  - In the chat, a follow-up turn reads its prompt in 0.3–0.5 s instead of 3.7–3.8 s (three short turns, measured).
- **Hand checks:**
  - `holland-birthday` and `conv-hemsworth-age` passed 5/5 each without a tool call, as in round 3.
  - The four `first-after-endgame` passes are round 3's answers, which name Spider-Man: Far From Home as the first.
