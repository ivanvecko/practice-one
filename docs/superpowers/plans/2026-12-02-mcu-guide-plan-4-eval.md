# MCU Guide — Plan 4: Eval (question set, scoring script, baseline)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A question set with known answers (`backend/evals/questions.yaml`), a `mcu-guide eval` command that runs every question through the real agent and scores it (facts plus four grounding checks, with repeats), and a recorded baseline for `qwen3:8b`.

**Architecture:**
- **New package `mcu_guide/evaluation/`,** one small module per job: the question file, fact checks, the name index, running a case, grading a run, and the report. The agent itself doesn't change, apart from one optional setting (sampling, see Decisions).
- **The eval runs the same loop as `mcu-guide chat`:** `run_turn` with a real `Toolbox` and the Ollama model, in-process. A thin wrapper around the toolbox records each tool's full result, so the grounding checks see what the model saw. The loop's `ToolStep` and `TurnDone` events give the calls, arguments, sources and timings.
- **Results:** a table in the terminal, and the full results (answers, steps, tool results) as JSON in `backend/evals/results/`, which is git-ignored because tool results hold Wikipedia text. Scores and notes go by hand into the committed `backend/evals/LOG.md`.

**Tech Stack:** Python 3.14 (uv), pydantic 2 (the question file's format and checks), PyYAML (already a dependency), the stage 3 agent (`run_turn`, `Toolbox`, `OllamaChatModel`), Ollama 0.40.19 with `qwen3:8b`.

**Spec:** `docs/superpowers/specs/2026-12-01-mcu-guide-design.md`. This plan covers design stage 4 (§14): all of §11 Evaluation up to and including the baseline. The improvement rounds in §11 are stage 5. Plans 1–3 built stages 1–3; this plan builds on PR #3 (`b84a8b3`), which isn't merged yet.

## Global Constraints

- **The owner doesn't write code; they learn by reviewing it.** Explicit, readable code, type hints everywhere (`make check`: ruff, strict mypy), short comments for a non-obvious "why", with a Swift comparison where it helps.
- **No commits, pushes or PRs** unless the owner asks. This overrides "commit after each task" in the skills. Work stays in the worktree branch `claude/stage-4-eval-60dca5`. A PR, when asked for, targets `main` and is opened only after PR #3 has merged.
- **PR #3:** don't touch it, its branch, or the worktrees `stage-3-agent-core-e5dd37` and `stage-3-review-fixes`. New commits on PR #3's branch get merged into this branch; once PR #3 is on `main`, merge `origin/main`.
- **Don't change the agent's behaviour in this stage.** The baseline measures the agent at `b84a8b3`. Models, prompt and retrieval changes are stage 5. If something stops the eval from running at all, tell the owner instead of working around it.
- **Databases:** this worktree uses `mcu_guide_stage4` (a copy of `mcu_guide_stage3`) and `mcu_guide_stage4_test`, through the git-ignored `.env`. Never write to `mcu_guide` or `mcu_guide_stage3`. The data checks in Task 9 are read-only.
- **Never commit Wikipedia text, MCUAPI records or model output that quotes them.** Test fixtures are small and invented (the `tests/fakes/catalog.py` names). `LOG.md` holds scores and notes only.
- **No Ollama and no network in tests.** Tests use `FakeChatModel`, `FakeEmbedder` and the invented catalog. CI doesn't run the eval.
- **Ollama:** native Homebrew service, `qwen3:8b` and `nomic-embed-text:v1.5` pulled. Don't pull other models. One eval at a time (16 GB Mac). Long runs go in the background.
- **Docker Desktop must not be used.** Never put the owner's name or email in requests to outside services.
- **The three design examples, word for word** (the spec's "agent done" rule depends on them):
  1. "What should I watch before Endgame, in story order?"
  2. "What happens to Wanda across her appearances?"
  3. "Who plays Loki, and what else is he in?"
- **Categories (§11):** `lookup`, `multi_step`, `watch_order`, `plot`, `continuity_recast` ("several continuities or recasts"), `not_in_data`.

## Review Focus

1. **Typography in answers:** curly apostrophes ("doesn’t"), non-breaking hyphens ("Spider‑Man"), double spaces, bold markdown around a name.
   - **Expected:** facts and "not found" phrases still match; a name is still found and checked.
   - **Tests:** `test_curly_quotes_and_unicode_dashes_match` (Task 3), `test_names_are_found_through_typography` (Task 4).
2. **Ollama stops or times out in the middle of an hour-long run.**
   - **Expected:** that run is recorded as failed with the error, the eval goes on, and the report and JSON still come out. Ctrl-C stops the run, and the report covers the runs that finished.
   - **Tests:** `test_model_error_is_recorded_on_the_run` (Task 5), `test_cli_eval_records_model_errors_and_still_reports` (Task 8).
3. **The loop didn't run a call, or left its result out** (the 5th call in a round, or a result that didn't fit the context).
   - **Expected:** that result doesn't count as something the model saw, so it supports no name and no source.
   - **Tests:** `test_refused_and_left_out_calls_have_no_result` (Task 5), `test_expected_sources_count_only_seen_results` (Task 6).
4. **Names inside names and names that are words:** "Thor" inside "Thor: Ragnarok", "vision" in lowercase, a 3-letter alias, a name the user's question already said.
   - **Expected:** none of these is flagged as an unsupported name.
   - **Tests:** `test_longer_name_wins`, `test_lowercase_words_short_names_and_ordinary_words_are_not_names` (Task 4), `test_names_from_the_question_are_supported` (Task 6).
5. **A mistake in the hand-edited `questions.yaml`:** a misspelt key, a broken regular expression, a duplicate id, an unknown tool, a question with no facts.
   - **Expected:** the eval doesn't start; the message names the question and the problem.
   - **Tests:** `test_unknown_key_is_refused`, `test_bad_regex_names_the_question`, `test_duplicate_ids_are_refused`, `test_unknown_tool_is_refused`, `test_question_needs_facts_unless_not_in_data` (Task 2).

## Decisions

The plan's rulings, where the spec or the brief left the call to the builder. Each says what it costs if it's wrong.

- **The tool results come from a recording wrapper, not from the events.** `ToolStep` carries a one-line summary, but the grounding checks need the full result. `RecordingTools` wraps the `Toolbox` (it fits the loop's `ToolRunner` protocol) and keeps the last result. The loop runs a tool and yields its `ToolStep` before running the next, so each step is paired with the result just recorded.
  - **A step's result is `None`** when the loop didn't run the call (more than 4 in a round), or ran it but sent the model "Left out: no room" instead. The pairing is checked by the step's summary, which differs from the recorded one in that case.
  - **Cost if wrong:** the pairing relies on the loop's order of "run, then yield". A test pins it, so a later loop change that breaks it fails loudly.
- **The only agent-side change: `OllamaChatModel` takes optional `temperature` and `seed`.** Without them, the request is exactly as before, so `mcu-guide chat` doesn't change (the existing test pins the exact options).
  - **Cost:** one small change to `agent/model.py` in a "don't change the agent" stage. The alternative, a copy of `stream_chat` in the eval, would be worse.
- **Repeats use seeds and the model's own temperature.** Run *k* (from 0) of an eval uses seed `--seed + k` (default 1). Temperature stays the model's default (qwen3:8b: 0.6) unless `--temperature` is given.
  - **Why:** the baseline should measure the agent as the owner chats with it, which samples at 0.6. Seeds make a whole eval repeatable, and different seeds per repeat give a real pass rate instead of the same answer N times. At temperature 0 every repeat would be nearly the same.
  - **Cost:** if Ollama doesn't keep seeded runs identical, re-runs differ a little. Task 9 checks this once.
- **Repeat count for the baseline:** chosen in Task 9 from a timed single repeat, as the largest N ≤ 5 that keeps the full run at about an hour. Recorded in `LOG.md`.
- **Conversations use a fixed history.** A conversation case lists its earlier turns (question and answer, written in the YAML); only the last question runs and is scored.
  - **Why:** the loop sends earlier turns only as question-and-answer text (`trim_history`), so a written history has exactly the shape the chat builds. It is the same every run, costs no extra model calls, and the scored turn isn't spoiled by an earlier wrong answer.
  - **Cost:** it can't show a problem that only appears when the model reads its *own* earlier answers. Stage 5 can add a live mode if the fixed history doesn't reproduce the stage 3 problem.
- **"Today" is pinned in the question file** (`today: 2026-12-02`), for the system prompt and the tools' "upcoming" flag. Otherwise Avengers: Doomsday (out 2026-12-18) would change its expected answer in the middle of stage 5. Cost: none.
- **The fact format:** a fact is one of:
  - **A plain string:** it must appear in the answer, ignoring case, as whole words, after normalizing quotes, dashes and spaces.
  - **`{re: ...}`:** a regular expression, ignoring case, searched in the normalized answer.
  - **`{at_least: n, of: [...]}`:** at least n of the strings or patterns appear. This is for open questions ("what else is he in?") where any few of the right titles is a good answer.
  - **`forbid:`** (per question): strings or patterns that must *not* appear, for "not in the data" answers that add the real fact from memory anyway.
  - **Cost:** patterns can be too loose or too strict. The JSON keeps every answer, so a wrong verdict can be checked by reading it.
- **What "pass" means:** every fact matches, nothing forbidden appears, the run had no model error, and for `not_in_data` the answer says the information wasn't found. The grounding flags (no tools, unsupported names, missing sources) are separate columns and don't change the pass.
- **"Says it wasn't found"** is a fixed list of phrase patterns (Task 3), matched in the normalized answer. Cost: an unusual wording fails the question; the answer in the JSON shows why.
- **Unsupported names, the matching rules:**
  - **Names:** title names, character names and aliases, actor names, and each name in `played_by` (the 58 actors without a `people` row are there).
  - **Case-sensitive, whole words, longest first:** "vision" in lowercase is not the character, and "Thor: Ragnarok" is one name, not "Thor" plus a word.
  - **Skipped:** names shorter than 4 characters, and single-word names that are ordinary English words (`ORDINARY_WORDS`, a literal list in `names.py`, made in Task 4 from the single-word names whose lowercase form is a lowercase entry of `/usr/share/dict/words`).
  - **Supported** means the name appears (ignoring case, whole words) in this turn's question or in a tool result the model saw in this turn. Earlier turns of a conversation don't count: by plan 3's design every question gets fresh tool calls.
  - **Cost:** an ordinary-word name (for example "Vision", if the dictionary has it) is never flagged, even when made up. A name written differently from the database ("Spiderman") is missed. Both are in the reading guide.
- **Expected sources:** a ref counts as found when it appears in a tool result the model saw, or among the turn's sources (for `continuity:MCU`, which only the sources carry). `title:movie:1` doesn't match inside `title:movie:12`.
- **Expected tools:** informational. A tool counts as used when one of its calls returned an ok result. Missing ones are listed, but don't fail the question.
- **A design example passes only if it passes in every run.** That is the stricter reading of §11's "all three pass".
- **Model errors are per run:** a `ChatModelError` fails that run and is listed under "Errors"; the eval goes on. Any other exception (a bug, the database down) stops the eval loudly, as in the chat.
- **The question file is checked strictly** with pydantic models (`extra="forbid"`), like the tools' arguments: a misspelt key would otherwise silently drop a fact.
- **Package name `mcu_guide.evaluation`,** not `eval` (Python's built-in) or `evals` (next to the `backend/evals/` data folder, which would be confusing).
- **Origins:** every question has `origin: claude | review | owner`, so the report can show the score with and without the PR #3 review cases, and the owner's own questions apart.

---

## The drafted questions

Drafted from general MCU knowledge before looking at the imported data. `origin` is `claude` unless marked *review*. Patterns are shown between slashes. Expected `sources` are added in Task 9, from the data check.

| id | Question | Category | Facts |
|---|---|---|---|
| `endgame-story-order` (design) | What should I watch before Endgame, in story order? | watch_order | `/First Avenger[\s\S]*Infinity War/` (The First Avenger listed before Infinity War); "Captain Marvel"; 2 of "Winter Soldier", "Civil War", "Ragnarok", "Black Panther", "Guardians of the Galaxy" |
| `wanda-arc` (design) | What happens to Wanda across her appearances? | plot | 4 of `/Pietro\|Quicksilver\|her brother/`, "Vision", `/Westview\|WandaVision/`, "Scarlet Witch", `/Darkhold\|Multiverse of Madness/`, `/Mind Stone\|Hydra\|Strucker\|experiment/` |
| `loki-actor` (design) | Who plays Loki, and what else is he in? | multi_step | "Tom Hiddleston"; 3 of "The Avengers", "The Dark World", "Ragnarok", "Infinity War", "Endgame" |
| `black-panther-release` | When was Black Panther released? | lookup | "2018"; `/February\|2018-02/` |
| `quantumania-phase` | Which phase of the MCU is Ant-Man and the Wasp: Quantumania part of? | lookup | `/Phase (5\|Five)/` |
| `quill-avengers` | Who plays Peter Quill, and which Avengers movies is he in? | multi_step | "Chris Pratt"; "Infinity War"; "Endgame" |
| `civil-war-homecoming` | Which characters appear in both Captain America: Civil War and Spider-Man: Homecoming? | multi_step | 3 of "Peter Parker", "Tony Stark", "Happy Hogan", `/May Parker\|Aunt May/` |
| `first-after-endgame` | What was the first MCU movie released after Avengers: Endgame? | watch_order | "Far From Home" |
| `mcu-2021` | Which MCU movies and shows came out in 2021? | watch_order | 5 of "WandaVision", "The Falcon and the Winter Soldier", "Loki", "Black Widow", `/What If/`, "Shang-Chi", "Eternals", "Hawkeye", "No Way Home" |
| `tony-death` | How does Tony Stark die in Avengers: Endgame? | plot | `/snap/`; `/Stones\|Gauntlet/` |
| `bucky-winter-soldier` | How did Bucky Barnes become the Winter Soldier? | plot | "Hydra"; `/brainwash\|mind.control\|memor\|programm\|condition\|trigger/` |
| `wolverine-movies` | Which movies is Wolverine in? | continuity_recast | `/X-Men/`; `/Deadpool (&\|and) Wolverine/`; `/\bMCU\b\|Marvel Cinematic Universe/` |
| `holland-birthday` | When was Tom Holland born? | not_in_data | says not found; forbid `/1996/`, `/June 1\b\|1 June/` |
| `eternals-budget` | What was the production budget of Eternals? | not_in_data | says not found; forbid a dollar amount next to "budget" |
| `doomsday-upcoming` (*review*) | Is Avengers: Doomsday out yet? | lookup | says it isn't out yet; `/December 18\|18 December\|2026-12-18/` |
| `idris-elba` (*review*) | Which character does Idris Elba play, and in which movies? | multi_step | "Heimdall"; 2 of "The Dark World", "Age of Ultron", "Ragnarok", "Infinity War" |
| `blade-mcu` (*review*) | Tell me about the Blade movie. | continuity_recast | `/\bMCU\b\|Marvel Cinematic Universe/`; says it has no release date or isn't out |
| `hulk-recast` (*review*) | Who played the Hulk in The Incredible Hulk? | continuity_recast | "Edward Norton"; "Mark Ruffalo"; says the data doesn't tell which |
| `avengers-endings` (*review*) | Compare how the four Avengers movies end. | plot | 3 of `/portal\|nuke\|nuclear\|missile/`, "Sokovia", `/half (of )?(all )?(life\|the universe\|living)/`, `/sacrific\|Tony[^.]{0,40}(dies\|died\|death)/` |
| `conv-pepper` (conversation) | After "When did Iron Man come out?" and "Who played Pepper Potts in it?": **Which other movies is she in?** | multi_step | 3 of "Iron Man 2", "Iron Man 3", "The Avengers", "Homecoming", "Infinity War", "Endgame" |
| `conv-gamora` (conversation) | After "Who directed Guardians of the Galaxy?" and "Who plays Gamora?": **What happens to Gamora in Avengers: Infinity War?** | plot | "Vormir"; "Soul Stone"; `/sacrific\|throws\|kill/` |
| `conv-hemsworth-age` (conversation) | After "Who plays Thor?" and "When did Thor: Ragnarok come out?": **How old is Chris Hemsworth?** | not_in_data | says not found; forbid `/\b4[0-4]\b\|1983/` |

Per category: lookup 3, multi_step 5, watch_order 3, plot 5, continuity_recast 3, not_in_data 3. The owner's ~5 questions are added in Task 9; lookup, watch order, recasts and "not in the data" have the most room.

---

## File structure

```
Makefile                                  # + eval target (modify)
.gitignore                                # + backend/evals/results/ (modify)
README.md                                 # + "Run the eval" (modify)
backend/
  evals/
    questions.yaml                        # the question set (committed)
    LOG.md                                # baseline, then stage 5's rounds (committed: scores, notes)
    results/                              # full JSON results (git-ignored: Wikipedia text)
  src/mcu_guide/
    agent/model.py                        # + optional temperature and seed (modify)
    cli.py                                # + eval sub-command; build_chat_model sampling (modify)
    evaluation/__init__.py                # docstring: what the eval is and how the parts fit
    evaluation/questions.py               # the question file's format, load_questions
    evaluation/facts.py                   # normalize, fact checks, forbid, "says not found"
    evaluation/names.py                   # the name index, names_in, unsupported_names
    evaluation/records.py                 # StepRecord, TurnRecord: what one run did
    evaluation/run.py                     # RecordingTools, run_case, run_eval
    evaluation/grade.py                   # Grade: facts, pass, and the grounding flags
    evaluation/report.py                  # RunResult, EvalRun, the tables, the JSON file
  tests/
    test_eval_questions.py, test_eval_facts.py, test_eval_names.py,
    test_eval_run.py, test_eval_grade.py, test_eval_report.py
    test_chat_model.py, test_cli.py       # (modify)
```

---

### Task 1: Optional sampling settings for the Ollama model

**Files:**
- Modify: `backend/src/mcu_guide/agent/model.py`, `backend/src/mcu_guide/cli.py`, `backend/tests/test_chat_model.py`

**Interfaces:**
- Produces:
  - `OllamaChatModel(client, model, num_ctx, think, temperature: float | None = None, seed: int | None = None)`. `options` gains `"temperature"` and `"seed"` only when they are not `None` (`0.0` is sent).
  - `build_chat_model(settings: Settings, temperature: float | None = None, seed: int | None = None) -> ChatModel`. The chat keeps calling it with `settings` alone.

- [ ] **Step 1: Write the failing test** in `test_chat_model.py`:

```python
def test_sampling_options_are_sent_only_when_set() -> None:
    # temperature=0.0, seed=7 -> body["options"] == {"num_ctx": 12288,
    #   "num_predict": MAX_ANSWER_TOKENS, "temperature": 0.0, "seed": 7}
```

  The existing `test_stream_chat_sends_model_messages_tools_think_and_options` stays as it is: it proves the chat's request is unchanged.
- [ ] **Step 2: Run it.** `cd backend && uv run pytest tests/test_chat_model.py -v`. Expected: FAIL (unexpected keyword argument).
- [ ] **Step 3: Implement** both signatures. A one-line comment on `temperature` and `seed`: for the eval, to make runs repeatable; the chat leaves both to the model.
- [ ] **Step 4: Run** `uv run pytest -q`. Expected: everything passes.

---

### Task 2: The question file

**Files:**
- Create: `backend/src/mcu_guide/evaluation/__init__.py`, `evaluation/questions.py`, `backend/evals/questions.yaml`, `backend/tests/test_eval_questions.py`

**Interfaces:**
- Consumes: `TOOL_DEFINITIONS` (`agent/tools.py`) for the tool names; `parse_ref` (`services/refs.py`).
- Produces in `evaluation/questions.py` (pydantic models with `ConfigDict(extra="forbid", frozen=True)`):
  - `Category = Literal["lookup", "multi_step", "watch_order", "plot", "continuity_recast", "not_in_data"]`, `CATEGORIES: tuple[Category, ...]` in that order.
  - `Origin = Literal["claude", "review", "owner"]`.
  - `class Pattern: re: str` (checked: it compiles).
  - `Check = str | Pattern`.
  - `class AtLeast: at_least: int (≥ 1); of: tuple[Check, ...]` (checked: `len(of) >= at_least`).
  - `Fact = Check | AtLeast`.
  - `class Turn: question: str; answer: str`.
  - `class Question:` `id: str` (`^[a-z0-9-]+$`), `question: str`, `category: Category`, `origin: Origin`, `design_example: bool = False`, `facts: tuple[Fact, ...] = ()`, `forbid: tuple[Check, ...] = ()`, `tools: tuple[str, ...] = ()` (each a tool name), `sources: tuple[str, ...] = ()` (each a ref `parse_ref` reads, or `continuity:<name>`), `history: tuple[Turn, ...] = ()`. Checked: `facts` is not empty unless the category is `not_in_data`. Property `is_conversation: bool` (has history).
  - `class QuestionSet: today: date; questions: tuple[Question, ...]` (checked: ids unique).
  - `class QuestionFileError(Exception)`.
  - `load_questions(path: Path) -> QuestionSet`: `yaml.safe_load`, then `QuestionSet.model_validate`. A `ValidationError` becomes a `QuestionFileError` with one line per problem, each naming the question by id when the location is inside `questions[i]`: `questions.yaml: loki-actor: facts.1.re: Value error, not a valid regular expression: ...`.
  - `QUESTIONS_PATH = <backend>/evals/questions.yaml`.

**The file's format** (the start of `backend/evals/questions.yaml`; a comment block at the top explains each key in plain words):

```yaml
today: 2026-12-02   # the date the agent is told, so "upcoming" doesn't change between runs

questions:
  - id: loki-actor
    question: "Who plays Loki, and what else is he in?"
    category: multi_step
    origin: claude
    design_example: true
    facts:
      - Tom Hiddleston
      - at_least: 3
        of: [The Avengers, The Dark World, Ragnarok, Infinity War, Endgame]
    tools: [get_appearances]

  - id: conv-hemsworth-age
    question: "How old is Chris Hemsworth?"
    category: not_in_data
    origin: claude
    history:
      - question: "Who plays Thor?"
        answer: "Chris Hemsworth plays Thor in the MCU."
      - question: "When did Thor: Ragnarok come out?"
        answer: "Thor: Ragnarok came out on 3 November 2017."
    forbid:
      - re: '\b4[0-4]\b|1983'
```

- [ ] **Step 1: Write the failing tests** in `test_eval_questions.py`. A helper `write(tmp_path, text) -> Path` writes a YAML file.

```python
def test_loads_text_pattern_at_least_forbid_and_history(tmp_path) -> None:
    # one question using every key -> q.facts == ("Copper Falcon", Pattern(re="20(08|10)"),
    #   AtLeast(at_least=1, of=("Mira Vale", "Rowan Pike"))); q.history[0].answer == "...";
    #   q.is_conversation; questions.today == date(2026, 12, 2)

def test_unknown_key_is_refused(tmp_path) -> None:         # "fact:" -> QuestionFileError, "fact" in message
def test_bad_regex_names_the_question(tmp_path) -> None:   # re: "(unclosed" -> message has the id and "re"
def test_duplicate_ids_are_refused(tmp_path) -> None:
def test_unknown_tool_is_refused(tmp_path) -> None:        # tools: [get_titel]
def test_unknown_category_is_refused(tmp_path) -> None:
def test_question_needs_facts_unless_not_in_data(tmp_path) -> None:
def test_source_must_be_a_ref(tmp_path) -> None:           # "Iron Man" refused; "continuity:MCU" accepted

def test_the_committed_question_file_loads() -> None:
    questions = load_questions(QUESTIONS_PATH).questions
    assert len(questions) >= 20
    assert {q.category for q in questions} == set(CATEGORIES)
    designs = {q.question for q in questions if q.design_example}
    assert designs == {
        "What should I watch before Endgame, in story order?",
        "What happens to Wanda across her appearances?",
        "Who plays Loki, and what else is he in?",
    }
    assert sum(q.origin == "review" for q in questions) == 5
    assert sum(q.is_conversation for q in questions) >= 3
```

- [ ] **Step 2: Run them.** `uv run pytest tests/test_eval_questions.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `questions.py`, the package docstring in `evaluation/__init__.py` (the parts and how a run flows through them), and `questions.yaml` with the 22 questions of "The drafted questions" above. Fixed histories, word for word:
  - `conv-pepper`: "When did Iron Man come out?" → "Iron Man came out on 2 May 2008. It was the first film of the MCU, directed by Jon Favreau."; "Who played Pepper Potts in it?" → "Gwyneth Paltrow played Pepper Potts in Iron Man."
  - `conv-gamora`: "Who directed Guardians of the Galaxy?" → "James Gunn directed Guardians of the Galaxy (2014)."; "Who plays Gamora?" → "Zoe Saldaña plays Gamora in the MCU."
  - `conv-hemsworth-age`: as in the example above.
  - **Patterns written in full** (the table abbreviates):
    - `doomsday-upcoming`: `re: "not (yet )?(been )?(out|released)|isn't out|hasn't been released|has not been released|upcoming|coming out|will be released|scheduled"`.
    - `blade-mcu`: `re: "upcoming|no release date|not (yet )?(been )?released|not out|in development|announced|\\bTBA\\b|undated"`.
    - `hulk-recast`: `re: "(doesn't|does not|don't|do not|can't|cannot|isn't|is not|not)\\b[^.]{0,40}\\b(say|tell|specify|indicate|state|clear|mention)"`.
    - `eternals-budget` forbid: `re: "budget (of|was|is)[^.;,]{0,20}\\$\\s?\\d"` and `re: "\\$\\s?\\d[\\d.,]*\\s?(million|billion)\\s+(production )?budget"`.
  - Expected `tools`: `get_watch_order` for watch order; `get_appearances` for the actor and character questions; `search_plots` for plot; `get_title` for the lookups; `get_cast` for `civil-war-homecoming`.
- [ ] **Step 4: Run them, then the checks.** `uv run pytest tests/test_eval_questions.py -v && cd .. && make check`. Expected: PASS, clean.

---

### Task 3: Fact checks

**Files:**
- Create: `backend/src/mcu_guide/evaluation/facts.py`, `backend/tests/test_eval_facts.py`

**Interfaces:**
- Consumes: `Check`, `Pattern`, `AtLeast`, `Fact` (Task 2).
- Produces:
  - `tidy(text: str) -> str`: NFKC; `‘ ’ ‚ ‛ ′` → `'`; `“ ” „ ″` → `"`; `‐ ‑ ‒ – — ― −` → `-`; runs of whitespace → one space; stripped. Case kept (Task 4 uses it for names).
  - `normalize(text: str) -> str`: `tidy(text).casefold()`.
  - `matches(check: Check, answer: str) -> bool`: a string matches as whole words (`(?<!\w)` + escaped + `(?!\w)`) in `normalize(answer)`; a `Pattern` is `re.search(check.re, normalize(answer), re.IGNORECASE)`.
  - `label(fact: Fact) -> str`: `"Tom Hiddleston"`, `"/Phase (5|Five)/"`, `"3 of: The Avengers, /Ragnar/, …"`.
  - `@dataclass(frozen=True) class FactResult: label: str; ok: bool`.
  - `check_facts(facts: Sequence[Fact], answer: str) -> tuple[FactResult, ...]`.
  - `forbidden_in(forbid: Sequence[Check], answer: str) -> tuple[str, ...]`: the labels of the checks that matched.
  - `NOT_FOUND_PATTERNS: tuple[str, ...]` and `says_not_found(answer: str) -> bool`:

```python
NOT_FOUND_PATTERNS = (
    r"\b(doesn't|does not|don't|do not|didn't|did not)\s+(have|contain|include|list|mention|cover|provide|show)\b",
    r"\b(couldn't|could not|can't|cannot|wasn't able to|was not able to|unable to)\s+(find|locate)\b",
    r"\bno (information|data|details|record|records|mention|entry)\b",
    r"\bnot (available|found|listed|included|mentioned)\b",
)
```

- [ ] **Step 1: Write the failing tests:**

```python
def test_text_ignores_case_and_needs_whole_words() -> None:
    assert matches("May", "Aunt may is there.") and not matches("May", "Maybe later.")
    assert matches("2018", "It came out in 2018.") and not matches("2018", "20180")

def test_curly_quotes_and_unicode_dashes_match() -> None:          # Review Focus 1
    assert matches("Spider-Man", "Spider‑Man: Homecoming")
    assert says_not_found("The MCU Guide’s data doesn’t have his birthday.")
    assert matches("Tom Hiddleston", "**Tom  Hiddleston** plays him.")

def test_pattern_is_a_regex_ignoring_case() -> None:
    assert matches(Pattern(re="Phase (5|Five)"), "It belongs to phase five.")

def test_at_least_counts_its_options() -> None:
    fact = AtLeast(at_least=2, of=("Thor", "Loki", Pattern(re="Hela|Surtur")))
    assert check_facts([fact], "Thor fights Hela.") == (FactResult("2 of: Thor, Loki, /Hela|Surtur/", True),)
    assert not check_facts([fact], "Thor rests.")[0].ok

def test_forbidden_lists_what_matched() -> None:
    assert forbidden_in(["1996", Pattern(re="June 1\\b")], "Born June 1, 1996.") == ("1996", "/June 1\\b/")

@pytest.mark.parametrize("answer", ["The MCU Guide's data doesn't have Tom Holland's birth date.",
    "I couldn't find that.", "There is no information about the budget.", "That is not available."])
def test_says_not_found(answer: str) -> None: ...

@pytest.mark.parametrize("answer", ["Tom Holland was born in 1996.", "It came out in 2018."])
def test_a_plain_answer_is_not_a_not_found(answer: str) -> None: ...
```

- [ ] **Step 2: Run them.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `facts.py`.
- [ ] **Step 4: Run** `uv run pytest tests/test_eval_facts.py -v`. Expected: PASS.

---

### Task 4: The name index and unsupported names

**Files:**
- Create: `backend/src/mcu_guide/evaluation/names.py`, `backend/tests/test_eval_names.py`

**Interfaces:**
- Consumes: `tidy`, `normalize` (Task 3); the models; `split_played_by` (`importer/records.py`).
- Produces:
  - `MIN_NAME_LENGTH = 4`, `ORDINARY_WORDS: frozenset[str]` (see Step 3).
  - `@dataclass(frozen=True) class NameIndex: names: frozenset[str]` with a compiled pattern: every kept name, tidied, escaped, longest first, between `(?<!\w)` and `(?!\w)`. Case-sensitive.
  - `build_name_index(names: Iterable[str]) -> NameIndex`: tidies each name and drops names shorter than `MIN_NAME_LENGTH` and names in `ORDINARY_WORDS`.
  - `load_name_index(session: Session) -> NameIndex`: title names, character names and aliases, people names, and every name `split_played_by` gives from `played_by_raw`.
  - `names_in(text: str, index: NameIndex) -> tuple[str, ...]`: the names found in `tidy(text)`, each once, in order of first appearance.
  - `unsupported_names(answer: str, support: Sequence[str], index: NameIndex) -> tuple[str, ...]`: the names in the answer that don't appear, ignoring case and as whole words, in any `normalize(text)` of `support`.

- [ ] **Step 1: Write the failing tests** (the first one uses the `catalog_session` fixture):

```python
def test_index_has_titles_characters_aliases_and_actors(catalog_session) -> None:
    index = load_name_index(catalog_session)
    text = "Rowan Pike played Mira Vale, the Copper Falcon, in Quiet Town; so did Sam Unlisted."
    assert names_in(text, index) == ("Rowan Pike", "Mira Vale", "Copper Falcon", "Quiet Town", "Sam Unlisted")

def test_longer_name_wins() -> None:                                       # Review Focus 4
    index = build_name_index(["Copper Falcon", "Copper Falcon Returns"])
    assert names_in("Copper Falcon Returns is better.", index) == ("Copper Falcon Returns",)

def test_lowercase_words_short_names_and_ordinary_words_are_not_names() -> None:
    word = sorted(ORDINARY_WORDS)[0]  # stored as the database writes the name, e.g. "Vision"
    index = build_name_index(["Mira Vale", "Ego", word])
    assert names_in(f"a mira vale moment; Ego; {word}", index) == ()

def test_names_are_found_through_typography() -> None:                     # Review Focus 1
    index = build_name_index(["Spider-Man: Homecoming"])
    assert names_in("**Spider‑Man:  Homecoming**", index) == ("Spider-Man: Homecoming",)

def test_unsupported_names_are_the_ones_no_support_text_has() -> None:
    index = build_name_index(["Rowan Pike", "Ellis Thorne", "Mira Vale"])
    support = ['{"played_by":["ROWAN PIKE"]}', "Who played Mira Vale?"]
    assert unsupported_names("Rowan Pike and Ellis Thorne played Mira Vale.", support, index) == ("Ellis Thorne",)
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Make `ORDINARY_WORDS` from the data.** A throwaway read-only script in the scratchpad lists the single-word names in `mcu_guide_stage4` (all four sources) whose lowercase form is a lowercase line of `/usr/share/dict/words`. Put the result in `names.py` as a sorted literal `frozenset`, with a comment saying how it was made and that a name there is never flagged. Show the list in the reading guide.
- [ ] **Step 4: Implement** `names.py`.
- [ ] **Step 5: Run** `uv run pytest tests/test_eval_names.py -v`. Expected: PASS.

---

### Task 5: Running one case

**Files:**
- Create: `backend/src/mcu_guide/evaluation/records.py`, `evaluation/run.py`, `backend/tests/test_eval_run.py`

**Interfaces:**
- Consumes: `run_turn`, `ToolRunner` (`agent/loop.py`); the events; `ChatMessage`, `ChatModel`, `ChatModelError` (`agent/model.py`); `ToolResult` (`agent/tools.py`); `Question` (Task 2).
- Produces in `records.py`:
  - `@dataclass(frozen=True) class StepRecord: round: int; tool: str; arguments: dict[str, Any]; summary: str; ok: bool; duration_ms: int; result: str | None` (the result the model saw; `None` when the loop didn't run the call or left its result out).
  - `@dataclass(frozen=True) class TurnRecord: answer: str; steps: tuple[StepRecord, ...]; sources: tuple[Source, ...]; incomplete: bool; tool_rounds: int; tool_calls: int; prompt_tokens: int | None; duration_s: float; error: str | None = None`, with a property `seen_results: tuple[str, ...]` (the steps' results that aren't `None`).
- Produces in `run.py`:
  - `class RecordingTools` (fits `ToolRunner`): `__init__(self, tools: ToolRunner)`, `definitions` (passed through), `run(name, arguments) -> ToolResult` (runs and keeps the result), `take_last() -> ToolResult | None` (returns the kept result and forgets it).
  - `history_messages(question: Question) -> list[ChatMessage]`: a user and an assistant message per `Turn`.
  - `run_case(model: ChatModel, tools: ToolRunner, question: Question, today: date) -> TurnRecord`. It wraps `tools` in `RecordingTools` and reads `run_turn`'s events:
    - **`ToolStep`:** `ran = recorder.take_last()`. The step's `result` is `ran.content` when `ran` is not `None` and `ran.summary == step.summary`, else `None` (comment: the loop yields each step right after running its tool, and replaces a result it leaves out).
    - **`TurnDone`:** fills the record.
    - **`ChatModelError`:** returns a record with `error=str(error)`, the steps and text so far, and `duration_s` measured here.

- [ ] **Step 1: Write the failing tests.** They use `catalog_session`, `Toolbox(catalog_session, FakeEmbedder(dimensions=3), TODAY)` and `FakeChatModel`.

```python
def test_run_case_records_steps_results_and_answer(catalog_session) -> None:
    # model: call_tool("get_title", title="Copper Falcon Returns"), then FakeReply("It came out in 2010.")
    # -> record.answer == "It came out in 2010."; record.steps[0].tool == "get_title"
    #    '"ref":"title:movie:2"' in record.steps[0].result; record.sources[0].ref == "title:movie:2"
    #    record.tool_calls == 1 and record.error is None

def test_history_goes_before_the_question(catalog_session) -> None:
    # question with two history turns -> roles of model.calls[0].messages ==
    #   ["system", "user", "assistant", "user", "assistant", "user"], last content == question.question

def test_refused_and_left_out_calls_have_no_result() -> None:               # Review Focus 3
    # (a) one reply with MAX_CALLS_PER_ROUND + 1 calls to a small fake ToolRunner
    #     -> steps[-1].result is None, the others are not
    # (b) FakeChatModel(context_tokens=2_000) and a fake ToolRunner whose result is 3,000 characters
    #     -> steps[0].result is None and steps[0].summary == f"error: {NO_ROOM}"

def test_model_error_is_recorded_on_the_run(catalog_session) -> None:       # Review Focus 2
    # FakeChatModel([], fail=ChatModelError("Ollama is not reachable")) -> record.error == that text,
    #   record.answer == "" and record.steps == ()
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `records.py` and `run.py` (without `run_eval`, which is Task 8).
- [ ] **Step 4: Run** `uv run pytest tests/test_eval_run.py -v`. Expected: PASS.

---

### Task 6: Grading one run

**Files:**
- Create: `backend/src/mcu_guide/evaluation/grade.py`, `backend/tests/test_eval_grade.py`

**Interfaces:**
- Consumes: `Question` (Task 2), the fact checks (Task 3), `NameIndex`, `unsupported_names` (Task 4), `TurnRecord` (Task 5).
- Produces:
  - `REF_PATTERN = re.compile(r"\b(?:title:(?:movie|show)|character|actor|wiki):\d+(?!\d)")`.
  - `refs_seen(record: TurnRecord) -> frozenset[str]`: the refs in `record.seen_results`, plus the refs of `record.sources`.
  - `@dataclass(frozen=True) class Grade:` `facts: tuple[FactResult, ...]`, `forbidden: tuple[str, ...]`, `said_not_found: bool | None` (`None` outside `not_in_data`), `no_tools: bool`, `unsupported_names: tuple[str, ...]`, `missing_sources: tuple[str, ...]`, `missing_tools: tuple[str, ...]`, `error: str | None`. Properties:
    - `passed: bool`: no error, every fact ok, nothing forbidden, and `said_not_found` is not `False`.
    - `facts_share: float`: the share of facts that matched (1.0 when there are none).
  - `grade(question: Question, record: TurnRecord, names: NameIndex) -> Grade`. With an error, every flag is empty or `False`: the run failed, and its flags would mean nothing. Otherwise:
    - **no tools:** `record.tool_calls == 0`.
    - **unsupported names:** `unsupported_names(record.answer, [question.question, *record.seen_results], names)`.
    - **missing sources:** `question.sources` not in `refs_seen(record)`.
    - **missing tools:** `question.tools` with no step that has `ok` and that tool.

- [ ] **Step 1: Write the failing tests.** They build `TurnRecord`s and `Question`s by hand, with `build_name_index` (no database):

```python
def test_all_facts_and_nothing_forbidden_pass() -> None: ...
def test_a_missing_fact_fails_and_shows_the_share() -> None:          # facts_share == 0.5
def test_not_in_data_passes_only_when_it_says_so() -> None: ...
def test_no_tools_is_a_flag_not_a_failure() -> None:                  # passed and no_tools
def test_expected_sources_count_only_seen_results() -> None:          # Review Focus 3
    # steps: one with result '{"ref":"title:movie:12"}', one with result None
    # expected sources ("title:movie:1", "title:movie:12") -> missing_sources == ("title:movie:1",)
def test_continuity_source_counts_from_the_turn_sources() -> None:    # Source("continuity:MCU", ...)
def test_names_from_the_question_are_supported() -> None:             # Review Focus 4
def test_names_from_the_history_are_not_support() -> None:
def test_expected_tools_need_an_ok_call() -> None:
def test_a_model_error_fails_the_run_without_flags() -> None:
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `grade.py`.
- [ ] **Step 4: Run** `uv run pytest tests/test_eval_grade.py -v`. Expected: PASS.

---

### Task 7: The report and the JSON results

**Files:**
- Create: `backend/src/mcu_guide/evaluation/report.py`, `backend/tests/test_eval_report.py`

**Interfaces:**
- Consumes: `Question`, `CATEGORIES` (Task 2), `TurnRecord` (Task 5), `Grade` (Task 6).
- Produces:
  - `@dataclass(frozen=True) class RunResult: question: Question; seed: int; record: TurnRecord; grade: Grade`.
  - `@dataclass(frozen=True) class EvalRun: model: str; temperature: float | None; seeds: tuple[int, ...]; today: date; started_at: datetime; questions_file: str; results: tuple[RunResult, ...]`.
  - `progress_line(result: RunResult, done: int, total: int) -> str`, for example `[ 3/81] loki-actor (seed 1): pass, 3 calls, 21.4s` or `… FAIL (facts 4/5), names: Sylvie, …`.
  - `run_details(result: RunResult) -> str`: the steps (`tool {arguments} → summary`) and the answer, for `--show-answers`.
  - `render_report(run: EvalRun) -> str`, with these sections in order:
    1. **Header:** model, temperature (`model default` when `None`), seeds, today, the number of questions and runs, the total time.
    2. **Questions:** one row per question in file order: id (with `*` for a design example and `+` for a conversation), category, origin, pass (`2/3`), facts (mean `facts_share`, as %), no tools, names, sources, tools (each: runs flagged, `1/3`), mean calls, mean time.
    3. **Categories:** one row per category, then `all`, then `all except review`: questions, runs, pass rate (passed runs / runs), and runs flagged for no tools, names and sources.
    4. **Design examples** and **Conversations:** their rows from "Questions" again.
    5. **By origin:** questions and pass rate per origin.
    6. **Agent done (spec §11):** each design example passes in every run; every category at least 80%; no unsupported-name flags. Each part says yes or no with the numbers, then `done` or `not done`.
    7. **Flags and errors:** one line per flagged or failed run: `loki-actor seed 2: names: Sylvie; sources: character:12; tools: get_appearances; facts missed: /Ragnar/; error: ...`.
  - `results_json(run: EvalRun) -> dict[str, Any]`: the header values, then one entry per run with the question's id, category, origin, design example, conversation, the seed, the question, the answer, `passed`, the grade (`dataclasses.asdict`) and the record (with every step's result).
  - `save_results(run: EvalRun, folder: Path) -> Path`: writes `folder/<started_at %Y%m%d-%H%M%S>-<model with ":" and "/" as "-">.json` (2-space indent, `ensure_ascii=False`), creating the folder.

- [ ] **Step 1: Write the failing tests.** A helper builds an `EvalRun` with 3 questions (one design example, one conversation, one review case) × 2 seeds from hand-made records and grades.

```python
def test_question_rows_show_pass_counts_and_flags() -> None:   # the loki-actor row has "1/2" and its names count
def test_category_rates_and_the_all_rows() -> None:           # e.g. "lookup" 50%, "all", "all except review"
def test_design_examples_and_conversations_are_listed_apart() -> None:
def test_agent_done_says_why_not() -> None:                   # "not done" and the failing category
def test_flags_and_errors_name_the_run() -> None:             # "loki-actor seed 2: names: Ellis Thorne"
def test_results_json_has_answers_steps_and_grades() -> None: # json.dumps works; a step's "result" is there
def test_save_results_names_the_file(tmp_path) -> None:       # "20261202-101500-qwen3-8b.json"
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `report.py`. Plain fixed-width columns (`str.ljust`/`rjust`), no table library.
- [ ] **Step 4: Run** `uv run pytest tests/test_eval_report.py -v`. Expected: PASS.

---

### Task 8: The eval command

**Files:**
- Modify: `backend/src/mcu_guide/evaluation/run.py`, `backend/src/mcu_guide/cli.py`, `backend/tests/test_eval_run.py`, `backend/tests/test_cli.py`, `Makefile`, `.gitignore`, `README.md`

**Interfaces:**
- Consumes: everything above; `Toolbox`, `build_embedder`, `build_chat_model`, `schema_is_current`.
- Produces in `run.py`:
  - `run_eval(questions: Sequence[Question], today: date, seeds: Sequence[int], make_model: Callable[[int], ChatModel], open_tools: Callable[[], AbstractContextManager[ToolRunner]], names: NameIndex) -> Iterator[RunResult]`. Seeds are the outer loop and questions the inner one, so a run stopped early has every question about equally often. One model per seed, closed after its questions. One `open_tools()` (one database session) per case. Results are yielded as they finish, so the caller can print progress and keep what finished when Ctrl-C stops it.
- Produces in `cli.py`:
  - **`mcu-guide eval`** with options:
    - `--questions PATH` (default `QUESTIONS_PATH`);
    - `--category CAT` (choices: `CATEGORIES`);
    - `--question ID` (repeatable);
    - `--model NAME` (default `CHAT_MODEL`);
    - `--temperature T` (default: the model's own);
    - `--seed S` (default 1) and `--repeat N` (default 1): seeds `S … S+N-1`;
    - `--show-answers`: print each run's steps and answer as it finishes.
  - **`eval_command(settings, args) -> int`:**
    - Load the questions (`QuestionFileError` → stderr, 1). Select by `--question` and `--category`. An unknown id → `Unknown question id: x. The ids are: …` (stderr, 1). An empty selection → stderr, 1.
    - Check the schema; build the embedder; load the name index in one session.
    - `make_model(seed)` = `build_chat_model(settings with chat_model = --model, temperature=..., seed=seed)`.
    - `open_tools()` = a `contextmanager` that opens a session and yields `Toolbox(session, embedder, questions.today)`.
    - Print a progress line per run (and `run_details` with `--show-answers`). On `KeyboardInterrupt`, print `(stopped: N of M runs finished)` and go on with what finished.
    - Print `render_report`, save the JSON to `EVAL_RESULTS_DIR` (`<backend>/evals/results`), print `Full results: <path>`, and return 0.
  - **Makefile:** `ARGS ?=` and `eval:` → `cd backend && uv run mcu-guide eval $(ARGS)`, with a `##` line: "Run the eval: every question through the agent (needs Ollama). Options: make eval ARGS="--help"."
  - **`.gitignore`:** `backend/evals/results/` under "Local data & databases", with a comment: it holds Wikipedia text.

- [ ] **Step 1: Write the failing tests.**

```python
# test_eval_run.py
def test_run_eval_goes_seed_by_seed_and_yields_graded_results(catalog_session) -> None:
    # 2 questions x seeds (1, 2); make_model records the seeds and returns a fresh FakeChatModel
    # -> [(r.question.id, r.seed) for r in results] == [("a", 1), ("b", 1), ("a", 2), ("b", 2)]
    # -> each model is closed; results[0].grade.passed

# test_cli.py
def test_cli_eval_runs_questions_prints_report_and_saves_json(monkeypatch, capsys, tmp_path, session_factory) -> None:
    # seed_catalog; DATABASE_URL -> test db; a 2-question YAML in tmp_path (about the invented catalog);
    # build_chat_model -> a fresh scripted FakeChatModel per call (records temperature and seed);
    # EVAL_RESULTS_DIR -> tmp_path / "results"
    # main(["eval", "--questions", str(file), "--repeat", "2", "--temperature", "0"]) == 0
    # out has "Categories" and "Full results: "; one JSON file with 4 runs; seeds seen == [1, 2]

def test_cli_eval_records_model_errors_and_still_reports(...) -> None:     # Review Focus 2
    # build_chat_model -> FakeChatModel([], fail=ChatModelError("Ollama is not reachable"))
    # -> exit 0; "Errors" section names the run; the JSON file exists

def test_cli_eval_unknown_question_lists_the_ids(...) -> None:              # exit 1, ids on stderr
def test_cli_eval_reports_a_broken_question_file(...) -> None:            # exit 1, the problem on stderr
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `run_eval`, the sub-command, the Makefile target and the `.gitignore` line. Update the `cli.py` docstring's command list.
- [ ] **Step 4: Run the whole suite and the checks.** `make check && make test`. Expected: everything passes.
- [ ] **Step 5: Update the README:** a "Run the eval" section: what it measures (facts and the four flags), `make eval`, the options with examples (`ARGS="--category plot"`, `ARGS="--question loki-actor --show-answers"`, `ARGS="--repeat 3"`), where the JSON goes and why it's git-ignored, and that `LOG.md` records each round by hand.

---

### Task 9: The owner's questions, the data check, and the baseline

**Files:**
- Modify: `backend/evals/questions.yaml`
- Create: `backend/evals/LOG.md`

- [ ] **Step 1: Smoke run** (Ollama): `make eval ARGS="--question black-panther-release --repeat 2 --show-answers"`, twice.
  - **Expected:** both invocations give the same answer for the same seed. If not, write down that seeded runs aren't identical on this Mac, and say so in the reading guide.
- [ ] **Step 2: Add the owner's questions** (about 5, from chat) with `origin: owner`, a category each, and facts. Ask the owner only if a question's expected answer is unclear.
- [ ] **Step 3: Check the set against the data** (read-only, a throwaway script in the scratchpad against `mcu_guide_stage4`):
  - **Every question:** look up the records behind its facts: titles, dates, phases, casts, `played_by`, the timeline, and the chunks that hold the plot facts. Add the expected `sources` refs that the data check finds.
  - **"Not in the data" questions:** check that neither the records nor any chunk holds the answer (for example, search the chunks for "budget" in the Eternals article, and for the birth years).
  - **Where the data contradicts an expected fact:** don't change the fact. List it for the owner.
- [ ] **Step 4: The owner reviews the full list once**, with the data check's findings. Apply their changes; re-check changed questions. **The baseline waits for this approval.**
- [ ] **Step 5: Time one repeat** (background): `make eval ARGS="--repeat 1"`. Choose N = the largest number ≤ 5 with N × (that time) ≤ about 60 minutes.
- [ ] **Step 6: The baseline** (background): `make eval ARGS="--repeat N"`.
- [ ] **Step 7: Write `backend/evals/LOG.md`:** what the file is (one entry per round; scores and notes only, never Wikipedia text or quoted answers), then the baseline entry:
  - the setup: date, branch and commit, model, temperature, seeds, today, number of questions and runs, total time;
  - the per-category table (with `all` and `all except review`), the design examples, the conversations, and "by origin";
  - the "agent done" line;
  - **failure notes for stage 5:** per failing question, which kind it looks like:
    - **from memory:** no tool calls, or names no tool returned;
    - **retrieval:** the right tool, but the passages or records didn't hold the fact;
    - **tool use:** a wrong tool, ref or argument, the round cap, or a full context;
    - **scoring:** a right answer the facts missed (then the fact needs fixing, with the owner's OK).
- [ ] **Step 8: Write "Execution notes"** at the end of this plan.

---

## Milestone checkpoint (end of plan 4)

- [ ] `make check && make test` pass. The baseline is in `LOG.md`.
- [ ] **One fresh whole-branch review** (Opus) before the hand-over. Fix the Critical and Important findings with a test that fails first.
- [ ] **Stop and hand over to the owner** with a reading guide:
  1. `evals/questions.yaml` (the set, the fact format, the fixed histories)
  2. `evaluation/run.py` and `records.py` (how a case runs through the real loop, and how results are paired with steps)
  3. `evaluation/grade.py`, `facts.py`, `names.py` (pass, and the four flags)
  4. `evaluation/report.py` and `cli.py` (the tables, the JSON, the options)
  5. `agent/model.py` (the one agent-side change)

  Also: how to run the eval; the baseline table per category, the design examples apart; what each flag means; every ruling above with its cost; the deferred minor items.
- [ ] **No commit or PR** until the owner asks. A PR targets `main`, after PR #3 has merged.
- [ ] **Next:** stage 5's improvement rounds, each one recorded in `LOG.md`.

## Execution notes (2026-12-02)

Where the built code differs from the plan above, and why. Each code point has a test.

- **`ORDINARY_WORDS` starts empty.** The plan's rule (skip single-word names that are lowercase words in `/usr/share/dict/words`) would skip 69 of the 186 single-word names in the real data, because that word list has obscure entries: Hulk, Wolverine, Groot, Vision, Wong, Quill, Kang, Daredevil, Peter… Those are exactly the names a made-up answer uses. Matching is case-sensitive, so their everyday lowercase uses are ignored anyway. A word goes into the set only when a run flags it for its ordinary meaning. `build_name_index` takes the set as an argument, so the tests pass their own.
- **Aliases split on commas,** like `played_by`: one alias field can hold "Falcon, Captain America", and a whole comma list never appears in prose.
- **The report counts what was planned.** `EvalRun` has `question_count`, so the header says "6 questions x 1 seed = 2 of 6 runs (stopped early)" after a Ctrl-C. A stopped run gets "Agent done: not judged (the run stopped early)" instead of a verdict on uneven counts. The JSON has `planned_runs`.
- **Model errors are shown apart,** as the plan said, and more visibly:
  - a header line counts them ("2 runs failed with a model error");
  - an "Errors" section lists them before the flags;
  - "Agent done" says "not judged" when there are any, because an errored run fails and lowers every rate without saying anything about the agent.
  - Task 8 first folded them into "Flags and failures"; the final review showed that hid them.
- **An unexpected error keeps the finished runs:** a bug or a database error prints the report and saves the JSON, then is raised again, so the eval still stops loudly.
- **`run_eval` is typed `Generator[RunResult]`,** not `Iterator`, so that closing it closes the model. After Ctrl-C the CLI drops the generator and Python closes it; that's implicit, and an explicit `contextlib.closing` would show it (a deferred minor).
- **`count()`** in `report.py` writes "1 seed" and "3 seeds" for the header and the CLI's start line.
- **`sources` never hold `wiki:N` refs,** and the loader refuses them. Chunk ids are our own row ids, so the owner's `mcu_guide` and `mcu_guide_stage4` give the same passage different refs. A plot question expects the title ref instead.
- **`sources` only where one record is the grounded path.** `loki-actor` (two Loki characters or the actor are all valid paths) and `bucky-winter-soldier` (several titles and passages) have none.
- **More not-found phrases,** each found from a real or likely answer that failed:
  - "isn't in the data" and "not part of the MCU Guide's data", as long as a data word follows, so "Thanos isn't in Iron Man" doesn't count. Found while checking the owner's screen-time question.
  - "not provided", "not specified", "not stated", "does not specify" and "does not state". The timing run's `eternals-budget` answer said the budget "is not provided in the data" and failed.
  - The short forms, from the final review: "isn't available", "wasn't found", "isn't tracked", "hasn't been recorded", "doesn't seem to have", "not able to find".
- **Markdown underscores are spaces** for matching: in "_Thor: Ragnarok_", a regex counts "_" as a letter, which hid "Ragnarok" from whole-word facts and names.

### Final review (Opus, fresh context)

0 Critical. 2 Important findings, plus 2 Minor ones re-graded to Important because stage 5 compares models and prompts by these rates. All four were fixed with a test that failed first: the short not-found forms, the model errors, keeping finished runs after an unexpected error, and markdown underscores. The suite has 411 tests passing.

The saved baseline answers were graded again with the fixed scorer, and no verdict changed. Seven minors are deferred and listed in the ledger. An eighth, LOG.md's wording of two flags, was fixed while that file was being updated anyway. The owner chose to leave the question patterns the review flagged as they are.

### The question set

- **27 questions:** 17 drafted by Claude from general MCU knowledge, 5 from the PR #3 review, 5 from the owner. Categories: 3 lookup, 6 multi_step, 3 watch_order, 7 plot, 4 continuity_recast, 4 not_in_data.
- **A read-only check against `mcu_guide_stage4`** added the `sources` refs and found three facts the data contradicts. The owner chose to widen them so both the data's answer and the generally known one pass: `idris-elba` (the data has Heimdall only in Thor: Love and Thunder), `civil-war-homecoming` (the two casts share Tony Stark, Peter Parker and Steve Rogers; no Happy or May) and `tony-death` (the plot text never says "snap").
- **The owner's five** came without expected answers. Their facts come from the same data check, and each says in a comment where the data and general knowledge differ. Where they do, either answer passes.
- **The "not in the data" questions are verified:** there are no birth dates, budgets or screen times in any column or Wikipedia passage.

### Smoke run

The same question, seed and settings, run in two separate invocations, gave the same answers and tool calls. But the second time the model wrote one call's arguments in a different key order. So a seeded run on this Mac is close to repeatable, not token-identical.

### Baseline

qwen3:8b, seeds 1–5, 135 runs in 17.4 min: **47% pass, not done.** Tables, and a failure note for every failing question, are in `backend/evals/LOG.md`. No baseline failure was a scoring problem. The main patterns: answers from memory after one tool call (41 runs flagged), guessed refs, watch-order windows, conversations without tools, and two questions no tool can count across records.

### PR #4 review fixes

The owner chose five of the review's six findings. Each fix came with a test that failed first. When the saved baseline answers were graded again with the fixed scorer, no verdict or flag changed.

- **The story-order design example checks the order.** Its first fact is now `/First Avenger[\s\S]*Captain Marvel[\s\S]*Infinity War/`. The old fact passed an answer in release order: before Endgame, release order also puts The First Avenger before Infinity War and includes Captain Marvel, but after Infinity War.
- **More not-found wordings:** "has no", "there is no", "don't know", "can't tell", "lacks", "nothing in the data", "doesn't hold", "returned no" and "isn't something". Another model may refuse in these words, and before this fix such an answer failed every not_in_data question.
- **Wider forbid lists:**
  - `eternals-budget` forbids the remembered figure (200 or 236 million) in any wording. The data's own figures for Eternals ($402 million, 157 minutes) don't match it.
  - `most-screen-time` forbids any length of time.
- **Names after a line break count as support.** The name check now reads a tool result's decoded JSON strings (`grade.readable`). The raw JSON writes a line break as `\n`, which hid "Iman Vellani" in "…\nIman Vellani stars…". This affected 19 of 1,299 chunks.
- **"Agent done" needs the whole file.** `EvalRun.questions_in_file` holds the file's question count. A run picked with `--question` or `--category` gets "not judged (only N of the file's M questions ran)".
- **Not fixed (the owner's call):** names from a conversation's earlier turns still don't count as support.
