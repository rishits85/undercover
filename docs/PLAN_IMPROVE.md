# Plan: an improver for the claim agent, and handlers who sign in

## The request

`docs/IMPROVE.md` adds five things:

- **Sign-in.** Handlers sign in to the dashboard through Supabase Auth, and the backend checks the handler on every action.
- **Configuration versions.** The claim agent's instructions, model and reasoning effort become one configuration, kept in versions.
- **A judge.** Jev grades each claim's explanation in an evaluation against the handler's reason.
- **The improver.** A second agent proposes changes to the configuration and to its own recipe. Handlers run it from a new Improvement page and approve or reject each proposal, and code keeps or rolls back each change on the held-out set.
- **Settings and the look.** The business's settings move to a Settings page, and the whole dashboard is brought up to the standard of enterprise software.

SIDENOTE (from the brief): For consistency with the course, please read `labs/week2day5.ipynb` and build the judge, the configuration's versions and the improver in the same style as the lab. Where the lab and this brief differ, follow the brief. Include this sidenote in your plan too.

**From the lab, the build keeps:**
- **The judge:** the `RUBRIC` of four grades (F, C, B, A) and the three questions: `grade` (a `score` question) and `same_grounds` and `same_section` (`noul` questions). The state is `handler` beside `agent`. The score is Jev's `score`, and the letter is the most likely level.
- **The rule:** `compare` and `keep_or_roll_back`. Cost and time are compared as fractions of the old value, and accuracy and the grade as differences. The objectives come first, then "worse", then "better".
- **The improver's tools:** the four, with the lab's names and arguments: `read_results`, `propose_change(instructions, model, reasoning_effort, reason)`, `run_evaluation()` and `propose_recipe(recipe, reason)`.
- **The improver itself:** `create_agent` on Luna at medium, with `HumanInTheLoopMiddleware` on the two propose tools (approve or reject, and a rejection carries a message). A round is resumed with `Command(resume={"decisions": [...]})`.
- **What the improver sees:** the lab's `read_results` report. That's the current version and its scores on both sets; the wrong claims and the five right ones explained least well, each beside the handler's decision; the earlier rounds; the objectives, noise, tolerance and rule; what's left to spend; and the models allowed.
- **Diffs** with `difflib.unified_diff`.
- **Evaluations:** a new version gets one run on the evaluation set and two on the held-out set. It is judged by the average of its held-out runs against the current version's.
- **The starting values:** the lab's objectives, noise, tolerance, budget ($0.50) and models allowed, and its first recipe.

**Where the brief differs from the lab:**
- **Everything is kept in the backend's database:** versions, recipes, rounds, grades and settings, where the lab kept Python lists. The backend works out the diffs and applies the rule.
- **The judge runs in the backend**, as part of finishing an evaluation, so the held-out set's reasons never leave it.
- **A version's scores are the average of the whole-set evaluations that rounds ran on it**, not of every run.
- **The settings belong to the business and are changed on the Settings page.** The improver has no way to change them, and a round works to the settings as they stood when it started.
- **A proposal is a record, not a saved version.** A version exists only once a handler approves it, and a proposal outside the models allowed goes back to the improver without reaching a handler.
- **The spending limit covers the whole round:** the improver's own calls, every evaluation and the judge. Once it is spent, no new claim starts.
- **The improver's checkpointer is a `PostgresSaver` on Supabase**, not an `InMemorySaver`, so a round waiting for approval survives a restart.
- **The claim agent stays this build's graph**, with its tools and the sections it looks up, not the lab's two-tool `create_agent`.

The plan has eight phases, in the brief's order: sign-in; the configuration's versions and the Settings page; the judge; rounds in the backend; the improver in the agent's service; the Improvement and Configuration pages; the look of the whole dashboard; and the live runs with the docs. That's more than the usual six because the improver alone has three distinct jobs: the backend's records and rule, the agent, and its page. Each phase leaves `npm run check` green and is committed before the next starts. No code is written until you ask me to implement it.

## Before the build: your setup

The lab's last section, "Setting up for the product", isn't done yet. `.env` has no `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` or `HANDLER_PASSWORD`. Phases 1 to 7 don't need them, since the tests use stand-ins. Phase 8's live runs do, as do the three users in Supabase Auth with sign-ups turned off and a credit limit on your OpenRouter key. `MODEL_PROVIDER` is set in `.env`. It must be `openrouter` or empty for the live runs on GPT-6 Luna.

## Where the brief doesn't match this build

The brief's notes come from Ed's build. In each case I follow its intent:

| The brief says | This build has | What I'll do |
|---|---|---|
| The `handler_decisions` table holds the decision, the payout and `tiny` only | `answer_key`, which already holds `reason` but not `reference` | Add `reference` to `answer_key` |
| `test_the_agent_cant_read_the_scoreboard` checks `agent/api.py`'s function names | No such test | Add it: no function in `agent/api.py` reads evaluations, grades, rounds, versions' scores or the answer key |
| `start_dispatch` (`POST /api/dispatches`) and `start_evaluation` (`POST /api/evaluations`) are the routes a handler calls | `request_dispatch` (`POST /api/dispatch-requests`) and `request_evaluation` (`POST /api/evaluation-requests`). The `/api/dispatches` and `/api/evaluations` routes are the service's writes | Sign-in goes on `request_dispatch`, `request_evaluation` and `sign_off_claim`. The service's writes stay open until Week 3 |
| The resumed claims sit in a set beside the lock in `agent/service.py` | That set is `AtWork` in `agent/harness.py` | Leave it where it is. The lock stays in the service |
| "The sixth part of the agent" | `docs/CODE_STANDARDS.md` rule 9 lists ten modules | Add `agent/improver.py` and `agent/improver_api.py` to rule 9 |

## Decisions to review

These are the places where the brief leaves a choice. Tell me if you want any of them the other way.

1. **Split the backend before it grows.** `backend/main.py` is 1,120 lines and holds every route. Rule 7 says to split a module before it gathers more jobs. So in phase 1:
   - **Shared plumbing moves out:** the per-request database dependency, `now()` and `dollars()` move to `backend/connection.py`.
   - **The new work goes in routers of its own:** `backend/auth.py`, `backend/settings.py`, `backend/configuration.py` and `backend/rounds.py`. `main.py` includes them.
   - **The existing routes stay where they are.** I don't move them, because that's churn the brief didn't ask for.
