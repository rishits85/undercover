# Plan: handler feedback and reruns

## The request

A handler can give the UnderCover Agent feedback on a decided claim and send it back to be worked again with the new information. Decisions made with the student:

- **Rerun through the queue.** Sending a claim back moves it to Waiting with the feedback attached. The next `uv run -m agent` or `uv run -m agent CLM-1001` works it again. The backend never runs the agent or calls the model.
- **Any decided claim can be sent back**, including paid ones and approvals waiting for sign-off. A claim that is Waiting or In progress can't be.

The plan builds this in five phases. Each one leaves `npm run check` green and is committed before the next starts.

## Before phase 1

`npm run check` fails today on the nested `undercover/` folder at the repo root, a second copy of the project that is staged in git. Ruff checks it and finds 6 unformatted files. That folder has to be removed or unstaged and ignored first, with the student's agreement. The check's rules stay as they are.

## Design

### What a rerun keeps

Nothing is overwritten. Each pass of the agent over a claim is a **run**, with its own thread id, steps and decision. A rerun adds a run. Earlier decisions, payments and steps stay on record and appear on the claim page as history.

### Feedback

- A new `feedback` table: `feedback_id`, `claim_id`, `handler_id`, `handler_name`, `text`, `created_at`.
- Any handler can give feedback. Signing off a large payout still needs a handler who `can_approve_over_limit`.
- The agent reads the feedback through `get_claim`, which gains a `feedback` list. The agent gets no new tool, because the claim is already the first thing it reads.

### Decisions and payments become history

- `decisions` gets its own `decision_id` key in place of `claim_id`, so a claim can have several. `payments` gets a `payment_id` and the `decision_id` it pays.
- `claim_view` shows the latest decision and its payment, so the queue and `get_claim` keep their current shape.
- `get_claim` gains `earlier_decisions`, the replaced decisions oldest first, each with its payment if it had one.

### Paying a claim that was paid before

The rule for paid claims needs your review. When the agent approves a claim again, the backend pays only the **top-up**: the new payout minus everything already paid on the claim.

- `pay_claim` takes the top-up as its amount (422 for any other amount). When nothing is left to pay, it returns 409 "Claim CLM-1001 has already been paid $420.00", and the agent treats that as expected.
- The $1,000 sign-off rule applies to the new payout as a whole, as it does today. Signing off pays the top-up.
- If the new decision is a decline, a referral or a lower payout, no money is taken back. The decision panel shows "Paid $420.00 under an earlier decision" so a handler can follow up outside the system. The pilot makes no real payments, so this only shows the gap.

### API

| Operation | Route | What it does |
| --- | --- | --- |
| `request_rerun` | `POST /api/claims/{claim_id}/rerun` | Body `{handler_id, feedback}`. Records the feedback and moves a decided or waiting-for-sign-off claim back to waiting |

- `request_rerun` returns 409 for a claim that is waiting or in progress, 404 for an unknown handler, and 422 for empty feedback.
- `start_claim` already gives each run a new thread id. `record_decision` on a rerun adds a decision rather than failing on the old one.
- `get_claim` adds `feedback`, `earlier_decisions` and `amount_paid`, the total paid across all decisions.
- The OpenAPI test still holds: an `operation_id`, a one-line docstring and no optional inputs.

### Agent

- `run()` and `work_queue()` don't change. A claim that has been sent back is Waiting, so the queue picks it up.
- `backend/instructions.md` gains a section on feedback. If the claim has feedback from a handler, read it as new information from a colleague: facts they have checked, a document they have seen, or a point the last decision missed. Feedback can't override the policy wording. If feedback asks for something the wording doesn't allow, decide by the wording and say so in the reason. The section also covers paying only what is left to pay.
- Feedback is text a person typed and the agent reads it. Handlers are trusted staff and the pilot has no sign-in, so the plan adds no filtering. A check for hidden instructions is a later concern (the Week 3 security brief).

### Dashboard

