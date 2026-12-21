# Plan: approvals that wait, and work that survives a restart

## The request

`docs/DURABLE.md` asks for five things before UnderCover moves to the cloud:

- the payout rules from `labs/week2day1_payout.py` in the backend, with a tool for the agent
- every claim traced in Langfuse
- the records on Supabase
- a claim agent that waits for a handler's sign-off and carries on after a restart
- a backend that never decides or pays anything twice

The claim agent becomes a hand-written LangGraph graph with a Postgres checkpointer. A small agent service picks a claim back up the moment a handler signs off.

SIDENOTE (from the brief): For consistency with the course, please read `labs/week2day3.ipynb` and build the solution in the same style as the lab. Where the lab and this brief differ, follow the brief.

From the lab, the graph keeps:

- a `TypedDict` state with `add_messages`
- plain node functions that return the parts of the state they change
- conditional edge functions named `after_...`
- LangGraph's prebuilt `ToolNode`
- `interrupt()` for the pause, and `Command(resume=...)` for the sign-off
- `PostgresSaver` on a connection with `autocommit=True`, `prepare_threshold=0`, `row_factory=dict_row` and a `search_path` option
- `durability="sync"`
- a payment step in a node of its own, because a node that is interrupted runs again from the top

Where the brief differs from the lab, the plan follows the brief:

- **The decision stays a tool.** The model still records its decision with `record_decision`, the backend's operation. The lab instead used a structured-output `decide` node. The brief removes only `pay_claim`.
- **The limit comes from the backend.** The graph learns whether a payout needs sign-off from the backend, and never compares against $1,000 itself.
- **Payments and sign-offs live in the backend.** They go in the backend's own tables, not in a table the graph writes.

The plan has six phases. The payout rules and the tracing come first, as the brief asks. Each phase leaves `npm run check` green and is committed before the next starts. No code is written until you ask me to implement it.

## Decisions to review

These are the places where the brief leaves a choice. Tell me if you want any of them the other way.

1. **The payout operation works on a claim.** It is `calculate_payout` at `POST /api/claims/{claim_id}/payout`. The backend takes the policy from the claim, so the tool can't work out a payout against another customer's policy. It fits the rule that a claim agent's tools take the claim from their context.
   - Every field of a line is required in the API, to follow the "no optional inputs" rule.
   - The tool's own schema keeps the lab's defaults (`quantity=1`, `nights=0`, `hours=0`) so the model can leave them out. The tool sends every field.
2. **"The same decision" means the same decision and payout.** When `record_decision` is called again with the same decision and payout as the one recorded, the backend returns the claim with a 200. The section and reason may be worded differently on a rerun of the step. A different decision or payout gets a 409, as today.
   - `pay_claim` works the same way. A repeat of the payment already made for the current decision returns the claim. Any other second payment is refused.
   - `pay_claim` now returns the claim, as the brief asks, rather than the payment.
3. **What "in progress" means after a sign-off.** A sign-off records the handler and the time on the decision and moves the claim from waiting for sign-off to `in_progress`, with no payment. The agent's `pay` node then pays the claim and moves it to `decided`.
   - A claim that is in progress and already has a decision is one waiting to be paid. It is never started again.
4. **Ctrl-C no longer fails a claim.** Today Ctrl-C marks the claim failed with "Stopped by the user". From now on Ctrl-C, a crash or a killed process leaves the claim in progress on its thread, and the next run carries it on.
   - Only an error (an exception) still fails the claim. The next attempt starts it afresh on a new thread, and the failure counts as today.
   - An error after the decision is recorded doesn't fail the claim, since that would let it be decided again. The claim is left for the next run to carry on and pay.
5. **"A queue run that was stopped is finished by the next run."** The queue agent stays on `create_agent` with no saved state, so I read this as two things:
   - The next `uv run -m agent` first carries on every claim the stopped run left unfinished.
   - It then closes the old run, if it is still `running`, as `stopped` with the summary "Stopped before it finished. Run N carried on its claims." Then it starts its own run.

   Claims that are carried on don't count against the new run's cap.
6. **Without `DATABASE_URL`, progress is held in memory.** The checkpointer is `PostgresSaver` on Supabase whenever `DATABASE_URL` is set, which it always is for a live run, since the agent loads `.env`.
   - Without it, as in the tests, the graph uses LangGraph's `InMemorySaver`. The tests "restart" by building a new graph on the same saver.
   - This keeps the tests off the network with no new dependency. The cost is that, without Supabase, work doesn't outlive the process.
