import { expect, test } from "@playwright/test";
import { HANDLER_PASSWORD } from "../playwright.config";
import { MARCUS, signInAs } from "./sign_in";

test.describe("signed out", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("a visitor signs in and sees the page they asked for", async ({
    page,
  }) => {
    await page.goto("/scoreboard");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await signInAs(page, MARCUS);
    await expect(page.getByText("Marcus Oyelaran")).toBeVisible();
    await expect(page).toHaveURL("/scoreboard");
  });

  test("a wrong password is refused", async ({ page }) => {
    await page.goto("/sign-in");
    await page.getByLabel("Email address").fill(MARCUS);
    await page.getByLabel("Password").fill(`${HANDLER_PASSWORD}-wrong`);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toHaveText(
      "Invalid login credentials",
    );
  });

  test("signing out goes back to the sign-in page", async ({ page }) => {
    await signInAs(page, MARCUS);
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  });
});

test("an action without a sign-in is refused", async ({ request }) => {
  const response = await request.post("/api/dispatch-requests", {
    data: { concurrency: 3 },
  });
  expect(response.status()).toBe(401);
});
