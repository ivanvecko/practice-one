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