7. **Connections.** Each process gets at most 4 connections:
   - the backend's SQLAlchemy pool: `pool_size=4`, `max_overflow=0`
   - the agent service's checkpointer pool: `max_size=4`
   - the `uv run -m agent` checkpointer pool: `max_size=4`

   That is 12 at most, the brief's limit, out of the 15 the free plan allows. The agent itself only reaches the database through its checkpointer. Everything else goes through the backend's API, as today.
8. **Tracing covers the claim graph only.** The brief asks for every claim to be traced, so each graph run on a claim is traced. The queue agent is not, since the brief doesn't ask for it. With no Langfuse keys in the environment, as in the tests, nothing is traced and no connection is made.
9. **`CODE_STANDARDS.md` names the new modules.** Rule 9 lists the agent's modules. I add `agent/graph.py`, `agent/checkpoints.py`, `agent/tracing.py` and `agent/service.py` to it, since the brief calls the service a part of the agent beside the others.

## Design

### The payout rules (phase 1)

`backend/payout.py` is the lab's `work_out_payout`, with two changes:

- It takes the approval limit as an argument, read from the `settings` table seeded from `data/company.json`, rather than a constant.
- It reads the plan limits from `data/plans.json`, as the lab does.

| Operation | Route | What it does |
|---|---|---|
| `calculate_payout` | `POST /api/claims/{claim_id}/payout` | Body `{benefit, lines, paid_by_others}`. Returns `{calculation, payout, needs_sign_off}` for the claim's policy |

How the inputs are checked:

- `benefit` and a line's `kind` are the lab's literals.
- A line has `description` (at most 500 characters), `amount` (finite, 0 or more), `quantity` (1 to 1,000), `kind`, `nights` (0 to 365) and `hours` (finite, 0 to 8,760).
- `lines` holds 1 to 100 lines.
- `paid_by_others` is finite and 0 or more.
- The body refuses unknown fields.

The claim agent gets a `calculate_payout` tool. Its instructions say to work out an approval's payout with it and record the payout it returns.

### Tracing (phase 2)

`agent/tracing.py` has one job: Langfuse.

- `trace_config(claim_id, thread_id)` returns the run config for one graph run: Langfuse's LangChain `CallbackHandler`, and the session id `"<claim_id> <thread_id>"` in the metadata the handler reads (`langfuse_session_id`). With no Langfuse keys it returns an empty config.
- The work before a sign-off and the work after it are separate graph runs on the same thread. Each becomes a trace in the same session.
- `flush_traces()` sends what is buffered before `uv run -m agent` exits.

### The database (phase 3)

`backend/database.py` moves to SQLAlchemy Core:

- The tables are defined once as `Table` objects.
- The `claim_view` view becomes one `select()` that `find_claim` and `list_claims` share.
- Every query in `backend/main.py` is a Core expression, so the same code runs on SQLite and Postgres.

How the engine is chosen and set up:

- `DATABASE_URL` set: Postgres through psycopg, with `search_path=undercover` set on the connection. No query names the schema.
- Otherwise: SQLite at `UNDERCOVER_DB` or `undercover.db`, as today.
- Engines are cached by URL, so the tests' per-test `UNDERCOVER_DB` keeps working.

Seeding and scripts:

- `seed()` creates the `undercover` schema if it is missing on Postgres, then drops and recreates UnderCover's tables. The checkpointer's tables in the same schema are left alone.
- The backend seeds itself on startup when the `claims` table is missing.
- `npm run seed` is `uv run --env-file .env -m backend.seed`, which seeds whichever database `.env` names.
- `npm run dev` starts the backend with `--env-file .env`.
- `uv run -m backend.seed`, the tests and Playwright never pass `.env`, so they stay on SQLite.

### Sign-off, payments and repeats (phase 4)

- **`sign_off_claim`** records who signed off and when on the decision. It moves the claim to `in_progress` and pays nothing.
  - It commits first. Then, in a background task, it calls the agent service through `backend/agent_client.py`.
  - The client is the backend's only way to reach the agent. Its address is `UNDERCOVER_AGENT`, or `http://127.0.0.1:8002`.
  - If the agent can't be reached, the backend logs one line and the sign-off stands.
