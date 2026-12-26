# Plan: a swarm of claim agents and a scoreboard

## The request

`docs/SWARM.md` replaces the queue agent with a dispatcher that has no model. A dispatch works the queue with up to N claim agents at once: oldest claim first, problems put right, and a summary built from the records. A handler starts it from the dashboard. Every claim's tokens, cost and time are recorded against its run. A new Scoreboard page runs the agent on labelled sets and scores it with the measures from the labs. GPT-6 Luna becomes the default model.

SIDENOTE (from the brief): For consistency with the course, please read `labs/week2day4.ipynb` and build the dispatcher in the same style as the lab. Where the lab and this brief differ, follow the brief. Include this sidenote in your plan too.

**From the lab, the dispatcher keeps:**
- a `TypedDict` state with an `operator.add` reducer on `results`
- a `list_claims` node and a `fan_out` conditional edge that returns one `Send("work_claim", ...)` per claim
- a `work_claim` worker node with a `RetryPolicy`
- `max_concurrency` set to N in the config
- no model anywhere in the graph

**Where the brief differs from the lab:**
- **The claims come from the backend**, and the summary is built from its records. Nothing is collected in memory.
- **Each claim keeps its own thread and saver.** The worker doesn't run the claim agent inline.
- **The `RetryPolicy` retries only rate limits and timeouts**, and an `error_handler` catches whatever is left.
- **Langfuse:** each claim stays in its own session, tagged with its run, rather than one trace for the whole run.

The plan has six phases, in the brief's order: the default model with cost and time, the dispatcher, starting it from the dashboard, evaluations, the scoreboard, and the live runs with the docs. Each phase leaves `npm run check` green and is committed before the next starts. No code is written until you ask me to implement it.

## Where the brief doesn't match this build

The brief was written against Ed's build. In each case I follow its intent:

| The brief says | This build has | What I'll do |
|---|---|---|
| `backend/agent_service.py` | `backend/agent_client.py`, the backend's only way to reach the agent service | Keep `agent_client.py` and add the new calls to it |
| `backend/instructions/queue.md` | `backend/instructions_queue.md` | Delete that file |
| `e2e/run.spec.ts` | `e2e/harness.spec.ts`, whose first test is the to-do list | Replace that test with dispatch tests |
| "the four parts" in `docs/CODE_STANDARDS.md` | Ten modules listed in rule 9 | Add `agent/dispatcher.py`; remove `agent/orchestrator.py` |

## Decisions to review

These are the places where the brief leaves a choice. Tell me if you want any of them the other way.

1. **Out of credit, or the provider can't be reached.** These aren't the claim's fault, so I treat them like rate limits that have used up their retries. The claim stays in progress for the next dispatch, and the dispatch carries on with the others. Read literally, the brief would fail the claim, try it again and send it to a handler. A 402 would then put the whole queue in Needs a handler.
2. **"Tried once more in the same dispatch".** The worker works a failed claim again straight away, on a new thread, rather than in a second round after every claim has finished. A claim that fails again is left for a handler, as today.
3. **What a dispatch works, in this order:**
   - claims left in progress, including signed-off claims the service isn't already resuming
   - approvals decided but not paid
   - failed claims and waiting claims, oldest submitted first

   This build already puts failed claims back in the queue. I keep that, so a claim that failed once outside a dispatch gets its second try.
4. **Which agent worked a claim.** You asked for this column on 2026-12-04 and chose to wait for this build. Each dispatch numbers its claim agents from 1 to N: a worker takes a free number when it starts a claim and hands it back when it's done.
   - The queue page gets an **Agent** column showing who last worked the claim, such as "Dispatch 4, agent 2".
   - The run panel shows the agent on each of the dispatch's claims.
