import { expect, test } from "@playwright/test";
import { MARCUS, signInAs } from "./sign_in";

test("a senior handler changes a setting and sees it in the changes", async ({
  page,
}) => {
  await page.goto("/settings");
  const field = page.getByLabel("Claim agents at once in its evaluations");
  await field.fill("20");
  await page.getByRole("button", { name: "Save settings" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Save the new settings?")).toBeVisible();
  await dialog.getByRole("button", { name: "Save settings" }).click();
  await expect(dialog).toHaveCount(0);
  const changes = page.getByRole("region", { name: "Changes" });
  await expect(
    changes.getByRole("row").filter({ hasText: "Dana Whitfield" }).first(),
  ).toContainText("20");
  await expect(field).toHaveValue("20");
});

test.describe("as Marcus Oyelaran", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("a handler who can't sign off over the limit can't change settings", async ({
    page,
  }) => {
    await signInAs(page, MARCUS);
    await page.goto("/settings");
    await expect(
      page.getByText(/Marcus Oyelaran can't sign off payouts over/),
    ).toBeVisible();
    await expect(page.getByLabel("Approval limit")).toBeDisabled();
    await expect(
      page.getByRole("button", { name: "Save settings" }),
    ).toHaveCount(0);
  });
});

test("the appearance switches and stays switched", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/settings");
  const background = () =>
    page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  expect(await background()).toBe("rgb(240, 244, 245)");
  await page.getByRole("radio", { name: "Dark" }).check();
  await expect.poll(background).toBe("rgb(4, 35, 46)");
  await page.reload();
  await expect(page.getByRole("radio", { name: "Dark" })).toBeChecked();
  expect(await background()).toBe("rgb(4, 35, 46)");
  await page.getByRole("radio", { name: "Same as the computer" }).check();
  await expect.poll(background).toBe("rgb(240, 244, 245)");
});
