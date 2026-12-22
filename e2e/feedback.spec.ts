import { type APIRequestContext, expect, test } from "@playwright/test";
import { send } from "./api";

// A handler sends a paid claim back from the page. The test stands in for the
// agent on both runs by calling the API, as in agent.spec.ts.

async function work(
  request: APIRequestContext,
  run: string,
  payout: number,
  paid: number,
) {
  const claim = "/api/claims/CLM-1013";
  await send(request, `${claim}/start`, { thread_id: run });
  await send(request, `${claim}/steps`, {
    kind: "message",
    content: `Worked on ${run}.`,
  });
  await send(request, `${claim}/decision`, {
    decision: "approve",
    payout,
    section: "Section 3, Trip Delay",
    reason: `The delay is covered for ${String(payout)} dollars.`,
  });
  await send(request, `${claim}/payment`, { amount: paid });
}

test("a handler sends a claim back and the agent works it again", async ({
  page,
  request,
}) => {
  await work(request, "e2e-run-1", 150, 150);
  await page.goto("/claims/CLM-1013");
  const heading = page.locator(".claim-heading");
  await expect(heading.getByText("Decided")).toBeVisible();

  const form = page.getByRole("region", { name: "Send back to the agent" });
  await form
    .getByRole("combobox", { name: "Handler" })
    .selectOption({ label: "Priya Raman" });
  await form
    .getByRole("textbox", { name: "Feedback" })
    .fill("The customer also paid for meals during the delay.");
  await form.getByRole("button", { name: "Send back to the agent" }).click();

  await expect(heading.getByText("Waiting")).toBeVisible();
  await expect(heading.getByText("Sent back")).toBeVisible();
  await expect(page.getByText(/Sent back to the agent/)).toBeVisible();
  await expect(form).toHaveCount(0);

  await page.goto("/");
  const row = page.getByRole("row", { name: /CLM-1013/ });
  await expect(row.getByText("Sent back")).toBeVisible();
  await page.goto("/claims/CLM-1013");

  await work(request, "e2e-run-2", 200, 50);
  await expect(heading.getByText("Decided")).toBeVisible();
  await expect(heading.getByText("Sent back")).toHaveCount(0);

  const decision = page.getByRole("region", { name: "Decision" });
  await expect(decision.getByText("$200.00")).toBeVisible();
  await expect(
    decision.getByText("Paid $50.00", { exact: true }),
  ).toBeVisible();
  await expect(
    decision.getByText("Paid $150.00 under an earlier decision"),
  ).toBeVisible();

  const history = page.getByRole("region", {
    name: "Earlier decisions and feedback",
  });
  await expect(
    history.getByText("The delay is covered for 150 dollars."),
  ).toBeVisible();
  await expect(history.getByText("Feedback from Priya Raman")).toBeVisible();

  const steps = page.getByRole("region", { name: "Agent at work" });
  await expect(steps.getByRole("heading", { level: 3 })).toHaveText([
    "Run 2",
    "Run 1",
  ]);
});