5. **Evaluation copy ids.** The copies need ids that still match the `CLM-` pattern every path checks. A copy is `CLM-<evaluation id><the original's number in 5 digits>`, so evaluation 7's copy of CLM-1001 is `CLM-701001`. The new id is written into the copy's record too, as the brief asks.
6. **Copies can't be sent back either.** The brief says nobody can sign a copy off. A send-back on a copy would put it in a queue no dispatch reads, so I refuse that too. A copy's page has neither form, and says which claim it copies and which evaluation it belongs to.
7. **Time per claim** is the backend's clock from the start to the end of each run of the claim graph, recorded in a `work` row. A wait for a sign-off falls between two runs of the graph, so it's left out on its own. Failed attempts are their own `work` rows, so they count towards their run.
8. **Cost** is `usage.cost` on each OpenRouter reply (`response_metadata["token_usage"]["cost"]`, as in the lab). Tokens come from LangChain's `usage_metadata`. A provider that reports no cost, such as Ollama, records $0.
9. **`uv run -m agent` without a claim id** prints a line saying to start a dispatch from the dashboard. `uv run -m agent CLM-1001` works one claim through the same harness function the dispatcher calls, with no run and no retries of its own. A claim it can't finish because of a rate limit stays in progress.
10. **The agent service runs with `--reload`.** The brief's restart test kills "uvicorn's reloader and its worker" on port 8002, so `dev:agent` gets `--reload --reload-dir agent`, like the backend.
11. **Waiting for a connection rather than failing.** Each process keeps at most 4 connections. The pools' waits are raised well above their 30-second defaults: SQLAlchemy's `pool_timeout` in the backend, and psycopg's pool `timeout` for the checkpointer. With 25 agents on 4 connections, a busy moment then makes an agent wait instead of failing.

## Design

### Default model, cost and time (phase 1)

- **`provider.py`:** OpenRouter's default becomes `openai/gpt-6-luna` with `reasoning_effort="low"`. `MODEL_NAME` still picks another model, with no reasoning effort. A new `provider.settings()` returns the model name and the effort, `"none"` when unset, for runs to record.
- **New tables:**
  - `model_calls`: claim, run (null for none), thread, model, input and output tokens, cost, time
  - `work`: claim, run, thread, agent number, started, finished
- **New operations** (every input required):

| Operation | Route | What it does |
|---|---|---|
| `record_model_call` | `POST /api/claims/{claim_id}/model-calls` | Body `{run_id, model, input_tokens, output_tokens, cost}`. `run_id` 0 means no run, like `cap` today |
| `start_work` | `POST /api/claims/{claim_id}/work` | Body `{run_id, agent}`. Stamps the start on the claim's current thread and returns the work id |
| `finish_work` | `POST /api/work/{work_id}/finish` | Stamps the end. A repeat is a 409 |

- **The claim graph:** its `agent` node records each reply's tokens and cost through `record_model_call`, taking the run from `ClaimContext`, which gains `run_id`.
- **The harness:** it wraps every run of the claim graph in `start_work` and `finish_work`, with the finish in a `finally`, so a failed or interrupted run still records its time.
- **`get_claim` gains `cost` and `seconds`**: the claim's totals across all its work. The scoreboard reads them per claim.

### The dispatcher (phase 2)

`agent/dispatcher.py` builds the dispatcher in the lab's style:

```
START -> list_claims --fan_out (one Send per claim)--> work_claim -> END
```

- **State:** `Dispatch(TypedDict)` holds `run_id`, `claims: list[str]` and `results: Annotated[list, operator.add]`.
- **`list_claims`** asks the backend, through `claims.py`'s rules (decision 3), and records the run's claims in the backend so the run panel can show them before they start.
- **`work_claim`** takes a free agent number from the run's numbers, held in the dispatcher's runtime context. Then it calls **`harness.run_claim(claim_id, run_id, agent)`**, the only place the dispatcher touches the claim agent, and returns the claim's outcome as its result.
  - Its `retry_policy` is `RetryPolicy(retry_on=(ModelRateLimitError, ModelTimeoutError), max_attempts=4)`, with the lab's backoff.
  - Its `error_handler` turns whatever is left into a result that leaves the claim in progress: retries used up, a 402, or an unreachable provider.
- **Config:** `max_concurrency=N`. The dispatcher has no checkpointer: each claim saves its own progress.
- **`run_dispatch(run_id, concurrency)`** runs the dispatcher, then asks the backend to finish the run. The backend builds the summary.

