import { expect, test } from "@playwright/test";

test("file progress stays visible through matching and reports failed files", async ({ page }) => {
  const status = { phase: "Matching images", detail: "Detail ↔ Survey", compare: true, done: 2, total: 3, failed: 0 };
  await page.route("**/api/registration", route => route.fulfill({ json: status }));
  await page.goto("/");
  const region = page.getByRole("region", { name: "Registration" });
  await expect(region).toContainText("Matching images");
  await expect(region).toContainText("Detail ↔ Survey");
  await expect(region.getByRole("progressbar")).toHaveAttribute("value", "2");
  Object.assign(status, { phase: "Up to date", detail: "", done: 3, failed: 1 });
  await expect(region).toContainText("3 / 3 files processed");
  await expect(region).toContainText("1 failed");
  await expect(region).not.toContainText("Matching images");
});

test("optional registration pane follows the active correlation and retains results", async ({ page }) => {
  const correlation = { pair: "Detail ↔ Survey", phase: "Rotation and scale", done: 15, total: 45,
    seconds: 1.2, score: 0.824, outcome: "" };
  const status = { phase: "Matching images", detail: correlation.pair, compare: true,
    done: 2, total: 4, failed: 0, correlation };
  await page.route("**/api/registration", route => route.fulfill({ json: status }));
  await page.goto("/");
  const button = page.getByRole("button", { name: "Registration" });
  await expect(button).toHaveAttribute("aria-expanded", "false");
  await button.click();
  const pane = page.locator("#correlation-details");
  await expect(pane).toContainText("Peak 0.824");
  await expect(pane.getByRole("progressbar")).toHaveAttribute("value", "15");
  Object.assign(status, { phase: "Solving positions", correlation: null, compared: 1, accepted: 0,
    recent: [{ ...correlation, outcome: "another position fits about as well" }] });
  await expect(pane).toContainText("0 of 1 accepted");
  await expect(pane).toContainText("another position fits about as well");
  await button.click();
  await expect(pane).toBeHidden();
  await expect(page.getByRole("progressbar", { name: "Files processed" })).toBeVisible();
});