- **Send back to the agent**: a panel on the claim page for a decided or waiting-for-sign-off claim. It has a handler picker, a feedback box and a "Send back to the agent" button. Errors from the backend show in the panel. After sending, the claim shows Waiting.
- **History**: a panel listing earlier decisions and each piece of feedback, in time order, so a handler can see why the decision changed.
- **Agent at work** groups steps by run, headed "Run 1", "Run 2" and so on, newest first.
- **Decision panel**: shows "Paid $X under an earlier decision" when money already paid doesn't match the current decision.
- The queue is unchanged. A sent-back claim shows Waiting like any other.

## Phase 1: Decision and payment history

Change the schema so a claim can hold several decisions and payments, with no change in behavior.

- [x] Every existing backend and agent test passes unchanged
- [x] `uv run -m backend.seed` still prints `Seeded 25 claims, 50 policies, 49 customers and 3 handlers into undercover.db`
- [x] `curl -s localhost:8000/api/claims/CLM-1001` has the same fields as before, plus `feedback: []`, `earlier_decisions: []` and `amount_paid: 0.0`
- [x] `npm run check` passes

## Phase 2: `request_rerun` and payments on a rerun

- [x] pytest covers `request_rerun`: 409 for waiting and in progress, 404 for an unknown claim or handler, 422 for empty feedback, and 200 for decided (approved, declined or referred) and waiting for sign-off
- [x] Walked through with curl: approve `CLM-1001` for 420.00 and pay it. Send it back with feedback from `HND-02`. It is `waiting`, with one feedback entry and one earlier decision paid 420.00
- [x] Start it again and approve 500.00. `pay_claim` with 500.00 returns 422, and with 80.00 returns 200. `amount_paid` is 500.0
- [x] On a rerun that approves 420.00 or less, `pay_claim` returns 409 "has already been paid $420.00"
- [x] A rerun approval of 1,350.00 is held for sign-off. Signing off with `HND-01` pays the top-up
- [x] Each run's steps carry their own thread id
- [x] The OpenAPI test passes with the new operation
- [x] `npm run check` passes

## Phase 3: The agent and feedback

- [x] `curl -s localhost:8000/api/instructions` includes the new feedback section
- [x] Stub model test: on a claim that was sent back, the `get_claim` result the model receives includes the feedback text
- [x] Stub model test: a rerun that approves a higher payout pays the top-up, and the claim is `decided`
- [x] Stub model test: a rerun that gets the 409 for an already-paid claim finishes without error
- [x] `uv run -m agent` works a sent-back claim along with the waiting ones
- [x] Live: refer-then-feedback. Find a claim the agent refers for a missing document, send it back saying the document has been checked, rerun it, and record whether the decision changes and how the reason uses the feedback. On December 4, 2026, with `openai/gpt-6-luna`: CLM-1017 was referred for a missing police report. Sent back with a handler's note that the report had been checked, it was approved for $420.00, and the reason said the handler-confirmed police report met the requirement
- [x] `npm run check` passes

## Phase 4: The dashboard

- [x] vitest covers the send-back form (sending, empty feedback, an error from the backend), the history panel, steps grouped by run, and the "Paid under an earlier decision" note
- [x] Browser: on a decided claim, the form sends the claim back and the page shows Waiting without a reload. The form doesn't appear on a waiting or in-progress claim
- [x] Browser: after a rerun, the history shows the earlier decision and the feedback, and the steps show Run 1 and Run 2
- [x] Browser: screenshots in light and dark mode follow `BRAND.md`, with no console errors
- [x] `npm run check` passes

The browser criteria were checked with a Playwright script against `npm run dev`, as no Playwright MCP server was connected. Steps are headed by run only once a claim has more than one run, so a claim worked once looks as before.

## Phase 5: End to end, and the docs

- [x] e2e: a test decides a claim through the API, sends it back from the page, works it again through the API, and sees the new decision, the history and two runs, without a reload
- [x] `docs/STATUS.md` describes feedback and reruns
- [x] `npm run check` passes