`harness.run_claim(claim_id, run_id, agent)` works one claim. It:
- **skips** a claim this process is already working, such as one the service is resuming after a sign-off, using a lock-guarded set in the harness
- **carries on** a claim with unfinished work, or starts it afresh on a new thread
- **lets `ModelRateLimitError`, `ModelTimeoutError`, a 402 and an unreachable provider through** without settling the claim, so a retry carries on from the last saved step
- **fails the claim** on any other error, then **works it again once** (decision 2)
- returns an outcome, which `claims.outcome` builds from the backend: the decision and payout, waiting for sign-off, failed, needs a handler, or still in progress

**One saver per claim run.** `checkpoints.py` keeps the process's shared `ConnectionPool` (at most 4 connections) and gives each claim run a new `PostgresSaver` on it. `PostgresSaver` holds a lock around every read and write, so one shared saver would make 25 agents take turns.

**Langfuse.** `trace_config` adds `langfuse_tags: ["dispatch-<id>"]` or `["evaluation-<id>"]` to each claim's metadata. Each claim keeps its own session.

**Runs in the backend.**
- `runs` gains `kind` (dispatch or evaluation), `concurrency`, `model`, `reasoning_effort`, and an evaluation's `labelled_set` and `tiny`. It loses `cap`.
- A new `run_claims` table holds each run's claims.

| Operation | Route | What it does |
|---|---|---|
| `create_dispatch` | `POST /api/dispatches` | Body `{concurrency, model, reasoning_effort}`. Called by the service |
| `add_run_claims` | `PUT /api/runs/{run_id}/claims` | Body `{claim_ids}`. The claims the dispatcher chose |
| `finish_run` | `POST /api/runs/{run_id}/finish` | Body `{status}`. Builds the summary from the records: approved, declined and referred counts, each payout waiting for sign-off, and each claim left for a handler or still in progress |
| `get_latest_dispatch` | `GET /api/dispatches/latest` | The latest dispatch with its claims (state, agent, started), its model cost and time, and its summary |
| `stop_unfinished_runs` | `POST /api/runs/stop-unfinished` | Marks any dispatch or evaluation still running as stopped. Called by the service when it starts |

`list_claims` gains `worked_by` on each claim, such as "Dispatch 4, agent 2", for the queue page's Agent column.

**What goes:**
- `agent/orchestrator.py`, the queue tools (`list_waiting_claims`, `write_todos`, `work_claim`, `finish_run`), `RunContext` and `ToolErrorMiddleware`
- `backend/instructions_queue.md`, and the `queue` half of `get_instructions`
- `save_todos`, the `todos` table, `TodoChip` and the to-do end-to-end test
- the run's `cap`
- `harness.py`'s own 429 backoff loop and `StopRun`, which the `RetryPolicy` and the error handler replace

Seeding drops the old `todos` table if it is there, which matters on Supabase.

### Starting a dispatch from the dashboard (phase 3)

**The agent service:**
- `start_dispatch`: `POST /api/dispatches` with body `{concurrency}`, 1 to 25. It answers 202 at once, or 409 while a dispatch or evaluation is running. Then it creates the dispatch through the backend and runs it in a background thread.
- One lock in the service allows one run at a time.
- At startup it calls `stop_unfinished_runs`.

**The backend:**
- `request_dispatch`: `POST /api/dispatch-requests` with body `{concurrency}`. It calls the service through `backend/agent_client.py` with N and writes nothing first.
- It passes on the service's 409 as "A dispatch or evaluation is already running".
- When the service can't be reached it answers 503: "The agent's service isn't running. Start it with npm run dev."

**The dashboard's queue page:**
- The run panel becomes a dispatch panel:
  - a number of claim agents from 1 to 25, starting at 3, and a Start button that shows the backend's refusal when there is one
  - the latest dispatch: its state, N, model, each claim with its state and agent number, model cost and time
  - its summary once it finishes
- The queue table gains the **Agent** column.
- The instructions page shows the claim agent's instructions alone.

