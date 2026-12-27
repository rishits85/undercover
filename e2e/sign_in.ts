import { type Page, expect } from "@playwright/test";
import { HANDLER_PASSWORD } from "../playwright.config";

// Sign in on the dashboard as a handler, as the specs that need someone other
// than Dana do.
export async function signInAs(page: Page, email: string) {
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(HANDLER_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
}

export const DANA = "dana.whitfield@undercover.example";
export const MARCUS = "marcus.oyelaran@undercover.example";
