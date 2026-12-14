import { type APIRequestContext, expect, test } from "@playwright/test";

// The test stands in for the agent's runner: it starts a claim, records a
// failure, then starts it again, as `uv run -m agent` does after a failure.

async function send(request: APIRequestContext, path: string, data: object) {
  const response = await request.post(path, { data });
  expect(response.ok()).toBe(true);
}

const error = "429: Rate limit exceeded";

test("a failed claim shows its error and is worked again", async ({
  page,
  request,
}) => {
  const claim = "/api/claims/CLM-1021";
  await page.goto("/");
  const row = page.getByRole("row", { name: /CLM-1021/ });
  await expect(row.getByText("Waiting")).toBeVisible();

  await send(request, `${claim}/start`, { thread_id: "e2e-fail-1" });
  await send(request, `${claim}/steps`, {
    kind: "message",
    content: "First try.",
  });
  await send(request, `${claim}/failure`, { error, counts: true });
  await expect(row.getByText("Failed")).toBeVisible();

  await row.getByRole("link", { name: "CLM-1021" }).click();
  const heading = page.locator(".claim-heading");
  await expect(heading.getByText("Failed")).toBeVisible();
  await expect(
    page.getByText(`The agent's last run failed: ${error}.`, { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Send back to the agent" }),
  ).toHaveCount(0);

  await send(request, `${claim}/start`, { thread_id: "e2e-fail-2" });
  await send(request, `${claim}/steps`, {
    kind: "message",
    content: "Second try.",
  });
  await expect(heading.getByText("In progress")).toBeVisible();
  await expect(page.getByText(/last run failed/)).toHaveCount(0);
  const steps = page.getByRole("region", { name: "Agent at work" });
  await expect(steps.getByRole("heading", { level: 3 })).toHaveText([
    "Run 2",
    "Run 1",
  ]);
});
