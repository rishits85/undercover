# Plan: retrying failed claims

## The request

When the agent fails on a claim, the next run of the queue should pick the claim up again, starting from the first one that failed, rather than leaving it stuck. A batch job should wait and retry when OpenRouter limits the rate of requests. Decisions made with the student:

- **429 (rate limited): wait and retry. 402 (out of credit): stop.** Waiting doesn't fix a 402, so the batch stops at once and says to top up.
- **Retry for about 15 minutes.** Back off 30 seconds, 1, 2, 4 and 8 minutes, or wait as long as OpenRouter's `Retry-After` header asks if it gives one, up to 8 minutes. After 5 retries the claim is Failed and the batch stops, since the claims after it would hit the same limit.
- **The batch job is a command:** `uv run -m agent`, run by hand, with no schedule.

The plan builds this in four phases. Each one leaves `npm run check` green and is committed before the next starts.

## Why claims get stuck today

`run()` calls `start_claim`, which moves the claim to In progress, and then works it. If the model call fails, `work_queue()` prints `failed` and moves on, but nothing is recorded. The claim stays In progress, the next run only looks at Waiting claims, and `start_claim` refuses anything that isn't waiting. A claim the agent finishes without recording a decision is stuck the same way.

## Design

### A Failed state

| State | Meaning | Label on screen |
| --- | --- | --- |
| `failed` | The agent's last run on the claim stopped with an error, or finished without a decision | Failed |

- A new operation, `fail_claim` (`POST /api/claims/{claim_id}/failure`, body `{error}`), moves a claim from In progress to Failed and stores the error. It returns 409 for a claim that isn't in progress and 422 for an empty error.
- `start_claim` accepts a Failed claim as well as a Waiting one. The retry is a new run with a new thread id, so the failed run's steps stay on the claim page as an earlier run.
- `get_claim` and `list_claims` add `failure`, the last error, which is cleared when the claim starts again.
- `fail_claim` is called by the runner, never by the model, so the agent's five tools don't change, just as with `start_claim`.

A run can't continue partway through, because the agent's memory of a run is in memory only. Every retry works the claim from the beginning. Continuing a run would need durable state, which is a later build.

### The queue run

`uv run -m agent` works every **Failed or Waiting** claim, in queue order. Since claims are worked in id order, it starts at the first claim that failed and carries on through the rest of the queue.

For each claim:

| What happens | What the runner does | The batch |
| --- | --- | --- |
| A decision is recorded | Prints it, as today | Carries on |
| The run finishes with no decision | `fail_claim` with "The agent finished without a decision" and prints `undecided` | Carries on |
| 429 from OpenRouter | `fail_claim`, prints `rate limited, retrying in 30s (retry 1 of 5)`, waits, starts the claim again | Retries the same claim |
| 429 after the 5th retry | `fail_claim`, prints `Rate limited: stopped at CLM-1007. Run again later to pick up from there.` | Stops |
| 402 from OpenRouter | `fail_claim`, prints `Out of OpenRouter credit: stopped at CLM-1007. Top up, then run again.` | Stops |
| Any other error | `fail_claim` with the error, prints `failed: ...` | Carries on |

- Stopping the run with Ctrl-C marks the claim being worked Failed with "Stopped by the user", then exits, so it is picked up next time.
- The count at the end includes failed claims, as it does today.
- `uv run -m agent CLM-1007` works one claim with the same rules, so it can retry a single failed claim.
- The 429 and 402 errors are the OpenAI client's `RateLimitError` and `APIStatusError` with status 402. `ChatOpenAI` re-raises a 429 as its own `OpenAIRateLimitError`, a subclass that keeps the response and its headers, and passes a 402 through unchanged. The client's own two quick retries stay on, and the backoff sits above them.
- The waits go through one `sleep` function, so the tests replace it and never wait.

### Claims already stuck