- **`pay_claim`** returns 403 for a payout over the limit that hasn't been signed off, whatever calls it. A signed-off payment carries `signed_off_by` and `signed_off_at` from the decision.
- **Repeats**: as decision 2 above. When two payments race, the primary key on the decision refuses the second, so a claim is never paid twice.
- **`fail_claim`** refuses (409) a claim that already has a decision.
- The decision and the payment in `get_claim` gain `signed_off_by` and `signed_off_at`.
- **Dashboard**:
  - A signed-off claim shows as In progress, with "Signed off by Dana Whitfield" and the time on the decision.
  - The payment line reads "Paid $1,350.00, signed off by Dana Whitfield" with the time.
  - Nothing else on the dashboard changes.

### The claim graph (phase 5)

`agent/graph.py` builds the claim agent as a `StateGraph`.

State: `ClaimState(TypedDict)` holds:

- `messages` (with `add_messages`)
- `model_calls`
- `decision`, `payout`, `to_pay` and `held`, read from the backend after the agent finishes

Nodes:

| Node | What it does |
|---|---|
| `agent` | Calls the model with the claim tools bound, counts the call and records its message and tool calls as steps |
| `tools` | LangGraph's `ToolNode` over the claim tools. Its error handler hands a backend refusal to the model as the tool's result, and a tool-call wrapper records each result as a step. These replace `ToolErrorMiddleware` and the step recording |
| `read_decision` | Reads the claim from the backend: the decision, what is left to pay, and whether the backend is holding it for sign-off |
| `wait_for_sign_off` | `interrupt({claim_id, payout})`. Resumed with the handler who signed off |
| `pay` | `pay_claim` for what is left to pay, and a step recording it. Safe to run twice |

Edges:

- `after_agent`: to `tools` when the model asked for tools; to `END` once 30 model calls are used; otherwise to `read_decision`.
- `after_decision`: to `wait_for_sign_off` when the backend holds the claim; to `pay` when something is left to pay; otherwise to `END`.
- `tools` goes to `agent`, and `wait_for_sign_off` goes to `pay`.

How the graph runs:

- Context is `ClaimContext`, through `context_schema`, so the tools still take the claim from their context.
- The claim tools lose `pay_claim` and gain `calculate_payout`.
- Every invoke passes `durability="sync"` and the tracing config.

`agent/checkpoints.py` has one job: where progress is saved.

- `open_saver()` is a context manager. With `DATABASE_URL` it yields a `PostgresSaver` on a psycopg `ConnectionPool`: `max_size=4`, the lab's three connection settings, `search_path=undercover`, and the schema created if missing. It calls `setup()` once.
- Otherwise it yields an `InMemorySaver`.
- As built: the process opens its saver once (`uv run -m agent` and the service), and `checkpoints.saver()` returns it to the harness, rather than passing it through every harness function. The tests give each test a fresh in-memory saver.
- The synchronous saver is used throughout, for Windows.

`agent/harness.py` runs the graph:

- **`run_claim_graph(claim_id, thread_id)`** starts a claim on a new thread.
- **`carry_on_claim(claim_id)`** carries on a claim's thread from its last checkpoint.
  - If the thread is paused at `wait_for_sign_off` and the claim has been signed off, it resumes with `Command(resume={"handler": ...})`.
  - If the thread has no checkpoint yet, it starts it from the beginning on the same thread.
  - It never calls `start_claim`, so the attempt count and the thread stay as they were.
- **`attempt()`** fails a claim only on an error, and only when it has no decision. Ctrl-C leaves the claim as it is.
- **`carry_on_stopped_claims()`** runs at the start of every queue run. It carries on each claim that is in progress, and each approval that has a decision but wasn't paid. Then it closes a stopped run, as in decision 5. This replaces `fail_leftover_claims` and `claims.settle`.
- **`uv run -m agent CLM-1001`** carries on that claim when it has unfinished work, and otherwise works it afresh.

The claim agent's instructions change in two places:

- **The payout:** work out an approval's payout with `calculate_payout`.
- **What the system does after the decision:** it pays an approval itself, holds a payout over the limit until a handler signs off, and pays a rerun only the difference. The agent records its decision once and never pays.

The queue agent's instructions keep their rules. They add only that claims stopped earlier are carried on before the run starts.

### The agent service (phase 6)

`agent/service.py` is a small FastAPI app and the agent's entry point.

- `npm run dev` starts it as `dev:agent`: `uv run --env-file .env -m uvicorn agent.service:app --port 8002`.
- It opens its checkpointer once, at startup.
- It has two operations, each with an `operation_id`, a one-line docstring and no optional inputs:
  - `health` at `GET /api/health`
  - `resume_claim` at `POST /api/claims/{claim_id}/resume`. The id has a pattern. It returns 202 at once and carries on the claim in a background task with `carry_on_claim`.

