# Plan: the agent's harness

## The request

`docs/HARNESS.md` asks the UnderCover Agent to organize its own work. Today our code feeds it one claim at a time, hands it the whole policy wording every time, and leaves a claim that fails partway stuck. From now on one run works the whole queue, the agent plans and tracks its work, a fresh subagent works each claim, the agent looks up the manual and the wording a section at a time, and failures put themselves right.

The plan builds this in six phases. Each one leaves `npm run check` green and is committed before the next starts. No code is written until you ask me to implement it.

## Decisions to review

These are the places where the brief leaves a choice. Tell me if you want any of them the other way.

1. **Our own agent, no new framework.** The orchestrator and the claim subagent are both LangChain `create_agent` agents, which we already use. The to-do list, the subagent hand-off and the checks are our own tools, not `deepagents`, which is in `pyproject.toml` for the labs only. We also write our own to-do tool instead of `TodoListMiddleware`, because that one has no "left for a handler" state and keeps the list in memory, where the dashboard needs it in the backend.
2. **The subagent is a tool.** The orchestrator has a `work_claim` tool. Calling it builds a new agent with its own empty message history and a new thread id, runs it on one claim, and returns one line to the orchestrator. The orchestrator's context only ever holds those lines, so its cost stays flat as the run goes on. The subagent's steps are recorded on the claim, as today.
3. **Checks live in code, not in a prompt.** The cap, the "failed twice" rule, the guard against missing a waiting claim and the stuck-claim cleanup are enforced by the harness and the backend. The instructions explain them to the model, but nothing depends on the model obeying.
4. **Failure states.** A first failure leaves the claim `failed`, which the orchestrator already treats as in the queue. The second failure in a row moves it to a new state, `needs_handler` ("Needs a handler"), which no run picks up again. A decision resets the count. `uv run -m agent CLM-1007` still works any claim by name, including one that needs a handler, and starts its count again.
5. **Reseed, no migration.** The new tables and columns come with a reseed (`uv run -m backend.seed`), as the brief's own test assumes.
6. **No parallel workers.** The orchestrator works one claim at a time. It chooses the order, which is what the brief asks, and a sequential run keeps the failure rules and the cap simple. Parallel work is for the swarm build.

## Design

### Documents the agent looks up

- The seed loads `data/claims_manual.md` beside `policy_wording.md` into a `documents` table, split on its `## N. Title` headings into sections. The wording has 12 sections and the manual 14. Seeding still never reads `data/evals/`.
- Two new read operations, both with required inputs only:

| Operation | Route | What it does |
| --- | --- | --- |
| `list_sections` | `GET /api/documents/{document}/sections` | The section numbers and titles of `wording` or `manual` |
| `get_section` | `GET /api/claims/{claim_id}/documents/{document}/sections/{number}` | One section's text. Records that the claim's agent read it |

- `get_section` takes the claim id so the backend can record the read. `get_claim` adds `reads`: document, section number, title and time, once per section per run. An unknown document or section is a 404.

### The agent

Two agents, one module each, sharing the model and the backend helpers in `agent/`.

**The claim subagent** (`agent/main.py`) has these tools: `get_claim`, `get_policy`, `get_claim_history`, `list_sections`, `get_section`, `record_decision`, `pay_claim`. Its instructions no longer include the wording. They tell it to read the claim, list the sections of both documents, read the ones it needs (the benefit's section, the general exclusions, section 10 on the payout, and the manual's sections on documents, interpretation and repeat claims), then decide and pay as before. The feedback rules stay. Its last message is one line: the decision and payout, or what went wrong.

**The orchestrator** (`agent/orchestrator.py`) has these tools:

| Tool | What it does |
| --- | --- |
| `list_waiting_claims` | The claims in the queue the run may still work: id, type, summary, amount, state and failure. Waiting and failed claims, not those that need a handler |
| `write_todos` | Replaces the run's to-do list. Each item has text and one state: `to_do`, `in_progress`, `done` or `left_for_handler` |
| `work_claim` | Hands one claim to a new claim subagent and returns its one line |
| `finish_run` | Saves the short summary for the handlers and ends the run, if the checks below pass |

