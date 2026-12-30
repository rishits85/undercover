import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { auth } from "./auth";
import { Refusal, marcus, signedInAs, stubApi, summary } from "./testing";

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

function signInWith(email: string, password: string) {
  fireEvent.change(screen.getByLabelText("Email address"), {
    target: { value: email },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: password },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

it("sends a visitor who hasn't signed in to the sign-in page", async () => {
  vi.mocked(auth.accessToken).mockResolvedValue(undefined);
  const fetchMock = stubApi({ "GET /api/claims": [summary] });
  renderAt("/scoreboard");
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeDefined();
  expect(screen.queryByRole("navigation")).toBeNull();
  expect(fetchMock).not.toHaveBeenCalled();
});

it("signs a handler in and opens the page they asked for", async () => {
  vi.mocked(auth.accessToken).mockResolvedValueOnce(undefined);
  stubApi({ "GET /api/claims": [summary] });
  renderAt("/");
  await screen.findByRole("heading", { name: "Sign in" });
  signInWith(" dana.whitfield@undercover.example ", "secret");
  expect(await screen.findByRole("link", { name: "CLM-1002" })).toBeDefined();
  expect(auth.signIn).toHaveBeenCalledWith(
    "dana.whitfield@undercover.example",
    "secret",
  );
});

it("shows why a sign-in was refused", async () => {
  vi.mocked(auth.accessToken).mockResolvedValue(undefined);
  vi.mocked(auth.signIn).mockRejectedValue(
    new Error("Invalid login credentials"),
  );
  stubApi({});
  renderAt("/sign-in");
  signInWith("dana.whitfield@undercover.example", "wrong");
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Invalid login credentials",
  );
});

it("shows who is signed in, and signs them out", async () => {
  stubApi({ "GET /api/me": signedInAs(marcus), "GET /api/claims": [] });
  renderAt("/");
  expect(await screen.findByText("Marcus Oyelaran")).toBeDefined();
  expect(screen.getByText(/Claims Handler/)).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeDefined();
  expect(auth.signOut).toHaveBeenCalled();
});

it("signs out a session the backend no longer accepts", async () => {
  stubApi({ "GET /api/me": new Refusal(401, "Sign in to do this") });
  renderAt("/");
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeDefined();
  expect(auth.signOut).toHaveBeenCalled();
});

it("says when it can't check the sign-in", async () => {
  stubApi({ "GET /api/me": new Refusal(500, "Server error") });
  renderAt("/");
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Server error",
  );
});
