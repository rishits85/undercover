import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type {
  ConfigurationVersion,
  Proposal,
  RecipeVersion,
  Round,
  Scores,
  Settings,
} from "./api";
import { Refusal, marcus, signedInAs, stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const settings: Settings = {
  settings_id: 1,
  approval_limit: 1000,
  objectives: { accuracy: 0.6, grade: 1 },
  noise: {
    accuracy: 0.1,
    grade: 0.15,
    cost_per_claim: 0.15,
    seconds_per_claim: 0.15,
  },
  tolerance: {
    accuracy: 0.1,
    grade: 0.15,
    cost_per_claim: 1,
    seconds_per_claim: 0.25,
  },
  round_spending_limit: 0.5,
  improver_concurrency: 25,
  changed_by: "UnderCover",
  changed_at: "2026-12-27T09:00:00+00:00",
};

function scores(accuracy: number, grade: number | null): Scores {
  return {
    runs: 2,
    decision_accuracy: accuracy,
    accuracy,
    grade,
    cost_of_mistakes: 1600,
    straight_through: 0.9,
    cost_per_claim: 0.0012,
    seconds_per_claim: 12,
  };
}

const change: Proposal = {
  proposal_id: 4,
  round_id: 2,
  kind: "change",
  status: "waiting",
  reason: "Fewer wrongful approvals",
  instructions: "# Agent\nRefer when a document is missing.",
  model: "google/gemini-3.5-flash-lite",
  reasoning_effort: "minimal",
  recipe: null,
  model_before: "openai/gpt-6-luna",
  effort_before: "low",
  diff: [
    { kind: "same", text: "# Agent" },
    { kind: "removed", text: "Approve when covered." },
    { kind: "added", text: "Refer when a document is missing." },
  ],
  proposed_at: "2026-12-27T10:00:00+00:00",
  decided_by: null,
  decided_at: null,
  message: null,
};

const round: Round = {
  round_id: 2,
  thread_id: "round-2",
  recipe_version: 1,
  settings,
  base_version: 1,
  stage: "waiting_for_change",
  progress: 0,
  version_tried: null,
  reason: null,
  held_out_before: null,
  held_out_after: null,
  verdict: null,
  why: null,
  started_by: "Dana Whitfield",
  started_at: "2026-12-27T09:30:00+00:00",
  finished_at: null,
  stopped_by: null,
  cost: 0.0412,
  spending_left: 0.4588,
  evaluations_needed: { evaluation: 0, held_out: 0 },
  evaluations: [3, 4, 5],
  proposals: [change],
};

const finished: Round = {
  ...round,
  round_id: 1,
  stage: "finished",
  version_tried: 2,
  reason: "A rule for referrals",
  held_out_before: scores(0.6, 1.4),
  held_out_after: scores(0.76, 1.62),
  verdict: "kept",
  why: "accuracy improved",
  proposals: [
    {
      ...change,
      proposal_id: 1,
      round_id: 1,
      status: "rejected",
      decided_by: "Dana Whitfield",
      message: "Too broad",
    },
    {
      ...change,
      proposal_id: 2,
      round_id: 1,
      status: "approved",
      decided_by: "Dana Whitfield",
    },
  ],
};

const recipes: RecipeVersion[] = [
  {
    version: 2,
    text: "1. Read.\n2. Propose one rule.",
    reason: "Simpler",
    approved_by: "Dana Whitfield",
    approved_at: "2026-12-27T09:20:00+00:00",
    round_id: 1,
    current: true,
    diff: [{ kind: "added", text: "2. Propose one rule." }],
  },
  {
    version: 1,
    text: "1. Read.",
    reason: "The lab's first recipe",
    approved_by: "UnderCover",
    approved_at: "2026-12-27T09:00:00+00:00",
    round_id: null,
    current: false,
    diff: [],
  },
];

function showImprovement(routes: Record<string, unknown>) {
  const fetchMock = stubApi({ "GET /api/recipes": recipes, ...routes });
  render(
    <MemoryRouter initialEntries={["/improvement"]}>
      <App />
    </MemoryRouter>,
  );
  return fetchMock;
}

function posted(fetchMock: ReturnType<typeof stubApi>, path: string) {
  const [, init] = fetchMock.mock.calls.find(([p]) => p === path) ?? [];
  return init;
}

it("shows a round's stages with its evaluations counted", async () => {
  showImprovement({
    "GET /api/rounds": [
      { ...round, stage: "evaluating", progress: 2, proposals: [] },
    ],
  });
  const tracker = await screen.findByRole("list", {
    name: "Where the round has got to",
  });
  const current = within(tracker)
    .getAllByRole("listitem")
    .find((item) => item.getAttribute("aria-current") === "step");
  expect(current?.textContent).toBe("Evaluations 2 of 3");
  expect(screen.getByText(/Spent/).textContent).toContain("$0.0412");
});

it("shows a waiting change with the model before and after and the diff", async () => {
  showImprovement({ "GET /api/rounds": [round] });
  const panel = within(
    await screen.findByRole("region", {
      name: "A change to the claim agent is waiting for approval",
    }),
  );
  expect(panel.getByText("openai/gpt-6-luna")).toBeDefined();
  expect(panel.getByText("google/gemini-3.5-flash-lite")).toBeDefined();
  expect(panel.getByText("minimal")).toBeDefined();
  const diff = within(
    panel.getByRole("figure", { name: "Changes to the instructions" }),
  );
  expect(
    diff.getByLabelText("Added: Refer when a document is missing.").className,
  ).toContain("diff-added");
  expect(
    diff.getByLabelText("Removed: Approve when covered.").className,
  ).toContain("diff-removed");
  expect(diff.getByText("1 added")).toBeDefined();
});

it("approves a proposal after a confirmation", async () => {
  const fetchMock = showImprovement({
    "GET /api/rounds": [round],
    "POST /api/proposals/4/decision": { status: "accepted" },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("Approve this change?")).toBeDefined();
  expect(posted(fetchMock, "/api/proposals/4/decision")).toBeUndefined();
  fireEvent.click(dialog.getByRole("button", { name: "Approve" }));
  await vi.waitFor(() => {
    expect(posted(fetchMock, "/api/proposals/4/decision")?.body).toBe(
      JSON.stringify({ decision: "approve", message: "" }),
    );
  });
});

it("rejects a proposal only with a reason", async () => {
  const fetchMock = showImprovement({
    "GET /api/rounds": [round],
    "POST /api/proposals/4/decision": new Refusal(409, "A dispatch is running"),
  });
  const reject = await screen.findByRole("button", { name: "Reject" });
  expect(reject).toHaveProperty("disabled", true);
  fireEvent.change(
    screen.getByRole("textbox", { name: /Reason for rejecting/ }),
    {
      target: { value: " Too broad " },
    },
  );
  fireEvent.click(reject);
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", { name: "Reject" }),
  );
  expect((await screen.findByRole("alert")).textContent).toBe(
    "A dispatch is running",
  );
  expect(posted(fetchMock, "/api/proposals/4/decision")?.body).toBe(
    JSON.stringify({ decision: "reject", message: "Too broad" }),
  );
});

it("starts and stops a round after a confirmation", async () => {
  const fetchMock = showImprovement({
    "GET /api/rounds": [],
    "POST /api/round-requests": { status: "accepted" },
  });
  expect(
    await screen.findByText("No round has run yet. Start one above."),
  ).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Start a round" }));
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Start a round",
    }),
  );
  await vi.waitFor(() => {
    expect(posted(fetchMock, "/api/round-requests")).toBeDefined();
  });
  cleanup();
  const again = showImprovement({
    "GET /api/rounds": [{ ...round, stage: "improving", proposals: [] }],
    "POST /api/rounds/2/stop": { ...round, stage: "stopped" },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Stop round" }));
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Stop round",
    }),
  );
  await vi.waitFor(() => {
    expect(posted(again, "/api/rounds/2/stop")).toBeDefined();
  });
});