`run_queue(cap)` creates the run, builds the orchestrator with a prompt that says its cap and what the checks are, and streams it. The cap comes from `uv run -m agent --limit 5`; with no `--limit` there is none. `uv run -m agent CLM-1001` skips the orchestrator and runs one claim subagent directly, as today.

### The checks the harness enforces

- **The cap.** The run counts the distinct claims it has started. `work_claim` on a new claim past the cap returns "The cap of 5 claims is reached" and starts nothing. A retry of a claim already started in this run is not a new claim. Claims past the cap stay `waiting`.
- **No stuck claims.** `work_claim` runs the subagent inside the existing `attempt()` wrapper, so any exception, a missing decision or Ctrl-C records `fail_claim` and the claim leaves `in_progress`. The tool turns the failure into a returned line, "CLM-1004 failed: <reason>", so one bad claim never stops the run. At the start of a run, any claim still `in_progress` is a leftover from a run that was killed, and the runner fails it with "The run was interrupted".
- **Retry, then a handler.** `fail_claim` counts consecutive failures: the first leaves the claim `failed`, and the second moves it to `needs_handler`. A failed claim shows again in `list_waiting_claims`, so the orchestrator retries it. The orchestrator marks a `needs_handler` claim's to-do item `left_for_handler`.
- **No double decision or payment.** Already true in the backend: `record_decision` needs `in_progress`, `start_claim` accepts only waiting or failed claims, and `pay_claim` returns 409 on a second payment. New: if a subagent decides an in-limit approval and then fails before paying, the claim is decided but unpaid. After every `work_claim` the runner pays such an approval with the amount the backend already holds, so the failure can't leave a decided claim unpaid, and a retry never decides again.
- **No missed claim.** `finish_run` refuses, and tells the model why, while (a) a claim this run started is still `failed` and not yet retried, or (b) fewer claims than the cap have been started and any are still waiting. The check reads the backend, not the model's memory. Once the checks pass, the summary is saved and the run is finished.
- **Stopping the whole run.** The batch-wide failures from the retries build still stop the run: a lasting 429, a 402 and an unreachable provider raise `StopBatch` out of `work_claim`, the run is finished as stopped with that message, and nothing is left in progress. The 429 backoff stays as it is.

### Backend: runs and to-do lists

New tables `runs` (id, cap, started and finished times, status `running`, `finished` or `stopped`, summary) and `todos` (run id, position, text, status, optional claim id). New operations, all with required inputs:

| Operation | Route | What it does |
| --- | --- | --- |
| `start_run` | `POST /api/runs` | Body `{cap}`, where 0 means no cap. Returns the run |
| `save_todos` | `PUT /api/runs/{run_id}/todos` | Body `{todos}`. Replaces the list. 422 for an unknown state |
| `get_latest_run` | `GET /api/runs/latest` | The most recent run with its to-do list and summary, or 404 when there has been none |
| `finish_run` | `POST /api/runs/{run_id}/finish` | Body `{status, summary}` |

`fail_claim` gains the counting rule above, with a required `counts` field that is false for a failure the agent retries at once, such as after a 429, and `get_claim` and `list_claims` show `failure` as before. `needs_handler` is a new status.

### Instructions

`backend/instructions.md` splits into `backend/instructions_queue.md` (how to run the queue) and `backend/instructions_claim.md` (how to work a claim). `get_instructions` returns both as `queue` and `claim`, and no longer appends the wording. I write them from the policy wording and the manual alone, and I won't open `data/evals/`.

### Model

`openrouter` defaults to `deepseek/deepseek-v4.1-flash` with low reasoning effort. `MODEL_NAME` still overrides it, and the other providers are unchanged.

### Dashboard

- The queue page gets a "Current run" panel above the table: the to-do items with their states (To do, In progress, Done, Left for a handler), the cap, and the summary once the run finishes. It refreshes every two seconds like the rest. No panel when there has been no run.
- `needs_handler` joins the state tiles, in Raspberry with the label "Needs a handler".
- The claim page gets a "Read for this decision" panel listing the wording and manual sections the agent read.
- The instructions page shows two read-only sections: "Running the queue" and "Working a claim".
- Colors for the to-do states come from `BRAND.md`: To do in Cerulean, In progress in Marigold, Done in Sea Green, Left for a handler in Raspberry.