`uv run -m agent` still runs on its own, without the service.

For the end-to-end tests:

- `e2e/agent_stand_in.mjs` is a stand-in for the service on port 8003. It records each `resume_claim` call and lists them on `GET /api/calls`.
- Playwright starts it beside its own backend, and gives that backend `UNDERCOVER_AGENT=http://127.0.0.1:8003`. The tests never reach the service that `npm run dev` starts.
- The stand-in's address is in `playwright.config.ts`. `e2e/api.ts` gets one helper, `agentCalls`.

## Code structure

| Module | Its one job | Phase |
|---|---|---|
| `backend/payout.py` (new) | UnderCover's payout rules, from the lab | 1 |
| `backend/main.py` | The API routes. Adds `calculate_payout`. Queries become SQLAlchemy Core. Sign-off, payment, decision and failure change in phase 4 | 1, 3, 4 |
| `backend/models.py` | Request and response shapes. Adds `PayoutRequest`, `PayoutLine` and `Payout`. Decision and payment gain the sign-off fields | 1, 4 |
| `backend/database.py` | The tables, the engine for SQLite or Supabase, and seeding | 3 |
| `backend/agent_client.py` (new) | The backend's only call to the agent service: `resume_claim(claim_id)` | 4 |
| `agent/tools.py` | Every tool. Adds `calculate_payout`, removes `pay_claim` | 1, 5 |
| `agent/api.py` | The only backend client. Adds `calculate_payout` | 1 |
| `agent/tracing.py` (new) | Langfuse: `trace_config`, `flush_traces` | 2 |
| `agent/graph.py` (new) | Builds the claim graph: `ClaimState`, the nodes, `after_agent`, `after_decision` and `build_claim_graph` | 5 |
| `agent/checkpoints.py` (new) | Where progress is saved: `open_saver` | 5 |
| `agent/harness.py` | Runs the claim graph on one claim: `run_claim_graph`, `carry_on_claim`, `run_claim`. Loses `claim_agent`, the claim agent's `ToolErrorMiddleware` and `fail_leftover_claims` | 2, 5 |
| `agent/orchestrator.py` (new, split from the harness) | Runs the queue agent: `carry_on_stopped_claims`, `run_orchestrator` | 5 |
| `agent/claims.py` | UnderCover's rules for a run. `settle` gives way to `claims_to_carry_on` | 5 |
| `agent/service.py` (new) | The agent's web service: `health`, `resume_claim` | 6 |
| `agent/__main__.py` | The command line. Opens the saver and carries on stopped claims before a queue run | 5 |
| `dashboard/src/components/DecisionPanel.tsx`, `api.ts` | The sign-off's handler and time | 4 |
| `e2e/agent_stand_in.mjs` (new), `e2e/api.ts` | The stand-in for the agent service, and `agentCalls` | 4 |

The `harness.py` change is a swap, not a second job: building the agent moves to `graph.py`, and the harness keeps running it. It passed 250 lines, so the queue agent's code moved to `agent/orchestrator.py`.

## Phases

### Phase 1: the payout rules and the payout tool

Builds `backend/payout.py`, the `calculate_payout` operation, `api.calculate_payout`, the `calculate_payout` tool, and the instruction change for the payout.

- [x] `uv run pytest backend/tests/test_payout.py` passes:
  - the lab's example (a $239.99 suitcase and three T-shirts for $74.97, less $100 paid by others, on POL-2201) gives the same payout and calculation as `work_out_payout` in the lab
  - an electronics line uses the Electronics Plus limit only when the policy has the add-on
  - cash is capped at $100
  - the deductible and the benefit maximum apply
  - `needs_sign_off` is true just above the limit in `settings` and false at it
- [x] Changing the limit in the seeded `settings` table changes `needs_sign_off`, which shows the limit comes from `company.json` and not from code
- [x] Each of these gets a 422 that doesn't echo the input: an unknown benefit or kind, a non-finite or negative amount, zero lines, an unknown field and a missing `quantity`. An unknown claim gets a 404
- [x] The API-rules test still passes with the new operation
- [x] A stub-model test: the claim agent calls `calculate_payout` and then `record_decision` with the payout it returned, and the tool takes the claim from its context
- [x] `test_structure.py` still finds no claim tool with a `claim_id` argument
- [x] Review checklist from `docs/PROCESS.md` passed on the phase's diff
- [x] `npm run check` is green

