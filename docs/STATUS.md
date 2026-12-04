# Status

The claims pilot in `docs/PLAN.md` is built: all six phases are done. Handler feedback and reruns in `docs/PLAN_FEEDBACK.md` are built: all five phases are done.

## Running it

- `npm run dev` starts the backend on port 8000 and the dashboard on http://localhost:5173.
- `uv run -m backend.seed` rebuilds the database from `data/`, putting every claim back in the queue.
- `uv run -m agent` works every waiting claim in queue order and prints each decision, then a count. `uv run -m agent CLM-1001` works one claim. Both use the real model through OpenRouter. A claim a handler has sent back is waiting, so either command works it again.

## Built

- `backend/`: SQLite database seeded from `data/` (never `data/evals/`), at `undercover.db` or the path in `UNDERCOVER_DB`, created on startup when missing. Read operations: `health`, `list_claims`, `get_claim`, `get_policy`, `get_claim_history`, `list_handlers`, `list_steps`, `get_instructions`. Workflow operations: `start_claim`, `record_step`, `record_decision`, `pay_claim`, `sign_off_claim`. A claim moves from waiting to in progress to decided, or to waiting for sign-off when an approval pays over the limit in `company.json`. `pay_claim` refuses such a payout with a 403 until a handler signs off, and signing off pays it. The agent's instructions are in `backend/instructions.md`, and `get_instructions` serves them followed by the policy wording. A test checks that every operation follows the API rules.
- Feedback and reruns: `request_rerun` takes a handler and their feedback, and sends a decided or waiting-for-sign-off claim back to waiting. Nothing is overwritten: each pass of the agent is a run with its own thread id and steps, and `get_claim` adds `feedback`, `earlier_decisions` (each with its payment) and `amount_paid`. On a rerun, `pay_claim` pays only the top-up, the new payout less everything paid before, and returns 409 when nothing is left to pay. The $1,000 sign-off rule applies to the new payout as a whole. No money is taken back when a rerun declines, refers or approves less. The agent's instructions explain how to use feedback: as new information that can't override the policy wording.
- `agent/`: `run(claim_id, thread_id)` starts the claim, fetches its instructions from the backend and works the claim with five tools named after backend operations: `get_claim`, `get_policy`, `get_claim_history`, `record_decision` and `pay_claim`. It records every tool call, tool result and message as a step. `work_queue()` runs it on each waiting claim, and reports a failed claim and moves on.
- `dashboard/`: the queue (`/`), with counts by state and a line per claim. A claim in full (`/claims/:claimId`), with its policy, earlier claims, the decision and payment, the agent's steps as it works, and a sign-off form for a held payout. On a decided or waiting-for-sign-off claim, a form sends it back to the agent with a handler's feedback, and a panel lists earlier decisions and feedback in time order. Once a claim has more than one run, its steps are grouped by run, newest first, and the decision panel shows anything paid under an earlier decision. The agent's instructions (`/instructions`), read only. The queue and a claim page refresh every two seconds. Styled to `BRAND.md` in light and dark mode.
- `e2e/`: tests of the three pages, the agent's steps appearing on a claim page, a handler signing off a held payout, and a handler sending a paid claim back and the claim being worked again. Playwright runs its own backend on port 8001 with `e2e/undercover.db`, and its own dashboard on port 5174, so it can run next to `npm run dev`.

## Last live run

On September 27, 2026, `uv run -m agent` with `openai/gpt-6-luna` worked all 25 claims in 2 minutes 47 seconds: 17 approve, 5 decline and 3 refer. Three approvals were over $1,000 and waited for sign-off (CLM-1003, CLM-1008 and CLM-1011), and every other approval was paid its payout. These decisions have not yet been scored against the handlers' decisions in `data/evals/`.

On December 4, 2026, the feedback loop was tried live on CLM-1017 with `openai/gpt-6-luna`. The agent referred it for a missing police report. A handler sent it back saying the report had been checked, and on the rerun the agent approved $420.00, saying in its reason that the handler-confirmed report met the requirement.
