import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Claim } from "./api";
import { claim, history, policy, stubApi, summary } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const error = "429: Rate limit exceeded";

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

it("counts failed claims in the queue and marks their rows", async () => {
  stubApi({
    "GET /api/claims": [
      summary,
      { ...summary, claim_id: "CLM-1003", status: "failed", failure: error },
    ],
  });
  renderAt("/");
  await screen.findByRole("link", { name: "CLM-1003" });
  expect(screen.getByLabelText("Failed: 1")).toBeDefined();
  expect(screen.getByLabelText("Waiting: 1")).toBeDefined();
  const row = screen.getByRole("row", { name: /CLM-1003/ });
  expect(within(row).getByText("Failed").className).toBe("chip status-failed");
});

it("shows why a claim failed, with no send-back form", async () => {
  const failed: Claim = {
    ...claim,
    status: "failed",
    failure: error,
    thread_id: "t-1",
  };
  stubApi({
    "GET /api/claims/CLM-1002": failed,
    "GET /api/claims/CLM-1002/steps": [],
    "GET /api/policies/POL-2002": policy,
    "GET /api/customers/CUS-3002/claims": history,
  });
  renderAt("/claims/CLM-1002");
  const heading = await screen.findByRole("heading", { name: "Decision" });
  const panel = within(heading.closest("section") ?? document.body);
  expect(panel.getByText(/last run failed/).textContent).toBe(
    `The agent's last run failed: ${error}. The next run of the agent picks it up again.`,
  );
  expect(
    screen.queryByRole("heading", { name: "Send back to the agent" }),
  ).toBeNull();
});