2. **Sending a claim back needs a signed-in handler too.** The brief's list leaves it out, but it is a handler's action. Today `request_rerun` takes a `handler_id`, as the sign-off does. It now records the signed-in handler, and the send-back form loses its handler list. Any signed-in handler can send a claim back, as any handler can today.
3. **Who reads what without signing in.** Every page needs a signed-in handler. The backend's read operations stay open, because the claim agent, the dispatcher and the improver read them without signing in until Week 3. Only the actions the brief names, and the send-back, check the token.
4. **The approval limit applies to "the decisions recorded after it".** Each decision records the limit at the moment it's made. `pay_claim`, `sign_off_claim` and the held state all read the decision's own limit, so a claim already held stays held when the limit changes.
5. **The settings are kept in versions.** Saving the Settings page writes a whole new row with who changed it and when, and the newest row is current. A round records the settings row it started with, which makes "a round works to the settings as they stood when it started" one column. The page shows the history of changes.
6. **A version exists only once it's approved.** A proposal is a row in `proposals`. Approving a change creates the version with the status `on_trial`, and the verdict makes it `kept` or `rolled_back`. A round stopped before its verdict makes it `stopped`. The current version is the newest `kept` one, so there's no separate pointer to keep in step. Recipes work the same way: approved means current.
7. **Proposals outside the models allowed.** `HumanInTheLoopMiddleware` pauses before the tool runs. When the service records the paused proposal, the backend checks it against the models allowed for the round. If it's outside them, the backend refuses it with the reason, and the service resumes the improver straight away with a rejection carrying that reason, so no handler sees it. The round's history keeps it as refused.
8. **The improver's address.** Its calls to the backend go through `agent/improver_api.py`, which reaches the backend through `agent/api.py`'s `call`. The base URL then stays in one place, `UNDERCOVER_API`, and `agent/api.py` still has no function that can read a score. `test_structure.py` allows `api.call(` in `improver_api.py` only.
9. **`run_evaluation` and an import cycle.** Rule 9 puts every tool in `agent/tools.py`, but `run_evaluation` has to call the dispatcher, and the dispatcher imports the harness, which imports `tools.py`. So `ImproverContext` carries the function that runs a trial, given to it by `agent/improver.py`, and the tool calls it from its runtime context. That's how the tools already share state.
10. **The spending limit is enforced in the backend.**
    - **An evaluation that's likely to cost too much is refused.** `create_evaluation` refuses one in a round whose estimate is more than what's left, with a 409.
    - **No claim starts once the limit is spent.** `start_claim` refuses a copy in a round that has spent its limit or been stopped, and the copy stays waiting.
    - **An evaluation cut short shows as stopped.** `finish_run` marks an evaluation stopped when any of its copies never started.
    - **The estimate:** the evaluation's claims, times the highest cost per claim seen so far for its model. The judge isn't in the estimate, since it costs a few thousandths of a cent a claim, but it is in what the round has spent.
