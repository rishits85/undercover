import { act, cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Claim, Run } from "./api";
import { claim, history, policy, stubApi, summary } from "./testing";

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
  run_id: 1,
  cap: 5,
  status: "running",
  started_at: "2026-12-13T10:00:00+00:00",
  finished_at: null,
  summary: null,
  todos: [
    { text: "CLM-1001: trip delay", status: "done" },
    { text: "CLM-1002: baggage", status: "in_progress" },
    { text: "CLM-1003: medical", status: "to_do" },
    { text: "CLM-1004: theft", status: "left_for_handler" },
  ],
};

it("shows nothing about a run when there has been none", async () => {
  stubApi({ "GET /api/claims": [summary] });
  renderAt("/");
  await screen.findByRole("link", { name: "CLM-1002" });
  expect(screen.queryByText("Current run")).toBeNull();
});

it("shows the to-do list with each state", async () => {
  stubApi({ "GET /api/claims": [summary], "GET /api/runs/latest": run });
  renderAt("/");
  const panel = within(await screen.findByLabelText("Current run"));
  expect(panel.getByText("Capped at 5 claims, still working")).toBeDefined();
  const states = {
    Done: "chip todo-done",
    "In progress": "chip todo-in_progress",
    "To do": "chip todo-to_do",
    "Left for a handler": "chip todo-left_for_handler",
  };
  for (const [label, classes] of Object.entries(states))
    expect(panel.getByText(label).className).toBe(classes);
  expect(panel.getByText("CLM-1004: theft")).toBeDefined();
});

it("shows the summary and a run with no cap, or one that stopped", async () => {
  stubApi({
    "GET /api/claims": [summary],
    "GET /api/runs/latest": {
      ...run,
      cap: 0,
      status: "stopped",
      summary: "Out of OpenRouter credit.",
    },
  });
  renderAt("/");
  const panel = within(await screen.findByLabelText("Current run"));
  expect(panel.getByText("No cap on claims, stopped early")).toBeDefined();
  expect(panel.getByText("Out of OpenRouter credit.")).toBeDefined();
});

it("updates the to-do list while the run goes on", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const routes: Record<string, unknown> = {
    "GET /api/claims": [summary],
    "GET /api/runs/latest": run,
  };
  stubApi(routes);
  renderAt("/");
  await screen.findByText("CLM-1003: medical");
  expect(screen.getAllByText("To do")).toHaveLength(1);

  routes["GET /api/runs/latest"] = {
    ...run,
    status: "finished",
    summary: "Four claims worked.",
    todos: run.todos.map((todo) => ({ ...todo, status: "done" })),
  };
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(screen.queryByText("To do")).toBeNull();
  expect(screen.getAllByText("Done")).toHaveLength(4);
  expect(screen.getByText("Four claims worked.")).toBeDefined();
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
