import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { Refusal, stubApi } from "./testing";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const PAGES: [string, string, Record<string, unknown>][] = [
  ["/", "Claims queue", { "GET /api/claims": [] }],
  ["/scoreboard", "Scoreboard", { "GET /api/evaluations": [] }],
  [
    "/improvement",
    "Improvement",
    { "GET /api/rounds": [], "GET /api/recipes": [] },
  ],
  [
    "/configuration",
    "Configuration",
    { "GET /api/configuration/versions": [] },
  ],
  ["/settings", "Settings", {}],
];

it.each(PAGES)(
  "%s opens with one titled header that says what it is for",
  async (path, title, routes) => {
    stubApi(routes);
    render(
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>,
    );
    const heading = await screen.findByRole("heading", {
      level: 1,
      name: title,
    });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    const header = heading.closest("header");
    expect(header?.className).toBe("page-header");
    expect(header?.querySelector(".lead")?.textContent).toBeTruthy();
    const current = screen.getByRole("link", {
      name: title === "Claims queue" ? "Queue" : title,
    });
    expect(current.getAttribute("aria-current")).toBe("page");
  },
);

it("says what to do next when a page can't load", async () => {
  stubApi({
    "GET /api/rounds": new Refusal(500, "The backend is down"),
    "GET /api/recipes": [],
  });
  render(
    <MemoryRouter initialEntries={["/improvement"]}>
      <App />
    </MemoryRouter>,
  );
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("The backend is down");
  expect(alert.textContent).toContain("npm run dev, then reload the page");
});