### Phase 2: tracing in Langfuse

Builds `agent/tracing.py` and passes its config to every claim agent run. In this phase that is still the `create_agent` claim agent; phase 5 moves it onto the graph.

- [x] `uv run pytest agent/tests/test_tracing.py` passes:
  - with no Langfuse keys, `trace_config` is empty and a stub-model claim run makes no Langfuse call
  - with keys set (fake values, the handler swapped out), the config holds the handler and the session id `"CLM-1001 <thread>"`
- [x] The test fixtures remove `LANGFUSE_*` and `DATABASE_URL` from the environment, as they already do for `MODEL_PROVIDER`
- [x] Live, on a scratch SQLite backend after a reseed: `uv run -m agent CLM-1001` works the claim. Through Langfuse's API, the session `"CLM-1001 <thread>"` has a trace with its model calls and the `calculate_payout` tool call
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 3: the records on Supabase

Moves the backend to SQLAlchemy Core, adds Supabase through `DATABASE_URL`, `npm run seed`, and `.env` for `npm run dev`. `sqlalchemy` moves into the main dependencies.

- [x] Every backend and agent test passes on SQLite, unchanged apart from fixtures, with no network
- [x] `grep` finds no `sqlite3` import and no hand-built SQL string in `backend/main.py`
- [x] `npm run seed` reports 25 claims, and so on, on Supabase. Through the Supabase MCP server, `list_tables` shows UnderCover's tables in the `undercover` schema and none in `public`. Running it a second time works too
- [x] With `npm run dev`, `curl http://127.0.0.1:8000/api/claims` returns 25 waiting claims from Supabase, and the dashboard's queue page shows them (checked with the Playwright MCP server)
- [x] `uv run -m backend.seed` with no `.env` loaded still seeds `undercover.db`
- [x] The engine's pool is at most 4 connections (`pool_size=4`, `max_overflow=0`)
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 4: sign-off, payments and repeats in the backend

Builds the backend changes in "Sign-off, payments and repeats", `backend/agent_client.py`, the dashboard's sign-off details, and the e2e stand-in.

Until phase 5, a signed-off claim waits in progress for an agent that can pay it.

- [x] Backend tests pass:
  - A sign-off records the handler and the time, moves the claim to `in_progress`, pays nothing, and calls `agent_client.resume_claim` once, after the sign-off is saved. A recorder stands in for the agent, and it reads the claim as already signed off.
  - A second sign-off gets a 409.
  - The sign-off stands when the agent can't be reached.
  - `pay_claim` over the limit gets a 403 before the sign-off, and pays after it with `signed_off_by` and `signed_off_at`.
  - Repeating the same payment returns the claim with one payment. A different amount gets a 409.
  - Repeating the same decision returns the claim with one decision. A different decision on a decided claim gets a 409.
  - `fail_claim` on a claim with a decision gets a 409.
  - Feedback reruns and top-ups still pass their tests.
- [x] Vitest: the decision panel shows the sign-off's handler and time on an in-progress claim, and on the payment line
- [x] e2e: a handler signs off on the dashboard. The claim shows In progress with the handler, the stand-in on port 8003 has one `resume_claim` call for that claim, and after the test pays the claim as the agent would, the page shows "Paid $1,350.00, signed off by Dana Whitfield"
- [x] `grep` finds no address for the agent outside `backend/agent_client.py` and the config
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 5: the claim agent as a LangGraph graph

Builds `agent/graph.py`, `agent/checkpoints.py` and the harness changes, removes `pay_claim` from the tools, and updates both sets of instructions.

- [x] `uv run pytest agent/tests/test_graph.py` passes, on a stub model and an in-memory saver:
  - **Under the limit:** approve, then `pay` pays once and the claim is decided. A decline and a referral pay nothing.
  - **The pause:** an approval over the limit stops at `wait_for_sign_off`. `get_state(...).next` is `("wait_for_sign_off",)`, the claim is waiting for sign-off, and nothing is paid.
  - **The sign-off:** after a sign-off, `carry_on_claim` resumes the thread and pays once, with the handler and the time. Running `carry_on_claim` again pays nothing more.
  - **Stopped partway:** the stub raises `KeyboardInterrupt` after `record_decision`, and also mid-way through the tools node. The claim stays in progress. `carry_on_claim`, on a new graph over the same saver, finishes it on the same thread with the attempt count unchanged and one decision.
  - **An error:** the stub raises an error before deciding. The claim is failed, and the next attempt starts on a new thread.
  - **The model-call limit:** a stub that never stops calling tools ends after 30 model calls and fails the claim.
  - **Refusals:** a backend refusal reaches the model as a tool result.
  - **Steps:** every message, tool call and tool result is recorded on the claim, and so are the wait and the payment.
