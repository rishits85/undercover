import { expect, test } from "@playwright/test";
import { agentStarts, send } from "./api";

// The test stands in for the agent's service and the dispatcher, calling the
// API as they do.

test("the queue shows a dispatch's claims, agents, cost and summary", async ({
  page,
  request,
}) => {
  await page.goto("/");
  const panel = page.getByLabel("Dispatch");
  await expect(panel.getByText("No dispatch has run yet.")).toBeVisible();

  const run = await send(request, "/api/dispatches", {
    concurrency: 2,
    model: "openai/gpt-6-luna",
    reasoning_effort: "low",
    version: 1,
  });
  const runId = String(run.run_id);
  await send(
    request,
    `/api/runs/${runId}/claims`,
    { claim_ids: ["CLM-1004", "CLM-1005"] },
    "put",
  );
  await expect(panel.getByText(`Dispatch ${runId}`)).toBeVisible();
  await expect(panel.getByText("Running")).toBeVisible();

  await send(request, "/api/claims/CLM-1004/start", { thread_id: "e2e-d1" });
  const work = await send(request, "/api/claims/CLM-1004/work", {
    run_id: run.run_id,
    agent: 2,
  });
  await send(request, "/api/claims/CLM-1004/model-calls", {
    run_id: run.run_id,
    model: "openai/gpt-6-luna",
    input_tokens: 1000,
    output_tokens: 50,
    cost: 0.0125,
  });
  await send(request, "/api/claims/CLM-1004/decision", {
    decision: "approve",
    payout: 186,
    section: "Section 4, Baggage Delay",
    reason: "The bag was 31 hours late.",
  });
  await send(request, "/api/claims/CLM-1004/payment", { amount: 186 });
  await send(request, `/api/work/${String(work.work_id)}/finish`, {});

  const row = panel.getByRole("row", { name: /CLM-1004/ });
  await expect(row.getByText("Approved")).toBeVisible();
  await expect(row.getByText("$0.0125")).toBeVisible();
  await expect(panel.getByText("$0.0125").first()).toBeVisible();

  await send(request, `/api/runs/${runId}/finish`, { status: "finished" });
  await expect(panel.getByText("Finished")).toBeVisible();
  await expect(
    panel.getByText(
      "Worked 2 claims: 1 approved, 0 declined and 0 referred. Not started: CLM-1005.",
    ),
  ).toBeVisible();

  const queueRow = page.getByRole("row", { name: /CLM-1004 Danielle/ });
  await expect(queueRow.getByText(`Dispatch ${runId}, agent 2`)).toBeVisible();
});

test("starting a dispatch on the dashboard reaches the agent's service with N", async ({
  page,
  request,
}) => {
  await page.goto("/");
  const panel = page.getByLabel("Dispatch");
  await panel
    .getByRole("spinbutton", { name: "Claim agents at once" })
    .fill("7");
  await panel.getByRole("button", { name: "Start a dispatch" }).click();
  await expect(
    panel.getByText("Starting with 7 claim agents at once."),
  ).toBeVisible();
  await expect
    .poll(() => agentStarts(request))
    .toContainEqual({ path: "/api/dispatches", body: { concurrency: 7 } });
});

test("a claim that failed twice needs a handler", async ({ page, request }) => {
  const claim = "/api/claims/CLM-1022";
  for (const thread of ["e2e-twice-1", "e2e-twice-2"]) {
    await send(request, `${claim}/start`, { thread_id: thread });
    await send(request, `${claim}/failure`, {
      error: "503: unavailable",
      counts: true,
    });
  }
  await page.goto("/");
  const row = page.getByRole("row", { name: /CLM-1022/ });
  await expect(row.getByText("Needs a handler")).toBeVisible();
  await row.getByRole("link", { name: "CLM-1022" }).click();
  await expect(page.getByText(/It failed twice/)).toBeVisible();
});

test("a claim page lists the sections the agent read", async ({
  page,
  request,
}) => {
  const claim = "/api/claims/CLM-1023";
  await send(request, `${claim}/start`, { thread_id: "e2e-reads" });
  await request.get(`${claim}/documents/wording/sections/5`);
  await request.get(`${claim}/documents/manual/sections/9`);
  await page.goto("/claims/CLM-1023");
  const reads = page.getByRole("region", { name: "Read for this decision" });
  await expect(reads.getByRole("listitem")).toHaveText([
    "Wording section 5, Baggage and Personal Effects",
    "Manual section 9, Repeat claims",
  ]);
});