11. **Stopping a round.** The backend marks the round stopped and then refuses anything that round records: its steps, its improver calls, its proposals, its versions and its copies' starts. The service sees those refusals and ends the stretch of work, letting go of the lock. That's how "the service starts no more claims or model calls for it" holds, with nothing to keep in step. The backend also tells the service, which drops a paused round's thread.
12. **A restart.** When the service starts, it marks a round in a working stage as stopped: the first evaluations, the improver working, the trial's evaluations or the verdict. A round waiting for a handler stays as it is, and resumes from its checkpoint when the handler decides.
13. **Free models.** With `MODEL_NAME` set, the backend's models allowed are that one model at `default` with a price of 0. The claim agent and the improver run it whatever the version says, and the backend doesn't call the judge. Both processes read `MODEL_NAME`, since `npm run dev` gives both `.env`.
14. **The judge's address:** `OPENROUTER_URL`, an origin read once in `backend/judge.py`, by default `https://openrouter.ai`. The call passes it as `server_url`. (As built: the Decisions method's own default server is the origin, and it adds `/api/alpha/decisions` itself, so nothing is added to the origin.) The end-to-end tests point it at a stand-in.
15. **Vite reads `.env` from the repo root only in development mode.** In any other mode (vitest's `test`, and the `e2e` mode Playwright starts it in) `envDir` points to `dashboard/`, which has no `.env`. The tests then set their own values, and `npm run check` never reads `.env`.
16. **The theme.** The colors are set from `data-theme="light"` or `"dark"` on `<html>`, as well as from `prefers-color-scheme` when neither is set. The browser keeps the choice in `localStorage`.

## Design

### Sign-in (phase 1)

**Data and seeding:**
- `data/handlers.json`: `can_approve_over_limit` becomes `false` for Marcus Oyelaran and Priya Raman.
- `handlers` gains `email`.

**The backend, `backend/auth.py`:**
- reads `VITE_SUPABASE_URL` once
- checks a bearer token with PyJWT's `PyJWKClient` at `<url>/auth/v1/.well-known/jwks.json`, with the audience `authenticated` (`uv add "pyjwt[crypto]"`)
- finds the handler by the token's email

| Dependency | Refuses with |
|---|---|
| `signed_in_handler` | 401 "Sign in to do this" for no token or a bad one, and 403 for an email that isn't a handler's |
| `senior_handler` | Also 403 with why, such as "Marcus Oyelaran can't sign off payouts over $1,000.00, so can't change settings" |

| Operation | Route | Needs |
|---|---|---|
| `get_signed_in_handler` (new) | `GET /api/me` | a signed-in handler. Returns the handler and what they may do |
| `sign_off_claim` | `POST /api/claims/{claim_id}/sign-off` | a senior handler. No body |
| `request_rerun` | `POST /api/claims/{claim_id}/rerun` | a signed-in handler. Body `{feedback}` |
| `request_dispatch`, `request_evaluation` | as today | a signed-in handler |

**The dashboard:**
- `dashboard/src/auth.ts` is the only Supabase client. It calls `createClient` from `@supabase/supabase-js` with `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY`, and gives the rest of the app `signIn`, `signOut`, the session and the access token.
- `api.ts` sends `Authorization: Bearer <token>` with every action.
- A new `/sign-in` page takes an email and a password. There's no sign-up.
- Every other route is wrapped in `RequireSignIn`.
- The header shows the signed-in handler's name and role, with Sign out.

**The sign-off form:**
- **For a senior handler:** "Sign off as Dana Whitfield".
- **For anyone else:** "Marcus Oyelaran can't sign off payouts over $1,000.00. A senior handler, such as Dana Whitfield, needs to sign this off." There's no button.

**The tests:**
- **pytest** signs tokens with a test key and puts that key in place of the `PyJWKClient`.
- **The end-to-end tests** get `e2e/auth_stand_in.ts` on port 8005. It signs ES256 tokens with a key of its own and serves:
  - `/auth/v1/.well-known/jwks.json`
  - `/auth/v1/token?grant_type=password`, for the three handlers with a test password
  - the browser's CORS preflight
- **One sign-in for every spec:** a Playwright setup project signs in once and saves the browser's storage state, so every spec starts signed in.

### The configuration's versions and the Settings page (phase 2)

**New tables:**

| Table | What it holds |
|---|---|
| `agent_versions` | `version`, `instructions`, `model`, `reasoning_effort`, `what_changed`, `reason`, `proposed_by`, `approved_by`, `approved_at`, `round_id`, `status` (`kept`, `on_trial`, `rolled_back` or `stopped`) |
| `settings` (replaces today's one-column table) | `settings_id`, `values` (JSON), `changed_by`, `changed_at` |

`runs` gains `version`. `decisions` gains `approval_limit`.

**Seeding:**
- Version 1 is `backend/instructions_claim.md` with `openai/gpt-6-luna` at `low`, proposed and approved by "UnderCover", with the status `kept`.
- Settings row 1 combines the approval limit from `data/company.json` with the rest from a new `data/improvement.json`:
  - objectives: accuracy 0.6 and grade 1.0
  - noise: accuracy 0.1, grade 0.15, cost per claim 0.15 and time per claim 0.15
  - tolerance: accuracy 0.1, grade 0.15, cost per claim 1.0 and time per claim 0.25
  - spending limit per round: $0.50
  - claim agents at once in the improver's evaluations: 25
- A new `data/models.json` holds the models allowed, with prices as numbers in dollars per million tokens:
  - Luna: `none`, `low` and `medium`, at 0.10 in and 0.50 out
  - Gemini 3.5 Flash Lite: `minimal` and `low`, at 0.30 and 2.50
  - DeepSeek V4.1 Flash: `low`, at 0.30 and 1.20

**Operations:**

| Operation | Route | What it does |
|---|---|---|
| `get_configuration` | `GET /api/configuration` | The current version: instructions, model, effort and version number. No scores. The claim agent's client uses this |
| `get_configuration_version` | `GET /api/configuration/versions/{version}` | One version, no scores. The agent's service uses this for a run's version |
| `list_configuration_versions` | `GET /api/configuration/versions` | Every version with its record, its held-out and evaluation-set scores (phase 4) and its diff from the one before. Not in `agent/api.py` |
| `get_settings` | `GET /api/settings` | The current settings, with who changed them and when |
| `list_settings_changes` | `GET /api/settings/changes` | Every row, newest first |
| `update_settings` | `PUT /api/settings` | A senior handler. The whole set, each value with a range |
| `list_models` | `GET /api/models` | The models allowed with their efforts and prices, or `MODEL_NAME` alone at `default` and $0 |

- **`get_instructions` goes**, with the Instructions page.
- **Each run records its version:** `create_dispatch` and `create_evaluation` take `version`.
- **The agent's service builds each run from its version:**
  - A dispatch and a Scoreboard evaluation read the current version.
  - The dispatcher passes the version's configuration to each claim in its `Send`, as in the lab.
  - The harness builds the claim graph from the configuration it is given. A claim worked outside a run (`uv run -m agent CLM-1001`, or a resume after a sign-off) uses the current version.
- **`provider.model(configuration)` and `provider.settings(configuration)`** build the model from the version. With `MODEL_NAME` set they use that model at `default`, and runs record `default` in place of `none`.

**The Settings page (`/settings`):**
- **A form for every setting.** Only a senior handler can save it, after a confirmation. Anyone else sees the values and a line saying why they can't change them.
- **The models allowed** in a table, read only.
- **The appearance:** light, dark or the same as the computer.
- **The history of changes.**

**The Configuration page (`/configuration`)** takes the place of `/instructions`. Phase 2 builds it with the current version and the list of versions, and phase 6 adds the scores and the diffs.

**As built:** the settings routes are in `backend/settings_routes.py`, apart from `backend/settings.py`, which reads the settings. `backend/auth.py` needs the approval limit for its refusals, and the routes need `auth.py`, so one module would have made an import cycle. On another provider than OpenRouter, the claim agent runs that provider's own model, since the versions name OpenRouter models. `ConfirmDialog` is built here rather than in phase 6, for the Settings page.

### The judge (phase 3)

**`backend/judge.py` is the only code that calls Jev:**
- **The call:** `OpenRouter(api_key=...).alpha.decisions.create(model="typesafe/jev-1.13", state=..., questions=JUDGE_QUESTIONS, server_url=..., timeout_ms=10_000, retries=RetryConfig("none", ...))`, with the lab's `RUBRIC` and questions.
- **What it returns:** `Grade(score, letter, same_grounds, same_section, cost)`. The letter is the level with the highest probability, the checks are probabilities, and the cost comes from `response.usage.cost`.

**Grading an evaluation, in `finish_run`:**
- Its copies are graded in parallel with a `ThreadPoolExecutor`, before the run is marked finished.
- **A copy the agent didn't decide** gets F with a score of 0, without asking the judge.
- **A call that fails or times out** leaves the copy not graded.
- **Without `MODEL_NAME`:** every claim is graded. With it, nothing is.
- With 10 seconds a call and every call at once, finishing stays under 20 seconds, well within `agent/api.py`'s 30.

**Records and measures:**
- A new `grades` table holds the copy, the run, the score, the letter, the two checks and the cost. A copy that wasn't graded has no row.
- `Measures` gains `grade`: the average over graded copies, or none when nothing was graded.
- `Evaluation` gains `judge_cost`.
- `EvaluationClaim` gains `grade`, `letter`, `same_grounds` and `same_section`. The checks are shown as yes or no, at 0.5.
- **Seeding** adds `reference` to `answer_key`.

**The dashboard:**
- **The Scoreboard** gains the grade and the judge's cost.
- **An evaluation's page** gains each claim's grade, its letter and the two checks, with "Not graded" where there's none.

### Rounds in the backend (phase 4)

**New tables:**

| Table | What it holds |
|---|---|
| `rounds` | `round_id`, `thread_id`, `recipe_version`, `settings_id`, `stage`, `progress` (0 to 3), `version_tried`, `reason`, `held_out_before`, `held_out_after` (JSON), `verdict` (`kept`, `rolled_back` or none), `why`, `started_by`, `started_at`, `finished_at`, `stopped_by` |
| `proposals` | `proposal_id`, `round_id`, `kind` (`change` or `recipe`), `arguments` (JSON), `status` (`waiting`, `approved`, `rejected` or `refused`), `decided_by`, `decided_at`, `message` |
| `recipes` | `version`, `text`, `reason`, `approved_by`, `approved_at`, `round_id` |
| `improver_calls` | `round_id`, `model`, tokens, `cost` and `created_at` |

`runs` gains `round_id`. Recipe 1 is seeded from `backend/recipe.md`, the lab's first recipe, beside the claim agent's instructions. The improver's instructions are in `backend/instructions_improver.md`.

**A round's stages:**

| Stage | On the page |
|---|---|
| `first_evaluations` | First evaluations, 1, 2 or 3 of 3 |
| `improving` | The improver is working |
| `waiting_for_change` | A change is waiting for approval |
| `evaluating` | Evaluations, 1, 2 or 3 of 3 |
| `verdict` | Deciding whether to keep the new version |
| `waiting_for_recipe` | A recipe is waiting for approval |
| `finished` | Finished |
| `stopped` | Stopped |

**Modules:**
- **`backend/verdict.py`** holds the rule: `compare` and `keep_or_roll_back`, as in the lab but with the round's settings. A version with no grade is rolled back, as is one with a missing or stopped evaluation, saying why.
- **`backend/version_scores.py`** works out a version's scores on a set: the average of the whole-set, finished evaluations that rounds ran on it, with the number of runs.
- **`backend/diffs.py`** turns `difflib.unified_diff` into lines marked added, removed or the same, for the dashboard's one diff view.
- **`backend/rounds.py`** holds the routes.
- **The round's spending** is its improver calls, plus the model calls and the judge's calls of its evaluations.

**Operations the dashboard calls, each needing a senior handler except the reads:**

| Operation | Route | What it does |
|---|---|---|
| `list_rounds` | `GET /api/rounds` | Newest first, with the stage, the version tried, the scores before and after, the verdict and why, the proposals with who decided them and when, the cost and the diffs |
| `get_round` | `GET /api/rounds/{round_id}` | One round, the same way |
| `list_recipes` | `GET /api/recipes` | Every recipe version with its diff from the one before |
| `request_round` | `POST /api/round-requests` | Asks the service to start a round, through `agent_client`, passing on a refusal |
| `stop_round` | `POST /api/rounds/{round_id}/stop` | Marks it stopped with who stopped it, a version on trial becomes `stopped`, then tells the service |
| `decide_proposal` | `POST /api/proposals/{proposal_id}/decision` | Body `{decision, message}`. Passes it to the service with the signed-in handler, and passes on a refusal. Records nothing itself |

**Operations the service calls, open until Week 3:**

| Operation | Route | What it does |
|---|---|---|
| `create_round` | `POST /api/rounds` | Body `{started_by}`. Takes the current recipe and settings and a new thread id |
| `record_round_stage` | `POST /api/rounds/{round_id}/stage` | Body `{stage, progress}` |
| `get_round_view` | `GET /api/rounds/{round_id}/view` | What `read_results` gives the improver (below) |
| `record_proposal` | `POST /api/rounds/{round_id}/proposals` | Body `{kind, arguments}`. Refuses a change outside the round's models allowed with the reason |
| `record_proposal_decision` | `POST /api/proposals/{proposal_id}/decided` | Body `{decision, message, handler}` |
| `create_version` | `POST /api/rounds/{round_id}/versions` | From the approved proposal: `on_trial` |
| `create_recipe` | `POST /api/rounds/{round_id}/recipes` | From the approved proposal |
| `decide_round_verdict` | `POST /api/rounds/{round_id}/verdict` | Applies the rule, records it, and keeps or rolls back the version |
| `finish_round` | `POST /api/rounds/{round_id}/finish` | Marks the round finished |
| `record_improver_call` | `POST /api/rounds/{round_id}/model-calls` | One improver call's tokens and cost |
| `stop_working_rounds` | `POST /api/rounds/stop-working` | Run when the service starts |

`create_evaluation` takes `round_id` (0 for none) and refuses one the round can't afford. Every route that records something for a round refuses with a 409 once the round is stopped or finished.

**As built:**
- **Two moves to avoid import cycles.** The runs and evaluations routes moved from `backend/main.py` to `backend/runs.py`, since the rounds need an evaluation's scores. The version lookups moved from `backend/configuration.py` to `backend/versions.py`, since the version list now shows scores.
- **One operation for each kind of proposal:** `record_change_proposal` (`POST /api/rounds/{round_id}/change-proposals`) and `record_recipe_proposal` (`.../recipe-proposals`). One body with a field for each kind would have had optional inputs.
- **Each round and version records the version it started from** (`base_version`), so a proposal's diff and a version's diff are from that version.
- **A proposal waiting when its round is stopped becomes `withdrawn`.**
- **`finish_round` on a version without a verdict** stops the round, so the version is stopped rather than left on trial.
- **A round's `evaluations_needed`** tells the service which first evaluations the version still needs.

**The improver's view (`get_round_view`):**
- the current version and its scores on both sets
- from the current version's latest whole evaluation on the evaluation set: the wrong claims and the five right ones with the lowest grades, each with its summary, the agent's decision, payout and reason, the handler's decision, payout, reason and reference, and the judge's score, letter and two checks
- the earlier rounds
- the round's objectives, noise, tolerance and the rule in words
- what's left of the round's spending limit
- the models allowed

From the held-out set it holds the scores alone.

### The improver in the agent's service (phase 5)

**`agent/improver.py`:**
- **`build_improver(recipe, instructions)`** is `create_agent` with:
  - the model from `provider.improver_model()`: Luna at medium, or `MODEL_NAME`, with `parallel_tool_calls=False`
  - the four tools
  - `context_schema=ImproverContext`
  - middleware:
    - `HumanInTheLoopMiddleware` on `propose_change` and `propose_recipe`
    - `ModelCallLimitMiddleware(thread_limit=30)`
    - a small `after_model` middleware that records each reply's tokens and cost
  - a `PostgresSaver` from `checkpoints.saver()`, with `durability="sync"`
- **`run_round(started_by)`** creates the round, then:
  1. runs the first evaluations the current version lacks
  2. invokes the improver on the round's new thread until it pauses or ends
  3. records the paused proposal, or finishes the round
- **`resume_round(round_id, proposal_id, decision, message, handler)`** records the decision, resumes the thread with `Command(resume={"decisions": [...]})` and carries on the same way.
- **A refused proposal:** when the backend refuses a paused proposal (decision 7), the round resumes at once with a rejection carrying the backend's reason.
- **Langfuse:** each stretch of work is traced in the session `Improvement round <id> <started_at>`. Its evaluations' claims are tagged `round-<id>` as well as `evaluation-<id>`.

**`ImproverContext(round_id, run_trial)`** is held in `agent/tools.py` with the four tools:
- **`read_results`** returns `get_round_view` as JSON.
- **`propose_change` and `propose_recipe`** run only once a handler approves, and create the version or the recipe.
- **`run_evaluation`** calls `run_trial`. That records the stage, then runs the newest version on trial once on the evaluation set and twice on the held-out set, each through `dispatcher.run_evaluation(..., version, round_id)` in a fresh `contextvars.Context`, then asks for the verdict. It returns the verdict and the scores before and after, as the lab's does, or the refusal when the round can't afford it.

**`agent/improver_api.py`** holds the improver's calls to the backend, through `api.call`.

**As built:**
- **The improver's instructions** are served by the backend for each round (`get_improver_instructions`), from `backend/instructions_improver.md` with the round's recipe in place of `{recipe}`.
- **A round the improver can't carry on**, after an error, is stopped with the error as its why (`fail_round`).
- **`parallel_tool_calls=False`** is set in the model settings by a `wrap_model_call` middleware.
- **The middleware's order:** each reply's usage is recorded by an `after_model` middleware placed after `HumanInTheLoopMiddleware`, since after-model hooks run last first, so a reply is recorded before the improver pauses.
- **A claim's run tag** can hold several tags, separated by spaces, such as `evaluation-7 round-2`.

**`agent/service.py`:**
- **New operations:**
  - `start_round` (`POST /api/rounds`), with body `{started_by}`
  - `decide_proposal` (`POST /api/proposals/{proposal_id}/decision`), with body `{decision, message, handler}`
  - `stop_round` (`POST /api/rounds/{round_id}/stop`)
- **The one-run lock** now names what holds it, so a refusal says "A dispatch is running", "An evaluation is running" or "A round is running". (As built: the run's number isn't known until the dispatcher has created it, after the lock is taken, so the refusal names the kind of work.)
- **A stretch of a round's work holds the lock**, and its evaluations run inside it, so they are never refused because of it. The lock is let go when the round pauses for a handler.
- **An approval or rejection while something else runs** is refused with a 409 before anything is recorded.
- **When the service starts**, it calls `stop_working_rounds` as well as `stop_unfinished_runs`.

`backend/agent_client.py` gains `start_round`, `decide_proposal` and `stop_round`.

### The Improvement and Configuration pages (phase 6)

**The Improvement page (`/improvement`):**
- **Start round, and Stop round while one is open.** A senior handler sees both, each after a confirmation. Anyone else sees why they can't.
- **The open round's progress:** a row of the stages with the current one highlighted, its 1, 2 or 3 of 3, and what's left of its spending limit.
- **A proposal waiting:**
  - **For a change:** the model and reasoning effort before and after, and the instructions as a diff.
  - **For a recipe:** the recipe as a diff.
  - **Either way:** the improver's reason, and Approve or Reject. A rejection needs a reason, and both ask for a confirmation.
- **The rounds so far**, newest first:
  - the recipe version
  - the settings it worked to
  - the version tried, with the improver's reason
  - the held-out scores before and after
  - the verdict and why
  - who approved or rejected what and when
  - its cost
- **A chart** of the held-out accuracy and grade of each version tried, in SVG with no library.
- **The recipe's versions**, each opening to its diff.

**The Configuration page** shows the current version, then every version with its record and its held-out and evaluation-set scores. Each opens to its diff from the one before.

**The components:**
- `DiffView` is one component for versions and recipes.
- `ConfirmDialog` is the dashboard's own dialog, on `<dialog>`.
- `StageTracker` shows the open round's progress.
- `VersionChart` draws the chart.

### The look of the whole dashboard (phase 7)

Point 8 of the brief, across every page, built on shared pieces so there's one way to do each thing:
- **`PageHeader`:** the title, one line on what the page is for, and the page's main action.
- **`StatusBadge`:** a color and a word for every status (claims, runs, rounds, versions, proposals), with the brand's three colors first, then Cerulean and Raspberry.
- **`DataTable` styles:** numbers right-aligned in JetBrains Mono with their units (such as $0.0013, 12.4 s, 88%), with fixed widths and `tabular-nums` so the rows don't shift as the page refreshes.
- **Buttons:** one style each for primary, secondary and danger buttons.
- **The navigation** marks the current page with `aria-current`, in the same place on every page.
- **Spacing:** one scale for the gaps and padding between parts of a page.
- **`Message`:** loading, empty and error states that say what to do next, such as "No evaluations yet. Start one above."
- **No jumping:** `useLoad` keeps the last data while it refreshes, and panels keep their height while they load.

The existing pages get these small improvements only, and none of them changes how it works. Everything follows `docs/BRAND.md` in light and dark mode at 1280 by 800 and above.

## Code structure

| Module | Its one job | Phase |
|---|---|---|
| `backend/connection.py` (new) | The database connection for one request, and the time and money helpers, moved from `main.py` | 1 |
| `backend/auth.py` (new) | Checking a sign-in: `signed_in_handler`, `senior_handler`, `get_signed_in_handler` | 1 |
| `backend/main.py` | The existing routes; includes the new routers. Sign-off and send-back take the signed-in handler | 1–4 |
| `backend/database.py` | The tables and the seed: `handlers.email`, `agent_versions`, `settings`, `grades`, `rounds`, `proposals`, `recipes`, `improver_calls`, the new columns on `runs`, `decisions` and `answer_key` | 1–4 |
| `backend/settings.py` (new) | The settings and the models allowed: `get_settings`, `list_settings_changes`, `update_settings`, `list_models`, and `current_settings(db)` for the rest of the backend | 2 |
| `backend/configuration.py` (new) | The configuration's versions: `get_configuration`, `get_configuration_version`, `list_configuration_versions` | 2, 4 |
| `backend/judge.py` (new) | The only call to Jev: `grade_claim` and `grade_evaluation` | 3 |
| `backend/scoring.py` | Scores an evaluation; adds the grade | 3 |
| `backend/verdict.py` (new) | The rule that keeps or rolls back a version | 4 |
| `backend/version_scores.py` (new) | A version's scores from the whole-set evaluations its rounds ran | 4 |
| `backend/diffs.py` (new) | Diffs of instructions and recipes with `difflib` | 4 |
| `backend/rounds.py` (new) | The rounds, proposals and recipes routes, the improver's view and the spending | 4 |
| `backend/agent_client.py` | The backend's only way to the agent's service. Adds `start_round`, `decide_proposal`, `stop_round` | 4, 5 |
| `backend/models.py` | Request and response shapes | 1–4 |
| `backend/recipe.md`, `backend/instructions_improver.md` (new) | Recipe 1, and the improver's instructions around the recipe, written as goals | 4, 5 |
| `agent/api.py` | The claim agent's backend client. `get_instructions` gives way to `get_configuration`/`get_configuration_version`; still nothing that reads a score | 2 |
| `agent/improver_api.py` (new) | The improver's backend client: the round, proposal, version, recipe and verdict operations | 5 |
| `agent/provider.py` | Builds the model from a version; `improver_model()` | 2, 5 |
| `agent/harness.py` | Builds the claim graph from the configuration it is given | 2 |
| `agent/dispatcher.py` | Passes the version's configuration in each `Send`; `run_evaluation` takes the version and the round | 2, 5 |
| `agent/tools.py` | Every tool: adds `ImproverContext` and the improver's four tools | 5 |
| `agent/improver.py` (new) | The improver: `build_improver`, `run_round`, `resume_round` | 5 |
| `agent/tracing.py` | Adds the round's session and tag | 5 |
| `agent/service.py` | Adds `start_round`, `decide_proposal`, `stop_round`; the lock names what holds it | 5 |
| `dashboard/src/auth.ts` (new) | The dashboard's only Supabase client | 1 |
| `dashboard/src/api.ts` | The only backend client; sends the token with every action | 1–6 |
| `dashboard/src/pages/SignInPage.tsx`, `SettingsPage.tsx`, `ConfigurationPage.tsx`, `ImprovementPage.tsx` (new) | One page each | 1, 2, 6 |
| `dashboard/src/pages/InstructionsPage.tsx` | Deleted | 2 |
| `dashboard/src/components/RequireSignIn.tsx`, `DiffView.tsx`, `ConfirmDialog.tsx`, `StageTracker.tsx`, `VersionChart.tsx`, `PageHeader.tsx`, `StatusBadge.tsx` (new) | One component each | 1, 6, 7 |
| `dashboard/src/theme.ts` (new) | The appearance setting kept in the browser | 2 |
| `e2e/auth_stand_in.ts`, `e2e/judge_stand_in.ts` (new) | Stand-ins for Supabase Auth and the judge | 1, 3 |
| `e2e/agent_stand_in.ts` | Also records round starts, decisions and stops | 6 |

## Phases

### Phase 1: handlers sign in

Builds the backend split (decision 1), `backend/auth.py`, the handlers' emails and the two changes in `handlers.json`, the token on every action, the sign-in page, `RequireSignIn`, the header, and the sign-off and send-back by the signed-in handler. It also builds the Auth stand-in and the one sign-in for every end-to-end spec.

- [x] Backend tests, with tokens signed by a test key:
  - `request_dispatch`, `request_evaluation`, `sign_off_claim` and `request_rerun` each refuse a missing token, an expired token, a token for the wrong audience and one signed by another key, with a 401
  - an email that isn't a handler's gets a 403
  - Marcus Oyelaran's sign-off of a payout over the limit gets a 403 that says why, and nothing is recorded
  - Dana Whitfield's sign-off records her name and time
  - a send-back records the signed-in handler
  - `get_signed_in_handler` returns the handler and whether they can sign off over the limit
- [x] Seeding stores each handler's email, and Marcus and Priya can't sign off over the limit
- [x] The API-rules test passes. `sign_off_claim` takes no body, and `request_rerun`'s body refuses a `handler_id`
- [x] Vitest: the sign-in page signs in and shows Supabase's error; an unsigned visitor to any page is sent to sign in; the header shows the handler and signs out; the sign-off form says what Marcus can't do and has no button; the token goes with each action
- [x] e2e, on the Auth stand-in: signing in shows the queue with the handler in the header; signing out goes back to the sign-in page; the existing specs pass signed in; a sign-off as Dana reaches the agent stand-in as today
- [x] `grep` finds no Supabase URL, `createClient` or `/auth/v1` in `dashboard/src` outside `auth.ts`
- [x] Review checklist from `docs/PROCESS.md` passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 2: the configuration's versions and the Settings page

Builds `agent_versions` and the versioned `settings`, their seeds and the two data files, the configuration and settings operations, the version on each run, the approval limit on each decision, the agent building each run from its version, and the Settings page. The Configuration page replaces the Instructions page.

- [x] Backend tests:
  - seeding makes version 1 from the instructions file with Luna at low, and settings row 1 with the lab's values and $1,000
  - a dispatch and an evaluation record the version they used
  - `get_configuration` and `get_configuration_version` hold no scores
  - `update_settings` by Dana makes a new row with who and when; by Marcus it gets a 403 and changes nothing; out-of-range values get a 422
  - a new approval limit of $2,000 leaves an earlier held claim held, and the next approval of $1,500 is paid without sign-off
  - `list_models` lists the three models with numeric prices, or with `MODEL_NAME` set only that model at `default` and $0
- [x] Stub-model tests:
  - a dispatch's claims are worked with the current version's instructions, model and effort
  - an evaluation run on version 2 uses version 2's
  - with `MODEL_NAME` set the run records that model at `default`
- [x] `test_the_claim_agent_cant_read_the_scoreboard` passes: no function in `agent/api.py` reads evaluations, grades, rounds, versions' scores or the answer key
- [x] Vitest: the Settings page shows every setting and the models allowed, saves after a confirmation for a senior handler, says why for anyone else and shows the history; the appearance switch sets `data-theme` and is remembered; the Configuration page shows the current version
- [x] e2e: change a setting as Dana and see it in the history; switch the theme and see the page background change and stay changed after a reload
- [x] `grep` finds no `get_instructions` or `/instructions` in `agent/`, `backend/` or `dashboard/src`
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 3: the judge

Builds `backend/judge.py`, the `grades` table, `reference` in `answer_key`, the grading in `finish_run`, the grade in the measures and the judge's cost, and both on the Scoreboard and an evaluation's page. It also builds the judge stand-in.

- [x] Backend tests on a stub judge:
  - the letter is the most likely level, not the score rounded (a score of 1.6 whose most likely level is C gives C)
  - an undecided copy gets F, 0, without a call
  - a copy the judge couldn't grade, from a timeout or an error, is not graded and is left out of the average
  - with no graded copy the evaluation has no grade
  - the judge's cost is recorded with the evaluation and kept apart from the claim agent's
  - with `MODEL_NAME` set the judge isn't called
  - the copies are graded in parallel: five stub calls of half a second each finish in under 1.5 seconds
  - the call passes `server_url` from `OPENROUTER_URL`, with a 10-second timeout, and turns retries off
- [x] Seeding stores each label's `reason` and `reference`
- [x] `grep` finds no call to `decisions.create` outside `backend/judge.py`
- [x] Vitest: the Scoreboard shows the grade and the judge's cost; an evaluation's page shows each claim's grade and letter with the two checks as yes or no, and "Not graded"
- [x] e2e: an evaluation played out through the API, with the backend pointed at the judge stand-in, shows grades on its page and its average on the Scoreboard. Playwright's backend has a dummy `OPENROUTER_API_KEY`, since the SDK refuses an empty one
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 4: rounds in the backend

Builds the `rounds`, `proposals`, `recipes` and `improver_calls` tables, recipe 1, `verdict.py`, `version_scores.py`, `diffs.py`, the rounds routes, the improver's view, and the spending limit and its enforcement.

- [x] Rule tests, with measures worked out by hand:
  - a version kept when accuracy improves by more than the noise and nothing else gets worse by more than the tolerance
  - one rolled back for missing an objective
  - one rolled back for time getting worse by more than 25% of the old time, with cost and time compared as fractions and accuracy and the grade as differences
  - one rolled back when nothing improves by more than the noise
  - one with no grade rolled back
  - one with a stopped evaluation rolled back
- [x] A version's scores count only the whole-set, finished evaluations that rounds ran on it: a Scoreboard evaluation, a tiny one and a stopped one are left out
- [x] The improver's view holds nothing from the held-out set but its scores: none of the held-out answer key's reasons, references, decisions or payouts, and no held-out claim id, appear in its JSON. It holds the wrong claims and the five right ones with the lowest grades from the latest evaluation-set run
- [x] Proposals:
  - a change proposal changes nothing until it is approved: the current version and the version list are the same
  - a change outside the round's models allowed is refused with the reason
  - an approved change becomes a version on trial, which a kept verdict makes current
  - a stopped round's version on trial is stopped and the current version is as it was
  - after a kept verdict, stopping the round keeps the version
- [x] Spending:
  - an evaluation is refused when its estimate is more than what's left, with the estimate for a model with no runs scaled by the larger price ratio
  - once a round has spent its limit, `start_claim` refuses its copies and the evaluation finishes as stopped
  - the round's cost adds up its improver calls, claim calls and judge calls
- [x] A round keeps the settings it started with when they change
- [x] Every round action refuses a missing sign-in with a 401 and Marcus with a 403, recording nothing. Once a round is stopped, everything it records is refused with a 409
- [x] `decide_proposal` passes the decision and the signed-in handler to the service (a recorder stands in), passes on its 409, and records nothing itself
- [x] The API-rules test passes with the new operations
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 5: the improver in the agent's service

Builds `agent/improver.py`, `agent/improver_api.py`, `ImproverContext` and the four tools, `provider.improver_model()`, the improver's instructions, the trial's evaluations through the dispatcher, the round's Langfuse session and tags, and the service's round operations. The lock now names what holds it.

- [x] Stub-model tests of whole rounds, on a stub improver and a stub claim model, with the in-memory saver:
  - round 1 runs the first evaluations (one on the evaluation set, two on the held-out set) and then pauses on a change proposal
  - round 2 skips the first evaluations, since the version has them
  - an approval creates the version, runs the trial and records the verdict, then pauses on a recipe
  - approving the recipe finishes the round
  - a rejection's reason reaches the improver as the tool's reply, and it proposes again
  - a proposal outside the models allowed goes back to the improver without a handler, and the round history shows it as refused
  - an improver that proposes nothing finishes the round with no version tried
  - a round stopped while it evaluates starts no more claims, its version is stopped and the lock is let go
  - after a restart, a round waiting for approval resumes from its checkpoint, and a round that was working is stopped
- [x] Service tests:
  - a start or an approval while a dispatch runs is refused with "A dispatch is running", with nothing recorded
  - a dispatch can start while a round waits for a handler
  - the improver's own evaluations are never refused by the lock
- [x] The improver's model has `parallel_tool_calls=False`, the HITL middleware covers the two propose tools, and its calls are capped
- [x] Each improver reply's cost is recorded with its round
- [x] Langfuse: the improver's work is traced in the round's session, and its evaluations' claims carry `round-<id>` and `evaluation-<id>`
- [x] `test_structure.py`:
  - only `improver_api.py` imports `api.call`, and nothing else calls the backend
  - `improver_api.py` imports nothing from the claim agent
  - the claim agent's tools are unchanged
- [x] The improver's instructions give a goal and rules, with the recipe as data inside them (rule 13). They say what the claim agent works from and that a change never names a claim
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 6: the Improvement and Configuration pages

Builds the Improvement page, the Configuration page's scores and diffs, `DiffView`, `ConfirmDialog`, `StageTracker` and `VersionChart`, and the agent stand-in's round routes.

- [x] Vitest:
  - the stage tracker shows each stage with 1, 2 or 3 of 3
  - a change proposal shows the model and effort before and after and the diff with additions and removals marked, and a recipe proposal shows its diff
  - Approve and Reject each ask for a confirmation, and Reject needs a reason
  - Start and Stop are hidden from Marcus with a line saying why
  - the rounds list shows the scores before and after, the verdict, the approvals and the cost
  - the chart draws a point for each version tried
  - the Configuration page shows each version's scores and diff
- [x] e2e:
  - starting a round on the page reaches the agent stand-in with Dana as `started_by`
  - a round the test plays out through the API, to a waiting change, shows the diff; approving it on the page reaches the stand-in with the decision and Dana
  - Marcus sees the round and can't approve it
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 7: the look of the whole dashboard

Builds `PageHeader`, `StatusBadge`, the table, button and spacing styles, the navigation's current page, and the loading, empty and error states. It applies them to every page. Nothing on the existing pages changes how it works.

- [x] Vitest:
  - every page has one `h1` in a `PageHeader` with its line
  - the current page has `aria-current="page"` in the navigation
  - every status shows a color and a word
  - each empty and error state says what to do next
- [x] Browser, at 1280 by 800, in light and dark mode, with screenshots of every page taken by the Playwright library from a temporary spec (the Playwright MCP server isn't set up). They found, and I fixed, inputs that vanished on shaded table rows, the count tiles wrapping onto a second row, an unstyled number input in dark mode and the Configuration page's versions buried under its instructions:
  - numbers are right-aligned with their units in every table
  - every button is one of three styles
  - no panel has an outline or a one-edge border
  - a page refreshing for 10 seconds doesn't change the position of its header, tables or buttons
- [x] Every existing end-to-end test passes unchanged in what it checks

**As built:** the existing chips (`components/Chips.tsx`) already give every status a color and a word, so they are the status badges rather than a new `StatusBadge`. Buttons have one global style, with `secondary` and `danger` forms, in place of the six earlier per-form rules.
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 8: the live runs and the docs

Runs the brief's live checks after one `npm run seed`, with `npm run dev` and the default model, signed in with `HANDLER_PASSWORD`. Then it brings the docs up to date.

- [ ] **Two rounds.** Signed in as Dana Whitfield, two rounds are run from the Improvement page:
  - The first proposal is rejected with a reason, the next one approved, and the rest approved.
  - Each round shows on the page as it happens, through every stage.
  - Afterwards the rounds show the scores before and after, the verdict and the cost.
- [ ] **Configuration.** The Configuration page shows the versions and their diffs.
- [ ] **Langfuse.** Through Langfuse's API, each round's improver traces are found in one session.
- [ ] **Noise.** How far version 1's two held-out runs differed on each measure, reported beside the noise and the tolerance.
- [ ] **Dispatch.** A dispatch at N=25 on the current version, which records that version.
- [ ] **Sign-off.**
  - Signed in as Marcus Oyelaran, a payout waiting for sign-off can't be signed off, and the settings can't be changed.
  - Signed in as Dana Whitfield, the same payout is signed off and paid.
- [ ] **Design review.**
  - Screenshots are taken of every page in light and dark mode.
  - A fresh subagent reviews them once, as a senior product designer would, against `docs/BRAND.md` and point 8 of the brief.
  - Everything it finds is fixed.
- [ ] **Spend.** What the live checks spent, from the records and OpenRouter's key, which should be under $1 on GPT-6 Luna.
- [ ] **Docs.** These describe the product as it now is:
  - `docs/SPEC.md`: the approval limit as a setting, what the improver reads, sign-in, the improver and what the team needs to see
  - `docs/TECH_STACK.md`
  - `docs/PROCESS.md`: the new live runs and signing in for browser checks
  - `docs/CODE_STANDARDS.md`: rule 7, rule 8 (the improver's client and the dashboard's Supabase client), rule 9 and rule 13
  - `docs/STATUS.md`
  - `data/README.md`: `improvement.json`, `models.json` and the handlers' change
- [ ] Review checklist passed on the whole build's diff
- [ ] `npm run check` is green with `.env` moved out of the way

## Risks I'll watch

- **The Supabase Auth stand-in and `supabase-js`.** `signInWithPassword` expects a particular response: an access token, a refresh token, an expiry and a user. I'll check the installed `supabase-js` against the stand-in's answer before I build the specs on it.
- **The Decisions endpoint is in alpha.** I'll confirm that `server_url` takes `<origin>/api/v1`, that `retries` can be turned off, and that `usage.cost` is on the response, before relying on them.
- **Time per claim at N=25 is noisy in this build.** The swarm build measured 109 seconds a claim at N=25 against 33 at N=3, from waiting on the 4 connections, which is far more than Ed's 21.4 against 12.4. With a tolerance of 25% on time, a version could be rolled back for time alone. I'll keep the brief's 25 agents at once and report version 1's two held-out runs beside the tolerance. If time decides a verdict, I'll say so rather than change the setting.
- **HITL and the checkpoint after a restart.** I'll confirm that a paused `create_agent` resumes from a `PostgresSaver` in a new process with `Command(resume=...)`.
- **`ModelCallLimitMiddleware` and the round.** I'll confirm that its `thread_limit` counts across resumes on one thread, so the cap is for the whole round.
- **Grading holds a database connection** for up to 10 seconds while it finishes an evaluation, one of the backend's 4. I'll check that a dispatch running beside it isn't held up.
- **The Playwright MCP server** isn't set up in `.mcp.json`. The live checks need it, or I'll drive the browser with the Playwright library from scripts again and say so.
- **The cost of the live runs.**
  - Round 1's first evaluations, then three trial evaluations in each of the two rounds: 9 evaluations, 225 claim runs.
  - A dispatch at N=25.
  - The judge on about 225 claims, and the improver's own calls.
  - At this build's $0.0013 a claim, that's about $0.35 to $0.50, under the brief's $1.
