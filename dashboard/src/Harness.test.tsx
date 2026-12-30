import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Claim, Run } from "./api";
import { Refusal, claim, history, policy, stubApi, summary } from "./testing";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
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
  run_id: 4,
  kind: "dispatch",
  version: 1,
  concurrency: 3,
  model: "openai/gpt-6-luna",
  reasoning_effort: "low",
  labelled_set: null,
  tiny: false,
  status: "running",
  started_at: "2026-12-26T10:00:00.000+00:00",
  finished_at: null,
  summary: null,
  cost: 0.0421,
  seconds: 133,
  claims: [
    {
      claim_id: "CLM-1001",
      summary: "Flight home canceled",
      status: "decided",
      decision: "approve",
      payout: 420,
      agent: 2,
      started_at: "2026-12-26T10:00:01.000+00:00",
      seconds: 41,
      cost: 0.0123,
    },
    {
      claim_id: "CLM-1003",
      summary: "Hospital visit abroad",
      status: "in_progress",
      decision: null,
      payout: null,
      agent: 1,
      started_at: "2026-12-26T10:00:01.000+00:00",
      seconds: 0,
      cost: 0,
    },
  ],
};

it("says when no dispatch has run yet", async () => {
  stubApi({ "GET /api/claims": [summary] });
  renderAt("/");
  const panel = within(await screen.findByLabelText("Dispatch"));
  expect(
    panel.getByText(
      "No dispatch has run yet. Choose how many claim agents work at once and start one.",
    ),
  ).toBeDefined();
});

it("shows the dispatch's claims, agents, cost and time", async () => {
  stubApi({ "GET /api/claims": [summary], "GET /api/dispatches/latest": run });
  renderAt("/");
  const panel = within(await screen.findByLabelText("Dispatch"));
  expect(await panel.findByText("Dispatch 4")).toBeDefined();
  expect(panel.getByText("Running").className).toBe("chip run-running");
  expect(
    panel.getByText(/3 claim agents at once, openai\/gpt-6-luna/),
  ).toBeDefined();
  expect(panel.getByText("$0.0421")).toBeDefined();
  expect(panel.getByText("2m 13s")).toBeDefined();
  const row = within(panel.getByRole("row", { name: /CLM-1001/ }));
  expect(row.getByText("Approved")).toBeDefined();
  expect(row.getByText("2")).toBeDefined();
  expect(row.getByText("41s")).toBeDefined();
  expect(row.getByText("$0.0123")).toBeDefined();
  const working = within(panel.getByRole("row", { name: /CLM-1003/ }));
  expect(working.getByText("In progress")).toBeDefined();
});

it("updates the dispatch as it goes on, and shows its summary", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const routes: Record<string, unknown> = {
    "GET /api/claims": [summary],
    "GET /api/dispatches/latest": run,
  };
  stubApi(routes);
  renderAt("/");
  const panel = within(await screen.findByLabelText("Dispatch"));
  await panel.findByText("Dispatch 4");

  routes["GET /api/dispatches/latest"] = {
    ...run,
    status: "stopped",
    summary: "Worked 2 claims: 1 approved. Still in progress: CLM-1003.",
  };
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(panel.getByText("Stopped").className).toBe("chip run-stopped");
  expect(
    panel.getByText(
      "Worked 2 claims: 1 approved. Still in progress: CLM-1003.",
    ),
  ).toBeDefined();
});

it("shows which dispatch and agent last worked each claim", async () => {
  stubApi({
    "GET /api/claims": [
      { ...summary, worked_by: "Dispatch 4, agent 2" },
      { ...summary, claim_id: "CLM-1003" },
    ],
  });
  renderAt("/");
  const row = within(await screen.findByRole("row", { name: /CLM-1002/ }));
  expect(row.getByText("Dispatch 4, agent 2")).toBeDefined();
  expect(screen.getByRole("columnheader", { name: "Agent" })).toBeDefined();
});