**End-to-end:** the stand-in for the agent service on port 8003 gains `POST /api/dispatches` and `POST /api/evaluations`, recording the body.
- A test starts a dispatch on the dashboard and checks that the stand-in got N.
- A test plays a dispatch out through the API, as the to-do test did with a run, and checks the panel.

### Evaluations (phase 4)

**The answer key.** Seeding:
- stores the held-out claims in a `held_out_claims` table, out of the queue
- stores the handlers' decisions for both sets (decision, payout, reason, `tiny`) in an `answer_key` table

No claim operation reads either table. Only scoring reads `answer_key`. I will open `data/evals/` only to seed these and to work out the test's expected measures by hand.

**Copies.**
- `create_evaluation` (`POST /api/evaluations`, body `{labelled_set, tiny, concurrency, model, reasoning_effort}`) creates the evaluation and a waiting copy of each claim in the set. A copy takes the record from `data/` (`claims` for the evaluation set, `held_out_claims` for the held-out set) under its new id.
- `claims` gains `evaluation_id` and `copy_of`.
- `list_claims` leaves copies out, so the queue's counts never change and a dispatch never sees them.
- `sign_off_claim` and `request_rerun` refuse a copy with a 409.
- `get_evaluation_claims` (`GET /api/evaluations/{run_id}/claims`) is the dispatcher's list for an evaluation.

**Running one.**
- The service's `start_evaluation` (`POST /api/evaluations`, body `{labelled_set, tiny, concurrency}`) works like `start_dispatch`, under the same lock.
- The backend's `request_evaluation` passes it on.
- `run_evaluation(run_id, concurrency)` is the dispatcher graph with `list_claims` reading the evaluation's copies.
- When a copy's graph stops at `wait_for_sign_off`, the harness deletes the copy's thread from the saver and counts the copy as finished, held for sign-off. An evaluation that stopped partway shows as stopped.

**Scoring.** `get_evaluation` (`GET /api/evaluations/{run_id}`) and `list_evaluations` (`GET /api/evaluations`, newest first) score each evaluation from its own records against `answer_key`. A copy with no decision counts as a referral.

| Measure | How it's worked out |
|---|---|
| `decision_accuracy` | Share of claims where the agent's decision matches the handler's |
| `accuracy` | Share where the decision matches and the payout is within $1 |
| `cost_of_mistakes` | A wrongful decline $1,500; a wrongful approval its payout, paid or not; a needless referral $50; a wrong amount on a right approval the difference |
| `straight_through` | Share of claims not referred |
| Model cost per claim | The evaluation's model calls ÷ its claims |
| Time per claim | Its work time ÷ its claims |
| Run time | From the evaluation's start to its finish |

Each evaluation records its set, whether it was tiny, N, the model and the reasoning effort, and for each claim the agent's decision, payout and reason, with its cost and time.

### The scoreboard (phase 5)

- **`/scoreboard`** has a form to start an evaluation:
  - the set: the evaluation set or the held-out set
  - whole, or just its five `tiny` claims
  - N, from 1 to 25, starting at 3

  Below it, the evaluations newest first: date, set, N, model, effort, state and every measure.
- **`/scoreboard/:runId`** lists the evaluation's claims. The handler's decision and payout sit beside the agent's, with the agent's reason, cost and time. A miss is marked Raspberry with a "Miss" label, and each claim links to its page.
- The nav gains Scoreboard. Everything follows `docs/BRAND.md`.

## Code structure

