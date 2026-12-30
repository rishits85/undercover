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
import type { Claim, Evaluation, Run } from "./api";
import { claim, history, policy, stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

const run: Run = {
  run_id: 7,
  kind: "evaluation",
  version: 1,
  concurrency: 25,
  model: "openai/gpt-6-luna",
  reasoning_effort: "low",
  labelled_set: "evaluation",
  tiny: false,
  status: "finished",
  started_at: "2026-12-26T10:00:00.000+00:00",
  finished_at: "2026-12-26T10:01:30.000+00:00",
  summary: null,
  cost: 0.25,
  seconds: 90,
  claims: [],
};

const evaluation: Evaluation = {
  run,
  measures: {
    grade: 1.84,
    decision_accuracy: 0.8,
    accuracy: 0.6,
    cost_of_mistakes: 1540,
    straight_through: 0.92,
    cost_per_claim: 0.01,
    seconds_per_claim: 42,
    run_seconds: 90,
  },
  judge_cost: 0.00011,
  claims: [
    {
      claim_id: "CLM-701007",
      copy_of: "CLM-1007",
      summary: "Phone dropped in the hotel shower",
      status: "decided",
      handler_decision: "approve",
      handler_payout: 50,
      agent_decision: "approve",
      agent_payout: 50,
      reason: "Covered.",
      right: true,
      mistake_cost: 0,
      cost: 0.01,
      seconds: 40,
      grade: 2.31,
      letter: "B",
      same_grounds: 0.92,
      same_section: 0.31,
    },
    {
      claim_id: "CLM-701017",
      copy_of: "CLM-1017",
      summary: "Wallet stolen",
      status: "decided",
      handler_decision: "refer",
      handler_payout: 0,
      agent_decision: "decline",
      agent_payout: 0,
      reason: "Excluded.",
      right: false,
      mistake_cost: 1500,
      cost: 0.012,
      seconds: 44,
      grade: null,
      letter: null,
      same_grounds: null,
      same_section: null,
    },
  ],
};

it("lists the evaluations with every measure", async () => {
  stubApi({
    "GET /api/evaluations": [
      evaluation,
      {
        ...evaluation,
        run: { ...run, run_id: 6, labelled_set: "held_out", tiny: true },
      },
    ],
  });
  renderAt("/scoreboard");
  const table = within(await screen.findByLabelText("Evaluations"));
  await table.findByText("Evaluation 6");
  const rows = table.getAllByRole("row").slice(1);
  expect(
    rows.map((row) => within(row).getAllByRole("cell")[0].textContent),
  ).toEqual(["Evaluation 7", "Evaluation 6"]);
  const first = within(rows[0]);
  for (const value of [
    "80%",
    "60%",
    "1.84",
    "$1,540.00",
    "92%",
    "$0.0100",
    "42s",
    "1m 30s",
  ])
    expect(first.getByText(value)).toBeDefined();
  expect(within(rows[1]).getByText("Held-out set, tiny")).toBeDefined();
  expect(
    first.getByRole("link", { name: "Evaluation 7" }).getAttribute("href"),
  ).toBe("/scoreboard/7");
});

it("says when no evaluation has run", async () => {
  stubApi({ "GET /api/evaluations": [] });
  renderAt("/scoreboard");
  expect(
    await screen.findByText("No evaluation has run yet. Start one above."),
  ).toBeDefined();
});

it("starts an evaluation with the set, tiny and N", async () => {
  const fetchMock = stubApi({
    "GET /api/evaluations": [],
    "POST /api/evaluation-requests": { status: "accepted" },
  });
  renderAt("/scoreboard");
  await screen.findByText("No evaluation has run yet. Start one above.");
  fireEvent.change(screen.getByRole("combobox", { name: "Set" }), {
    target: { value: "held_out" },
  });
  fireEvent.click(screen.getByRole("checkbox", { name: /five tiny claims/ }));
  fireEvent.change(
    screen.getByRole("spinbutton", { name: "Claim agents at once" }),
    { target: { value: "5" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Start an evaluation" }));
  expect(
    await screen.findByText("Starting with 5 claim agents at once."),
  ).toBeDefined();
  const [, init] = fetchMock.mock.calls.find(
    ([path]) => path === "/api/evaluation-requests",
  ) ?? [undefined, undefined];
  expect(init?.body).toBe(
    JSON.stringify({ labelled_set: "held_out", tiny: true, concurrency: 5 }),
  );
});

it("opens an evaluation to its claims, with the misses marked", async () => {
  stubApi({ "GET /api/evaluations/7": evaluation });
  renderAt("/scoreboard/7");
  expect(
    await screen.findByRole("heading", { name: "Evaluation 7" }),
  ).toBeDefined();
  expect(screen.getByText(/1 of 2 claims missed/)).toBeDefined();
  expect(screen.getByLabelText("Decision accuracy: 80%")).toBeDefined();
  const claims = within(screen.getByLabelText("Claims"));
  const miss = claims.getByRole("row", { name: /CLM-701017/ });
  expect(miss.className).toBe("miss");
  expect(within(miss).getByText("Miss")).toBeDefined();
  expect(within(miss).getByText("Referred")).toBeDefined();
  expect(within(miss).getByText("Declined")).toBeDefined();
  expect(within(miss).getByText("$1,500.00")).toBeDefined();
  expect(within(miss).getByText("Not graded")).toBeDefined();
  expect(screen.getByLabelText("Grade: 1.84")).toBeDefined();
  expect(screen.getByLabelText("Judge's cost: $0.0001")).toBeDefined();
  const right = claims.getByRole("row", { name: /CLM-701007/ });
  const cells = within(right).getAllByRole("cell");
  expect(cells.map((cell) => cell.textContent)).toEqual(
    expect.arrayContaining(["B 2.31", "Yes", "No"]),
  );
  expect(right.className).toBe("");
  expect(
    within(right)
      .getByRole("link", { name: "CLM-701007" })
      .getAttribute("href"),
  ).toBe("/claims/CLM-701007");
});

it("says when an evaluation doesn't exist", async () => {
  stubApi({});
  renderAt("/scoreboard/99");
  expect(await screen.findByText("Evaluation not found")).toBeDefined();
});

it("shows a copy's page with no sign-off or send-back, naming its claim", async () => {
  const copy: Claim = {
    ...claim,
    claim_id: "CLM-701002",
    evaluation_id: 7,
    copy_of: "CLM-1002",
    status: "waiting_for_sign_off",
    thread_id: "t-1",
    decision: {
      decision: "approve",
      payout: 1350,
      section: "Section 5",
      reason: "Covered.",
      decided_at: "2026-12-26T10:00:20.000+00:00",
      signed_off_by: null,
      signed_off_at: null,
    },
  };
  stubApi({
    "GET /api/claims/CLM-701002": copy,
    "GET /api/claims/CLM-701002/steps": [],
    "GET /api/policies/POL-2002": policy,
    "GET /api/customers/CUS-3002/claims": history,
    "GET /api/handlers": [],
  });
  renderAt("/claims/CLM-701002");
  expect(await screen.findByText(/It never shows in the queue/)).toBeDefined();
  expect(
    screen.getByRole("link", { name: "evaluation 7" }).getAttribute("href"),
  ).toBe("/scoreboard/7");
  expect(screen.getByText(/nobody signs it off/)).toBeDefined();
  expect(screen.queryByRole("button", { name: "Sign off" })).toBeNull();
  expect(
    screen.queryByRole("heading", { name: "Send back to the agent" }),
  ).toBeNull();
});
