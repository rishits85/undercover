import { type APIRequestContext, expect, test } from "@playwright/test";

// The test stands in for the agent's orchestrator, calling the API as it does.

async function send(
  request: APIRequestContext,
  method: "post" | "put",
  path: string,
  data: object,
) {
  const response = await request[method](path, { data });
  expect(response.ok()).toBe(true);
  return (await response.json()) as Record<string, unknown>;
}

test("the queue shows the run's to-do list as it fills in and is ticked off", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await expect(page.getByLabel("Current run")).toHaveCount(0);

  const run = await send(request, "post", "/api/runs", { cap: 2 });
  const todos = `/api/runs/${String(run.run_id)}/todos`;
  const items = ["CLM-1001: trip delay", "CLM-1002: baggage"];
  await send(request, "put", todos, {
    todos: items.map((text) => ({ text, status: "to_do" })),
  });
  const panel = page.getByLabel("Current run");
  await expect(panel.getByText("Capped at 2 claims")).toBeVisible();
  await expect(panel.getByText("To do", { exact: true })).toHaveCount(2);

  await send(request, "put", todos, {
    todos: [
      { text: items[0], status: "done" },
      { text: items[1], status: "in_progress" },
    ],
  });
  await expect(panel.getByText("Done", { exact: true })).toHaveCount(1);
  await expect(panel.getByText("In progress", { exact: true })).toHaveCount(1);

  await send(request, "put", todos, {
    todos: [
      { text: items[0], status: "done" },
      { text: items[1], status: "left_for_handler" },
    ],
  });
  await send(request, "post", `/api/runs/${String(run.run_id)}/finish`, {
    status: "finished",
    summary: "One claim decided, one left for a handler.",
  });
  await expect(
    panel.getByText("Left for a handler", { exact: true }),
  ).toBeVisible();
  await expect(
    panel.getByText("One claim decided, one left for a handler."),
  ).toBeVisible();
});

test("a claim that failed twice needs a handler", async ({ page, request }) => {
  const claim = "/api/claims/CLM-1022";
  for (const thread of ["e2e-twice-1", "e2e-twice-2"]) {
    await send(request, "post", `${claim}/start`, { thread_id: thread });
    await send(request, "post", `${claim}/failure`, {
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
  await send(request, "post", `${claim}/start`, { thread_id: "e2e-reads" });
  await request.get(`${claim}/documents/wording/sections/5`);
  await request.get(`${claim}/documents/manual/sections/9`);
  await page.goto("/claims/CLM-1023");
  const reads = page.getByRole("region", { name: "Read for this decision" });
  await expect(reads.getByRole("listitem")).toHaveText([
    "Wording section 5, Baggage and Personal Effects",
    "Manual section 9, Repeat claims",
  ]);
});