| Module | Its one job | Phase |
|---|---|---|
| `agent/provider.py` | Which model, where it runs. Default GPT-6 Luna low; adds `settings()` | 1 |
| `agent/graph.py` | The claim graph. The `agent` node records tokens and cost | 1 |
| `agent/tools.py` | Every tool. `ClaimContext` gains `run_id`. Loses the queue tools and `RunContext` | 1, 2 |
| `agent/api.py` | The only backend client. Adds the new operations, loses `save_todos` | 1–4 |
| `agent/harness.py` | Runs the claim graph on one claim: `run_claim(claim_id, run_id, agent)`, `run_claim_graph`, `carry_on_claim`, with the work time | 1, 2, 4 |
| `agent/dispatcher.py` (new) | The dispatcher graph: `Dispatch`, `list_claims`, `fan_out`, `work_claim`, `run_dispatch`, `run_evaluation` | 2, 4 |
| `agent/orchestrator.py` | Deleted | 2 |
| `agent/checkpoints.py` | The process's pool and a saver for each claim run | 2 |
| `agent/tracing.py` | Langfuse: `trace_config` adds the run's tag | 2 |
| `agent/claims.py` | UnderCover's rules: what a dispatch works and in what order, and a claim's outcome | 2 |
| `agent/service.py` | The agent's web service: `health`, `resume_claim`, `start_dispatch`, `start_evaluation` | 3, 4 |
| `agent/__main__.py` | `uv run -m agent CLM-1001` only | 2 |
| `backend/database.py` | The tables: `model_calls`, `work`, `run_claims`, `held_out_claims` and `answer_key`, the new `runs` and `claims` columns, and the seed | 1, 2, 4 |
| `backend/main.py` | The routes | 1–4 |
| `backend/scoring.py` (new) | Scores an evaluation from its claims and the answer key | 4 |
| `backend/models.py` | Request and response shapes | 1–4 |
| `backend/agent_client.py` | The backend's only way to reach the agent service. Adds `start_dispatch` and `start_evaluation` | 3, 4 |
| `dashboard/src/components/DispatchPanel.tsx` (replaces `CurrentRun.tsx`) | Starts and shows a dispatch | 3 |
| `dashboard/src/pages/ScoreboardPage.tsx`, `EvaluationPage.tsx` (new) | The scoreboard and one evaluation | 5 |
| `dashboard/src/api.ts` | The only dashboard client | 3–5 |
| `e2e/agent_stand_in.ts`, `e2e/api.ts` | The stand-in records dispatch and evaluation starts | 3, 5 |

## Phases

### Phase 1: the default model, and cost and time for every claim

Builds the new default model, `provider.settings()`, the `model_calls` and `work` tables, `record_model_call`, `start_work` and `finish_work`, the recording in the graph and the harness, and `cost` and `seconds` on `get_claim`.

- [x] Provider tests:
  - the default is `openai/gpt-6-luna` with `reasoning_effort="low"`
  - with `MODEL_NAME` set, the model is that one with no reasoning effort, and `settings()` reports the effort as `"none"`
- [x] Backend tests:
  - a model call and a work span are recorded with their run, or with none when `run_id` is 0
  - the inputs are validated: tokens 0 or more, cost finite and 0 or more, model name at most 200 characters, and unknown fields refused
  - `finish_work` twice gets a 409
  - `get_claim` totals cost and seconds across runs
- [x] Stub-model tests:
  - each model reply's tokens and cost, from `usage_metadata` and `token_usage.cost`, are recorded with the claim, its thread and its run
  - a claim that waits for a sign-off records two work spans, before and after, and their total leaves out the wait
  - a failed run still records its work span
- [x] The API-rules test passes with the new operations
- [x] Review checklist from `docs/PROCESS.md` passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 2: the dispatcher in place of the queue agent

Builds `agent/dispatcher.py`, the new `harness.run_claim`, a saver per claim run, the Langfuse tags, the run tables and operations, and the summary. Removes the queue agent, its tools, middleware and instructions, the to-do list, the cap, and `uv run -m agent` without a claim id.

- [x] Dispatcher tests, on stub models:
  - **N at once:** a stand-in for the claim that counts how many are running finds never more than N, at N = 1, 3 and 5
  - **Order:** in-progress claims first, then unpaid approvals, then waiting and failed claims oldest submitted first
  - **Rate limits:** a claim whose model raises `ModelRateLimitError` once carries on from its last step on the same thread, with the attempt count unchanged and one decision
  - **Retries used up:** a claim that keeps raising it stays in progress, and the dispatch finishes the others
  - **A failure:** a claim that fails with another error fails and is worked again once, on a new thread, in the same dispatch. If it fails again it needs a handler
  - **Out of credit:** a 402 leaves the claim in progress and doesn't stop the dispatch
  - **A claim being resumed is skipped:** a claim the process is already resuming after a sign-off isn't worked again
