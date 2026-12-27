import { expect, test } from "@playwright/test";
import { agentStarts, send } from "./api";
import { MARCUS, signInAs } from "./sign_in";

// These share the one open round, so they run in order.
test.describe.configure({ mode: "serial" });

const CHANGE = {
  instructions: "# UnderCover Agent\nRefer a claim when a document is missing.",
  model: "openai/gpt-6-luna",
  reasoning_effort: "low",
  reason: "Fewer wrongful approvals",
};

test("starting a round reaches the agent's service with who started it", async ({
  page,
  request,
}) => {
  await page.goto("/improvement");
  await expect(
    page.getByRole("heading", { name: "No round is open" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Start a round" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Start a round" })
    .click();
  await expect
    .poll(async () =>
      (await agentStarts(request)).filter((s) => s.path === "/api/rounds"),
    )
    .toEqual([{ path: "/api/rounds", body: { started_by: "Dana Whitfield" } }]);
});

test("a change played out through the API is approved on the page", async ({
  page,
  request,
}) => {
  const round = await send(request, "/api/rounds", {
    started_by: "Dana Whitfield",
  });
  const roundId = String(round.round_id);
  const proposal = await send(
    request,
    `/api/rounds/${roundId}/change-proposals`,
    CHANGE,
  );
  await page.goto("/improvement");
  const panel = page.getByRole("region", {
    name: "A change to the claim agent is waiting for approval",
  });
  await expect(panel.getByText("Fewer wrongful approvals")).toBeVisible();
  await expect(
    panel.getByLabel("Added: Refer a claim when a document is missing."),
  ).toBeVisible();
  await expect(
    page
      .getByRole("listitem")
      .filter({ hasText: "Change waiting for approval" }),
  ).toHaveAttribute("aria-current", "step");
  await panel.getByRole("button", { name: "Approve" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Approve" })
    .click();
  const path = `/api/proposals/${String(proposal.proposal_id)}/decision`;
  await expect
    .poll(async () =>
      (await agentStarts(request)).filter((s) => s.path === path),
    )
    .toEqual([
      {
        path,
        body: { decision: "approve", message: "", handler: "Dana Whitfield" },
      },
    ]);
});

test.describe("as Marcus Oyelaran", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("a handler who can't sign off over the limit sees the round but can't act", async ({
    page,
  }) => {
    await signInAs(page, MARCUS);
    await page.goto("/improvement");
    await expect(
      page.getByRole("region", {
        name: "A change to the claim agent is waiting for approval",
      }),
    ).toBeVisible();
    await expect(
      page.getByText(/so can't approve or reject the improver's proposals/),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Stop round" })).toHaveCount(
      0,
    );
  });
});
