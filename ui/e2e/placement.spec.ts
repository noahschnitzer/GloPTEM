import { expect, test } from "@playwright/test";

// examples/u2/records.jsonl: one image for each placement case
test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: /Lattice: several fits/ })).toBeVisible();
});

test("only the images with a problem are flagged", async ({ page }) => {
  const flagged = ["Taken just after a slip", "Matches disagree", "Smaller than its uncertainty"];
  for (const name of ["Overview", "Matched to the overview", "Not matched yet", "Placed by hand", "Lattice: several fits", ...flagged]) {
    const row = page.getByRole("button", { name: new RegExp(`^${name}`) });
    await expect(row.locator(".flag")).toHaveCount(flagged.includes(name) ? 1 : 0);
  }
  await expect(page.getByRole("button", { name: /^Taken just after a slip/ })).toContainText("Slip suspected just before this image");
});

test("details explain the flags and the alternatives", async ({ page }) => {
  await page.getByRole("button", { name: /^Matches disagree/ }).click();
  const details = page.locator("aside section").nth(1);
  await expect(details.getByText("Its matches disagree")).toBeVisible();
  await expect(details.getByText("1 other position fits as well")).toBeVisible();
});

test("the map has a key and the stage toggle leaves no errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(e.message));
  await expect(page.getByLabel("Map key")).toContainText("Stage only");
  await page.getByLabel("Stage only").check();
  await page.waitForTimeout(700); // the move takes half a second
  await page.getByLabel("Solved").check();
  await page.waitForTimeout(700);
  expect(errors).toEqual([]);
});