- [x] Each claim run gets its own saver on one shared pool: a test checks the saver differs between two claims and the pool is the same
- [x] The summary is built from the records, with no model. A test plays out approvals, a decline, a referral, a held payout, a claim needing a handler and one still in progress, and checks the summary names each
- [x] Each claim's Langfuse config carries `langfuse_tags: ["dispatch-<id>"]` and keeps its session
- [x] `grep` finds no `orchestrator`, `write_todos`, `save_todos`, `todos` or `instructions_queue` in `agent/`, `backend/` or `dashboard/src`, outside the seed's drop of the old table
- [x] `uv run -m agent` without a claim id prints the line pointing to the dashboard, and `uv run -m agent CLM-1001` still works one claim (stub-model test)
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 3: starting a dispatch from the dashboard

Builds `start_dispatch` in the service, with the run lock and the stop at startup, `request_dispatch` in the backend, the dispatch panel, the Agent column, the claim-only instructions page and the end-to-end tests. `dev:agent` gains `--reload`.

- [x] Service tests:
  - `start_dispatch` answers 202 and runs the dispatcher in the background
  - a second start while one is running gets 409
  - N outside 1 to 25 gets 422
  - at startup, a dispatch left running is marked stopped
- [x] Backend tests:
  - `request_dispatch` passes N to the service (a recorder stands in for it) and writes nothing first
  - the service's 409 is passed on
  - an unreachable service gets 503 with "The agent's service isn't running"
- [x] Vitest:
  - the panel starts at 3, allows 1 to 25 and shows a refusal
  - it shows a dispatch's claims with their states and agent numbers, its model cost and time, and its summary when finished
  - the queue table shows the Agent column
  - the instructions page shows the claim instructions alone
- [x] e2e:
  - starting a dispatch at N=7 on the dashboard reaches the stand-in on port 8003 with `{"concurrency": 7}`
  - a dispatch played out through the API shows its claims, cost, time and summary in the panel
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 4: evaluations

Builds the `held_out_claims` and `answer_key` tables, `create_evaluation`, the copies and the refusals on them, `get_evaluation_claims`, `start_evaluation` and `request_evaluation`, `run_evaluation`, the handling of held copies, and `backend/scoring.py` with `get_evaluation` and `list_evaluations`.

- [x] Backend tests:
  - creating an evaluation of each set, whole and tiny, makes the right copies with new ids written into their records
  - `list_claims` and the queue's counts are the same before and after
  - `get_claim` on a copy holds nothing from the handlers' decisions: none of the answer key's reasons, references or payouts appear in its JSON
  - a sign-off and a send-back on a copy get 409
- [x] Scoring test: a hand-made evaluation of five copies, with decisions chosen to cover each kind of mistake and a copy with no decision, gives measures matching ones worked out by hand in the test
- [x] Stub-model tests:
  - an evaluation runs through the same dispatcher, and its claims carry the tag `evaluation-<id>`
  - a copy held for sign-off counts as finished and its saved thread is gone from the saver
  - the queue is unchanged
  - an evaluation stopped partway shows as stopped
- [x] Service and backend tests: `start_evaluation` shares the one-run lock with `start_dispatch`, and `request_evaluation` passes the set, tiny and N on
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 5: the scoreboard

Builds `/scoreboard` and `/scoreboard/:runId`, the nav link, and the copy's claim page without the sign-off and send-back forms.

- [x] Vitest:
  - the start form sends the set, tiny and N
  - the list shows evaluations newest first with every measure
  - an evaluation's page shows the handler's decision and payout beside the agent's, marks the misses, and links each claim
  - a copy's claim page has no sign-off or send-back form and names the claim it copies
- [x] e2e:
  - starting an evaluation on the scoreboard reaches the stand-in with the set, tiny and N
  - an evaluation the test plays out through the API, creating it and deciding its copies as the agent would, appears on the scoreboard with its measures, and opens to its claims
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 6: the live runs and the docs

Runs the brief's live checks after one `npm run seed`, with `npm run dev` and the default model, through the Playwright MCP server. Then it brings the docs up to date.