## How the criteria are checked

API calls run against `npm run dev` on a freshly seeded database. Pages are checked in the browser with the Playwright MCP server at `http://localhost:5173`. Tests use a stub model and never call a model. Only the criteria marked "Live" use the real model, and each of those reseeds first and caps the run at five claims.

## Phase 1: Looking things up in the wording and the manual

Seed the manual, split both documents into sections, and add `list_sections`, `get_section` and the `reads` on a claim.

- [x] `uv run -m backend.seed` still prints the counts, and the database holds the manual and the wording split into sections
- [x] `curl -s localhost:8000/api/documents/manual/sections` lists 15 sections, starting with `1` "Purpose and scope". The same call for `wording` lists 12
- [x] `curl -s localhost:8000/api/claims/CLM-1001/documents/manual/sections/9` returns the text of "Repeat claims", and `get_claim` on CLM-1001 then lists it under `reads`, once, even after a second call
- [x] An unknown document, section or claim returns 404
- [x] pytest covers the splitting (every heading becomes a section, with no text lost) and each operation
- [x] The OpenAPI test passes with the new operations
- [x] `grep -rn evals backend agent dashboard/src` finds nothing
- [x] `npm run check` passes

## Phase 2: Runs, the to-do list and the failure rules

Add the runs and to-do tables and operations, and the failure counting with the `needs_handler` state.

- [x] pytest: `start_run` returns a running run with its cap, and `get_latest_run` returns it with an empty list, then 404 on a fresh database
- [x] pytest: `save_todos` replaces the list, keeps its order, and returns 422 for a state outside `to_do`, `in_progress`, `done`, `left_for_handler`
- [x] pytest: `finish_run` stores the status and summary, and the latest run shows them
- [x] pytest: `fail_claim` once leaves the claim `failed`. Starting it again and failing it a second time makes it `needs_handler`. `start_claim` on a `needs_handler` claim starts it again with its count reset, and a failure the agent retries at once (`counts` false, as after a 429) does not count
- [x] pytest: a decision resets the failure count, so a claim that failed once, then was decided and sent back, gets a new first failure
- [x] pytest: `pay_claim` twice returns 409 the second time, and `record_decision` on a decided claim returns 409
- [x] The OpenAPI test passes with the new operations
- [x] `npm run check` passes

## Phase 3: The claim subagent and the new default model

Build the claim subagent with the lookup tools, write its instructions and set the default model. `uv run -m agent CLM-1001` uses it.

- [x] A pytest test checks the subagent's tools are exactly `get_claim`, `get_policy`, `get_claim_history`, `list_sections`, `get_section`, `record_decision` and `pay_claim`, each named after a backend operation
- [x] Stub model test: the system prompt holds the claim instructions and does not hold the policy wording or the manual text
- [x] Stub model test: the stub lists the sections, reads section 3 of the wording and section 9 of the manual, decides and pays. The claim is `decided` and paid, its steps are recorded in order, and `get_claim` shows both reads
- [x] Stub model tests keep the existing cases: over the limit waits for sign-off, a decline and a referral are `decided` with no payment, and feedback and reruns still work
- [x] The provider tests pass with `deepseek/deepseek-v4.1-flash` and low reasoning effort as the OpenRouter default, and `MODEL_NAME` still overrides it
- [x] Live: after a reseed, `uv run -m agent CLM-1001` approves $420.00 with a reason of two or three sentences, and `curl -s localhost:8000/api/claims/CLM-1001` lists the sections it read, which is 11 of the 28 sections
- [x] `npm run check` passes

## Phase 4: The orchestrator and the checks

Build `run_queue`, its four tools, the cap, the checks and `uv run -m agent --limit N`. Replace `work_queue` and its tests.