- [x] Queue tests: a run first carries on a claim left in progress and a signed-off claim, then closes the stopped run and starts its own. Carried-on claims don't count against the cap
- [x] `CLAIM_TOOLS` no longer has `pay_claim` and has `calculate_payout`. The instructions mention neither paying nor the $1,000 figure as the agent's job, and give goals and rules, not steps
- [x] Live, after `npm run seed`, with `npm run dev`'s backend: `uv run -m agent CLM-1001` approves and pays through the graph. Through the Supabase MCP server, the thread's checkpoints are in `undercover.checkpoints`
- [x] Live kill test: `uv run -m agent --limit 1` is killed (Ctrl-C) after the claim's first few steps show on the dashboard. The claim stays In progress. The next `uv run -m agent --limit 1` carries it on with the same `thread_id`, the attempt count unchanged and exactly one decision
- [x] Review checklist passed on the phase's diff
- [x] `npm run check` is green with `.env` moved out of the way

### Phase 6: the agent service and the live run

Builds `agent/service.py`, adds `dev:agent` to `npm run dev`, adds `UNDERCOVER_AGENT`, `DATABASE_URL` and the Langfuse keys to `.env.example`, and brings the docs up to date.

- [x] `uv run pytest agent/tests/test_service.py` passes:
  - `resume_claim` returns 202 and runs `carry_on_claim` for that claim (swapped out)
  - an id that doesn't match the pattern gets a 422
  - both operations follow the API rules
- [x] `npm run dev` starts the backend, the dashboard and the agent service, and `curl http://127.0.0.1:8002/api/health` answers
- [x] **Live run.** After `npm run seed`, `uv run -m agent --limit 5` on the default model works five claims. A claim over the limit (such as CLM-1008) waits for sign-off.
- [x] **Sign-off on the dashboard.** Signed off through the Playwright MCP server, the claim shows In progress, then Paid within five seconds, with the handler and the time, with no `uv run -m agent` running.
- [x] **Connections.** During the live run, `SELECT count(*) FROM pg_stat_activity WHERE usename = 'postgres'` through the Supabase MCP server is 12 or fewer.
- [x] **Langfuse.** Through Langfuse's API, the held claim's session has traces from before and after the sign-off.
- [x] **When the agent is away.** A sign-off with the agent service stopped leaves the claim In progress. The next `uv run -m agent --limit 5` pays it first, with no new decision.
- [x] `docs/SPEC.md`'s "Working the queue" section describes the wait for sign-off and carrying on after a stop. Its Rules are unchanged.
- [x] `docs/TECH_STACK.md`, `docs/PROCESS.md` (`npm run dev`, `npm run seed` and live runs on Supabase), `docs/CODE_STANDARDS.md` rule 9 and `docs/STATUS.md` describe the product as it now is.
- [x] Review checklist passed on the whole build's diff
- [x] `npm run check` is green with `.env` moved out of the way

## What the build found

- **The Playwright MCP server wasn't set up** in the session that built this, so the browser checks in phases 3 and 6 drove the dashboard with the Playwright library from a script instead. Add the MCP server to repeat them that way.
- **Langfuse sessions in a queue run.** The first live run showed that a claim worked through the queue agent's `work_claim` tool became a child of that tool call. Langfuse's handler only sets the session on a root run, so the work before a sign-off had no session. Each claim's graph now runs in a fresh context, as a trace of its own, and a test covers it.
- **Langfuse Cloud removed its v3 traces API** on November 16, 2026, so sessions are read through `GET /api/public/v2/observations` with `session_id`.

## Risks I'll watch

- **Langfuse's session key.** The session goes in LangChain config metadata as `langfuse_session_id`. I'll confirm that key against the installed Langfuse version in phase 2, before relying on it.
- **`ToolNode`'s hooks.** I'll confirm that `handle_tool_errors` and `wrap_tool_call` in the installed LangGraph pass the runtime context to the tools. If they don't, `tools` becomes a small node function around `ToolNode`.
- **The Playwright MCP server.** Only the Supabase MCP server is in `.mcp.json`. The live checks in phases 3 and 6 need the Playwright MCP server, so I'll ask you to add it if it isn't set up.