- [x] **Stop partway.** A dispatch at N=3 is started on the dashboard and stopped partway with `kill -9` on every process listening on port 8002 (`lsof -ti tcp:8002`). That makes `npm run dev` stop the others. Then `npm run dev` starts again.
- [x] **N=25.** A dispatch then carries on the claims left in progress as the same attempts, with unchanged attempt counts and threads and one decision each. It works the rest 25 at once, as the claims' start times show.
- [x] **Time.** The N=25 run takes well under the sum of its claims' times. Each claim worked from the start takes about as long as the claims did at N=3, or I report where the time goes, keeping to 4 connections.
- [x] **Sign-off.** Claims held for sign-off wait, and a sign-off still pays within five seconds.
- [x] **Connections.** No claim fails for want of a database connection. During the dispatch, `pg_stat_activity` shows 12 or fewer connections whose user is postgres, through the Supabase MCP server.
- [x] **Evaluations.** An evaluation of the evaluation set at N=25, and one of the held-out set's five tiny claims at N=5, appear on the scoreboard with every measure. The queue page's counts are the same before and after.
- [x] **Langfuse.** Through Langfuse's v2 observations API, the N=25 dispatch's claims are found together by its tag.
- [x] **Docs.** These describe the product as it now is:
  - `docs/SPEC.md`: working the queue, and what the team needs to see. Its Rules are unchanged
  - `docs/TECH_STACK.md`
  - `docs/PROCESS.md`: these runs replace the five-claim cap
  - `docs/CODE_STANDARDS.md`: rules 9, 10 and 13
  - `docs/STATUS.md`
- [x] Review checklist passed on the whole build's diff
- [x] `npm run check` is green with `.env` moved out of the way

## What the build found

- **LangGraph 1.2.12's `error_handler` didn't catch an error when claims worked in parallel**: the handler ran, then the error stopped the graph anyway. LangGraph 1.3.6 fixes it, so the project now uses 1.3.6, and the dispatcher keeps the brief's `RetryPolicy` and `error_handler`.
- **The backend deadlocked on the first N=25 dispatch.** Every one of FastAPI's 40 threads was waiting in SQLAlchemy's pool for one of 4 connections, so the 4 requests holding them never got a thread to finish on. A request now waits at an async gate sized to the pool, without holding a thread, and a test holds 60 requests at once to 4 connections. Supabase was seeded a second time so the live runs could start clean, so "after one `npm run seed`" holds only from that second seed.
- **The Playwright MCP server wasn't set up**, so the browser checks were driven with the Playwright library from scripts.
- **Time per claim at N=25** was 109 seconds against 33 at N=3. The model wasn't the cause: model calls took less time per claim at N=25. The time went to waiting for the 4 backend and 4 checkpointer connections, each request costing several 24 ms round trips to Supabase, with the dispatch panel's 1.8-second request polled every 2 seconds. The limit stayed at 4.
- **Run ids start again after a reseed**, so a Langfuse tag such as `dispatch-2` can match two runs; the check filtered by the dispatch's start time.
- **The run tag** is `dispatch-<id>` or `evaluation-<id>`, as planned. The harness takes the claim, the run, the agent number and the tag (`run_claim(claim_id, run_id, agent, run_tag)`).

## Risks I'll watch

- **`error_handler`'s inputs.** I'll confirm what the installed LangGraph hands a node's `error_handler`, so it can name the claim it leaves in progress.
- **OpenRouter's cost field.** I'll confirm `usage.cost` arrives on GPT-6 Luna's replies through `ChatOpenAI`, as in the lab, before relying on it.
- **25 agents on 4 connections.** If a claim at N=25 is clearly slower than at N=3, I'll measure where the time goes (the backend's pool, the checkpointer's pool, or OpenRouter) and report it, without raising the connection limit.
- **The Playwright MCP server** wasn't set up in the last session. The live checks need it, or I'll drive the browser with the Playwright library from a script again and say so.
- **Cost of the live runs.** Two dispatches over the queue and two evaluations (30 claims) on GPT-6 Luna. That's about 55 claim runs, a few cents each.