it("counts claims that need a handler", async () => {
  stubApi({
    "GET /api/claims": [
      summary,
      { ...summary, claim_id: "CLM-1003", status: "needs_handler" },
    ],
  });
  renderAt("/");
  await screen.findByRole("link", { name: "CLM-1003" });
  expect(screen.getByLabelText("Needs a handler: 1")).toBeDefined();
  const row = screen.getByRole("row", { name: /CLM-1003/ });
  expect(within(row).getByText("Needs a handler").className).toBe(
    "chip status-needs_handler",
  );
});

function showClaim(overrides: Partial<Claim>) {
  stubApi({
    "GET /api/claims/CLM-1002": { ...claim, ...overrides },
    "GET /api/claims/CLM-1002/steps": [],
    "GET /api/policies/POL-2002": policy,
    "GET /api/customers/CUS-3002/claims": history,
  });
  renderAt("/claims/CLM-1002");
}

it("says a claim that failed twice is left for a handler", async () => {
  showClaim({ status: "needs_handler", failure: "503: unavailable" });
  expect(
    await screen.findByText(/It failed twice, so the agent leaves it/),
  ).toBeDefined();
});

it("lists the sections the agent read", async () => {
  showClaim({
    reads: [
      {
        thread_id: "t-1",
        document: "wording",
        number: 5,
        title: "Baggage and Personal Effects",
        read_at: "2026-12-13T10:00:00+00:00",
      },
      {
        thread_id: "t-1",
        document: "manual",
        number: 9,
        title: "Repeat claims",
        read_at: "2026-12-13T10:00:01+00:00",
      },
    ],
  });
  const panel = within(await screen.findByLabelText("Read for this decision"));
  expect(panel.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "Wording section 5, Baggage and Personal Effects",
    "Manual section 9, Repeat claims",
  ]);
});

it("shows no reads panel before the agent has read anything", async () => {
  showClaim({});
  await screen.findByText("Agent at work");
  expect(screen.queryByText("Read for this decision")).toBeNull();
});

it("starts a dispatch with the chosen number of claim agents", async () => {
  const fetchMock = stubApi({
    "GET /api/claims": [summary],
    "POST /api/dispatch-requests": { status: "accepted" },
  });
  renderAt("/");
  const panel = within(await screen.findByLabelText("Dispatch"));
  const input = panel.getByRole("spinbutton", { name: "Claim agents at once" });
  expect(input).toHaveProperty("value", "3");
  fireEvent.change(input, { target: { value: "7" } });
  fireEvent.click(panel.getByRole("button", { name: "Start a dispatch" }));
  expect(
    await panel.findByText("Starting with 7 claim agents at once."),
  ).toBeDefined();
  const [, init] = fetchMock.mock.calls.find(
    ([path]) => path === "/api/dispatch-requests",
  ) ?? [undefined, undefined];
  expect(init?.body).toBe(JSON.stringify({ concurrency: 7 }));
});

it("won't start a dispatch outside 1 to 25 claim agents", async () => {
  stubApi({ "GET /api/claims": [summary] });
  renderAt("/");
  const panel = within(await screen.findByLabelText("Dispatch"));
  const input = panel.getByRole("spinbutton", { name: "Claim agents at once" });
  const button = panel.getByRole("button", { name: "Start a dispatch" });
  fireEvent.change(input, { target: { value: "26" } });
  expect(button).toHaveProperty("disabled", true);
  fireEvent.change(input, { target: { value: "0" } });
  expect(button).toHaveProperty("disabled", true);
});

it("says why a dispatch didn't start", async () => {
  stubApi({
    "GET /api/claims": [summary],
    "POST /api/dispatch-requests": new Refusal(
      503,
      "The agent's service isn't running. Start it with npm run dev, then try again.",
    ),
  });
  renderAt("/");
  const panel = within(await screen.findByLabelText("Dispatch"));
  fireEvent.click(panel.getByRole("button", { name: "Start a dispatch" }));
  expect((await panel.findByRole("alert")).textContent).toBe(
    "The agent's service isn't running. Start it with npm run dev, then try again.",
  );
});
