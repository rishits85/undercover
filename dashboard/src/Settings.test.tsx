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
import type { AllowedModel, ConfigurationVersion, Settings } from "./api";
import { marcus, signedInAs, stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
  delete document.documentElement.dataset.theme;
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

const models: AllowedModel[] = [
  {
    model: "openai/gpt-6-luna",
    reasoning_efforts: ["none", "low", "medium"],
    input_price: 0.1,
    output_price: 0.5,
  },
];

function showSettings(routes: Record<string, unknown> = {}) {
  const all: Record<string, unknown> = {
    "GET /api/settings": settings,
    "GET /api/settings/changes": [settings],
    "GET /api/models": models,
    ...routes,
  };
  const fetchMock = stubApi(all);
  render(
    <MemoryRouter initialEntries={["/settings"]}>
      <App />
    </MemoryRouter>,
  );
  return { routes: all, fetchMock };
}

it("shows every setting, the models allowed and the changes", async () => {
  showSettings();
  expect(await screen.findByLabelText("Approval limit")).toHaveProperty(
    "value",
    "1000",
  );
  expect(screen.getByLabelText("Accuracy at least")).toHaveProperty(
    "value",
    "60",
  );
  expect(screen.getByLabelText("Time per claim tolerance")).toHaveProperty(
    "value",
    "25",
  );
  expect(screen.getByLabelText("Grade noise")).toHaveProperty("value", "0.15");
  expect(
    screen.getByLabelText("Claim agents at once in its evaluations"),
  ).toHaveProperty("value", "25");
  const modelTable = within(
    screen.getByRole("region", { name: "Models the claim agent may use" }),
  );
  expect(await modelTable.findByText("openai/gpt-6-luna")).toBeDefined();
  expect(modelTable.getByText("none, low, medium")).toBeDefined();
  expect(modelTable.getByText("$0.50")).toBeDefined();
  const changes = within(screen.getByRole("region", { name: "Changes" }));
  expect(await changes.findByText("UnderCover")).toBeDefined();
});

it("saves the settings after a confirmation", async () => {
  const saved = { ...settings, settings_id: 2, round_spending_limit: 0.75 };
  const { routes, fetchMock } = showSettings({ "PUT /api/settings": saved });
  fireEvent.change(
    await screen.findByLabelText("Spending limit for each round"),
    { target: { value: "0.75" } },
  );
  fireEvent.change(screen.getByLabelText("Cost per claim noise"), {
    target: { value: "20" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("Save the new settings?")).toBeDefined();
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
    false,
  );
  routes["GET /api/settings"] = saved;
  fireEvent.click(dialog.getByRole("button", { name: "Save settings" }));
  expect(
    await screen.findByLabelText("Spending limit for each round"),
  ).toHaveProperty("value", "0.75");
  const [, init] =
    fetchMock.mock.calls.find(([, call]) => call?.method === "PUT") ?? [];
  const body = JSON.parse(init?.body as string) as Settings;
  expect(body.round_spending_limit).toBe(0.75);
  expect(body.noise.cost_per_claim).toBeCloseTo(0.2);
  expect("settings_id" in body).toBe(false);
});

it("can be cancelled before saving", async () => {
  const { fetchMock } = showSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Save settings" }));
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(fetchMock.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
    false,
  );
});

it("shows why a save was refused", async () => {
  const { Refusal } = await import("./testing");
  showSettings({
    "PUT /api/settings": new Refusal(422, "The request failed"),
  });
  fireEvent.click(await screen.findByRole("button", { name: "Save settings" }));
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Save settings",
    }),
  );
  expect((await screen.findByRole("alert")).textContent).toBe(
    "The request failed",
  );
});

it("tells a handler who can't sign off over the limit why they can't change settings", async () => {
  showSettings({ "GET /api/me": signedInAs(marcus) });
  expect(
    await screen.findByText(
      "Marcus Oyelaran can't sign off payouts over $1,000.00, so can't change settings. A senior handler can.",
    ),
  ).toBeDefined();
  expect(screen.getByLabelText("Approval limit").matches(":disabled")).toBe(
    true,
  );
  expect(screen.queryByRole("button", { name: "Save settings" })).toBeNull();
});

it("switches the appearance and remembers it", async () => {
  showSettings();
  fireEvent.click(await screen.findByRole("radio", { name: "Dark" }));
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(localStorage.getItem("undercover-theme")).toBe("dark");
  fireEvent.click(screen.getByRole("radio", { name: "Same as the computer" }));
  expect(document.documentElement.dataset.theme).toBeUndefined();
  expect(localStorage.getItem("undercover-theme")).toBeNull();
});

const version1: ConfigurationVersion = {
  version: 1,
  instructions: "# UnderCover Agent",
  model: "openai/gpt-6-luna",
  reasoning_effort: "low",
  what_changed: "The claim agent as it was before versions",
  reason: "The starting point",
  proposed_by: "UnderCover",
  approved_by: "UnderCover",
  approved_at: "2026-12-27T09:00:00+00:00",
  round_id: null,
  base_version: null,
  status: "kept",
  current: true,
  scores: { evaluation: null, held_out: null },
  diff: [],
};

it("shows the current version and every version", async () => {
  stubApi({
    "GET /api/configuration/versions": [
      {
        ...version1,
        version: 2,
        status: "rolled_back",
        current: false,
        what_changed: "A rule for referrals",
      },
      version1,
    ],
  });
  render(
    <MemoryRouter initialEntries={["/configuration"]}>
      <App />
    </MemoryRouter>,
  );
  expect(
    await screen.findByRole("heading", { name: "Current version: version 1" }),
  ).toBeDefined();
  expect(screen.getByText("# UnderCover Agent")).toBeDefined();
  const versions = within(screen.getByRole("region", { name: "Versions" }));
  expect(versions.getByText("Current")).toBeDefined();
  expect(versions.getByText("Rolled back")).toBeDefined();
  expect(versions.getByText("A rule for referrals")).toBeDefined();
});
