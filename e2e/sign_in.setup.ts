import { expect, test as setup } from "@playwright/test";
import { SIGNED_IN_AS_DANA } from "../playwright.config";
import { DANA, signInAs } from "./sign_in";

// Every spec starts signed in as Dana Whitfield, from the session saved here.
setup("sign in as Dana Whitfield", async ({ page }) => {
  await signInAs(page, DANA);
  await expect(page.getByText("Dana Whitfield")).toBeVisible();
  await page.context().storageState({ path: SIGNED_IN_AS_DANA });
});
