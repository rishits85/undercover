import { expect, test } from "@playwright/test";
import { agentStarts, send } from "./api";

// The test stands in for the agent's service and the dispatcher, calling the
// API as they do.

test("starting an evaluation reaches the agent's service with the set, tiny and N", async ({
  page,
  request,
}) => {
  await page.goto("/scoreboard");
  await page.getByRole("combobox", { name: "Set" }).selectOption("held_out");
  await page.getByRole("checkbox", { name: /five tiny claims/ }).check();
  await page
    .getByRole("spinbutton", { name: "Claim agents at once" })
    .fill("5");
  await page.getByRole("button", { name: "Start an evaluation" }).click();
  await expect(
    page.getByText("Starting with 5 claim agents at once."),
  ).toBeVisible();
  await expect
    .poll(() => agentStarts(request))
    .toContainEqual({
      path: "/api/evaluations",
      body: { labelled_set: "held_out", tiny: true, concurrency: 5 },
    });
});

test("an evaluation played out appears on the scoreboard and opens to its claims", async ({
  page,
  request,
}) => {
  const run = await send(request, "/api/evaluations", {
    labelled_set: "evaluation",
    tiny: true,
    concurrency: 5,
    model: "openai/gpt-6-luna",
    reasoning_effort: "low",
    version: 1,
    round_id: 0,
  });
  const runId = String(run.run_id);
  const copies = (run.claims as { claim_id: string }[]).map((c) => c.claim_id);
  for (const copy of copies) {
    await send(request, `/api/claims/${copy}/start`, {
      thread_id: `e2e-${copy}`,
    });
    await send(request, `/api/claims/${copy}/decision`, {
      decision: "refer",
      payout: 0,
      section: "Section 1",
      reason: "A person should look at it.",
    });
  }
  await send(request, `/api/runs/${runId}/finish`, { status: "finished" });

  await page.goto("/scoreboard");
  const row = page.getByRole("row", {
    name: new RegExp(`Evaluation ${runId}`),
  });
  await expect(row.getByText("Finished")).toBeVisible();
  await expect(row.getByText("20%").first()).toBeVisible();
  await expect(row.getByText("$200.00")).toBeVisible();
  await expect(row.getByText("2.10")).toBeVisible();

  await row.getByRole("link", { name: `Evaluation ${runId}` }).click();
  await expect(
    page.getByRole("heading", { name: `Evaluation ${runId}` }),
  ).toBeVisible();
  await expect(page.getByText("4 of 5 claims missed.")).toBeVisible();
  await expect(page.getByLabel("Grade: 2.10")).toBeVisible();
  const claims = page.getByLabel("Claims");
  await expect(claims.getByText("Miss")).toHaveCount(4);
  await expect(claims.getByText("B 2.10")).toHaveCount(5);
  await expect(claims.getByRole("cell", { name: "Yes" })).toHaveCount(5);
  await claims.getByRole("link", { name: copies[0] }).click();
  await expect(page.getByText(/It never shows in the queue/)).toBeVisible();

  // The other specs work queue claims and dispatches at the same time, so this
  // counts the queue's own rows, not the latest dispatch's.
  await page.goto("/");
  await expect(
    page.getByLabel("Queue", { exact: true }).locator("tbody tr"),
  ).toHaveCount(25);
  for (const copy of copies)
    await expect(page.getByRole("link", { name: copy })).toHaveCount(0);
});