- [x] Stub model test, a whole run: three waiting claims, a stub orchestrator that writes a to-do list, works each claim with a stub subagent, updates the list and finishes. The three claims are decided, the stored list shows every item `done`, and the run holds the summary
- [x] Stub model test, the cap: a run capped at 2 on three waiting claims. A third `work_claim` returns the cap message and starts nothing, the third claim is still `waiting`, and the run finishes cleanly
- [x] Stub model test, one failure doesn't stop the run: the subagent raises on the first claim. The orchestrator gets a "failed" line and works the second claim, and the first is `failed`, not `in_progress`
- [x] Stub model test, retry: the first claim fails once and is then worked again by the orchestrator and decided. It is `decided`, with two runs of steps on the claim page and one decision
- [x] Stub model test, failed twice: a claim whose subagent fails both times is `needs_handler`, its to-do item is `left_for_handler`, and the run still finishes
- [x] Stub model test, the missed-claim check: the stub calls `finish_run` with a waiting claim inside the cap, and the tool refuses with the claim id. After the stub works it, `finish_run` succeeds. A retry owed on a failed claim is refused the same way
- [x] Stub model test, no double payment: the subagent decides an approval and fails before paying. The claim is settled by the runner with one payment, and a retry returns 409 on starting and records no second decision
- [x] Stub model test, a leftover: a claim `in_progress` before the run starts is failed with "The run was interrupted" and then worked
- [x] Stub model tests for the stops: a 402, a lasting 429 and an unreachable provider each finish the run as `stopped` with the provider's message, and leave no claim `in_progress`
- [x] CLI test: `uv run -m agent --limit 5` runs five claims at most, `uv run -m agent` has no cap, and `uv run -m agent CLM-1001` runs the subagent alone
- [x] `npm run check` passes

## Phase 5: The dashboard

Show the to-do list and summary on the queue page, the new state, what the agent read on a claim, and the two sets of instructions.

- [ ] vitest covers the current-run panel in each to-do state, the summary, the panel's absence when there has been no run, the refresh while the run is going (with fake timers), the reads panel, the `needs_handler` tile and label, and the two instruction sections, against a stubbed `fetch`
- [ ] e2e: the test starts a run and saves a to-do list through the API. Without a reload, the queue page shows the items, then shows one `In progress` and one `Done` after the test updates the list, then the summary after it finishes the run
- [ ] e2e: a claim failed twice shows "Needs a handler" on the queue and its failure on the claim page
- [ ] e2e: a claim page lists the sections the test records as read
- [ ] Browser, `/` after a stubbed run: the panel shows each state with its brand color, checked with `browser_evaluate`, in light and dark mode
- [ ] Browser, `/instructions`: two sections, "Running the queue" and "Working a claim", with no text box, input or edit button
- [ ] Browser: screenshots in light and dark mode show rounded panels with no outlines, no one-edge borders and no gradients, and `browser_console_messages` shows no errors
- [ ] `npm run check` passes

## Phase 6: The documents and a live run

Update the documents and check the whole build with the real model.

- [ ] `docs/SPEC.md` moves the claims manual out of "Not for now", says decisions follow the manual as well as the wording, and describes the run's to-do list and summary, a claim that fails twice being left for a handler, and what the claim page shows of the sections read
- [ ] `docs/TECH_STACK.md` names the default model `deepseek/deepseek-v4.1-flash`, and describes the orchestrator and the claim subagent, both built on `create_agent`
- [ ] `docs/STATUS.md` describes what is built, the commands (`uv run -m agent`, `uv run -m agent --limit 5`, `uv run -m agent CLM-1001`), and the result of the live run
- [ ] Live: after `uv run -m backend.seed`, with `npm run dev` running, `uv run -m agent --limit 5` finishes by itself with a summary, and five claims are decided
- [ ] Live: `curl -s localhost:8000/api/claims` shows exactly the 20 other claims still `waiting`
- [ ] Live, in the browser, during the run: the to-do list appears, items move through In progress to Done, and the summary shows at the end. A claim's page lists the wording and manual sections it read
- [ ] Live: every approval over $1,000 is `waiting_for_sign_off` with no payment, and every other approval is paid exactly its payout
- [ ] `npm run check` passes, and I report the results

## Not in this plan

- Scoring the agent against `data/evals/`. I won't open it unless you ask.
- Working claims in parallel, and picking a run up from the middle after a crash. That needs durable state, which is a later build.
- Starting a run from the dashboard. Runs start from the command line, and the dashboard shows them.
- Changes to the rules in `SPEC.md`, including sign-off on payouts over $1,000.