it("tells a handler who can't sign off over the limit why they can't act", async () => {
  showImprovement({
    "GET /api/me": signedInAs(marcus),
    "GET /api/rounds": [round],
  });
  expect(
    await screen.findByText(
      /Marcus Oyelaran can't sign off payouts over \$1,000.00, so can't start or stop a round/,
    ),
  ).toBeDefined();
  expect(
    screen.getByText(/so can't approve or reject the improver's proposals/),
  ).toBeDefined();
  expect(screen.queryByRole("button", { name: "Stop round" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
});

it("lists the rounds with their scores, verdict, decisions and cost, and charts them", async () => {
  showImprovement({ "GET /api/rounds": [finished] });
  const table = within(await screen.findByRole("region", { name: "Rounds" }));
  const row = within(table.getAllByRole("row")[1]);
  expect(row.getByText("60% → 76%")).toBeDefined();
  expect(row.getByText("1.40 → 1.62")).toBeDefined();
  expect(row.getByText("Kept")).toBeDefined();
  expect(row.getByText("accuracy improved")).toBeDefined();
  expect(row.getByText("(Too broad)")).toBeDefined();
  expect(row.getByText("$0.0412")).toBeDefined();
  const chart = screen.getByRole("img", {
    name: /Held-out accuracy and grade by version/,
  });
  expect(chart.getAttribute("aria-label")).toContain(
    "v1: accuracy 60%, grade 1.40; v2: accuracy 76%",
  );
  expect(chart.querySelectorAll("circle.accuracy")).toHaveLength(2);
  expect(
    screen.getByRole("heading", { name: "No round is open" }),
  ).toBeDefined();
});

it("shows the recipe's versions with their diffs", async () => {
  showImprovement({ "GET /api/rounds": [] });
  const list = within(
    await screen.findByRole("region", { name: "The improver's recipe" }),
  );
  expect(await list.findByText("Recipe 2")).toBeDefined();
  expect(list.getByLabelText("Added: 2. Propose one rule.")).toBeDefined();
});

const version2: ConfigurationVersion = {
  version: 2,
  instructions: "# Agent\nRefer when a document is missing.",
  model: "openai/gpt-6-luna",
  reasoning_effort: "low",
  what_changed: "1 line added and 1 removed",
  reason: "Fewer wrongful approvals",
  proposed_by: "Improver",
  approved_by: "Dana Whitfield",
  approved_at: "2026-12-27T10:00:00+00:00",
  round_id: 1,
  base_version: 1,
  status: "kept",
  current: true,
  scores: { evaluation: scores(0.88, 2), held_out: scores(0.76, 1.62) },
  diff: change.diff,
};

it("shows each version's scores and what it changed", async () => {
  stubApi({
    "GET /api/configuration/versions": [
      version2,
      {
        ...version2,
        version: 1,
        base_version: null,
        current: false,
        scores: { evaluation: null, held_out: null },
        diff: [],
        what_changed: "The claim agent as it was",
      },
    ],
  });
  render(
    <MemoryRouter initialEntries={["/configuration"]}>
      <App />
    </MemoryRouter>,
  );
  const versions = within(
    await screen.findByRole("region", { name: "Versions" }),
  );
  const row = within(versions.getAllByRole("row")[1]);
  expect(row.getByText("76%")).toBeDefined();
  expect(row.getByText("1.62")).toBeDefined();
  expect(row.getByText("88%")).toBeDefined();
  expect(row.getByText("1 line added and 1 removed")).toBeDefined();
  expect(
    row.getByLabelText("Added: Refer when a document is missing."),
  ).toBeDefined();
});