When this plan began, the student's database had 19 claims stuck In progress with no steps. A run had failed on every claim after CLM-1005, most likely because OpenRouter ran out of credit or limited the rate. Their database was updated in place, keeping its decisions: the new column was added, the view rebuilt, and those 19 claims marked Failed with "The run stopped before failures were recorded". A database seeded from scratch needs none of this.

### Dashboard

- The queue counts Failed claims, in Raspberry, the brand's color for alerts and the fifth status color.
- On a Failed claim's page, the decision panel says "The agent's last run failed: <error>. The next run of the agent picks it up again."
- A Failed claim can't be sent back with feedback, because it has no decision; it is retried as it is.

## Phase 1: The Failed state in the backend

- [x] pytest: `fail_claim` on an in-progress claim gives `failed` with the error; on a waiting or decided claim it returns 409; an empty error returns 422; an unknown claim returns 404
- [x] pytest: `start_claim` on a failed claim gives `in_progress` with the new thread id and clears `failure`; on a decided claim it still returns 409
- [x] pytest: `list_claims` and `get_claim` include `failure`
- [x] Walked through with curl: start `CLM-1001`, fail it, then `curl -s localhost:8000/api/claims` shows it `failed` with the error. Start it again with a new thread id, and its steps keep both thread ids
- [x] The OpenAPI test passes with the new operation, and the agent's tools are still the five
- [x] `npm run check` passes

## Phase 2: The queue picks up failed claims

- [x] Stub test: a run that raises leaves its claim `failed` with the error, and the queue carries on to the next claim
- [x] Stub test: a run that finishes without a decision leaves its claim `failed` with "The agent finished without a decision"
- [x] Stub test: with `CLM-1002` failed and `CLM-1001` and `CLM-1003` waiting, the queue works all three in id order and decides them
- [x] Stub test: decided, in-progress and waiting-for-sign-off claims are left alone
- [x] Stub test: `uv run -m agent CLM-1002` on a failed claim decides it
- [x] Stub test: Ctrl-C during a run leaves the claim `failed` with "Stopped by the user" and stops the run
- [x] `npm run check` passes

## Phase 3: Waiting on 429 and stopping on 402

- [x] Stub test: a model that raises 429 twice and then answers is retried after 30 and 60 seconds, the claim is decided, and the output shows both retries
- [x] Stub test: a 429 with `Retry-After: 5` waits 5 seconds, and with `Retry-After: 9999` waits 480
- [x] Stub test: a model that always raises 429 is retried 5 times with waits of 30, 60, 120, 240 and 480 seconds. Then the claim is `failed`, the batch stops before the next claim, and the output says where it stopped
- [x] Stub test: a 402 fails the claim, stops the batch at once with no wait, and says to top up
- [x] Stub test: each retry is its own run with a new thread id
- [x] Live: `MODEL_NAME=undercover/no-such-model uv run -m agent CLM-1006` leaves `CLM-1006` `failed` with OpenRouter's 400 error. Then `uv run -m agent CLM-1006` with the real model decides it. (An invalid key can't be used, because the agent loads `.env` over the environment. A full queue run would work every failed claim, so the live check stays on one claim.) On December 4, 2026: the failure was recorded as "400: ... not a valid model ID", and the rerun approved CLM-1006 for $425.00 under Section 7, Emergency Medical
- [x] `npm run check` passes

## Phase 4: The dashboard, end to end, and the docs

- [x] vitest: the queue counts Failed claims, a failed row shows the Failed chip, and a failed claim's page shows the error and no send-back form
- [x] e2e: a test starts and fails a claim through the API, the queue and the claim page show it Failed with the error without a reload, and after the test starts it again the page shows In progress and two runs
- [x] Browser: the Failed chip and the failure message in light and dark mode follow `BRAND.md`, with no console errors
- [x] `docs/STATUS.md` describes the Failed state, the retries and what the command prints
- [x] `npm run check` passes

The browser criteria were checked with a Playwright script against `npm run dev`, as no Playwright MCP server was connected. `docs/SPEC.md` and `docs/TECH_STACK.md` were updated too, at the student's request, with the needs behind feedback, reruns and retries.
