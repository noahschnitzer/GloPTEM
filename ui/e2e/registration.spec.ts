import { expect, test } from "@playwright/test";

test("file progress stays visible through matching and reports failed files", async ({ page }) => {
  const status = { phase: "Matching images", detail: "Detail ↔ Survey", compare: true, done: 2, total: 3, failed: 0 };
  await page.route("**/api/registration", route => route.fulfill({ json: status }));
  await page.goto("/");
  await page.getByRole("tab", { name: /Registration/ }).click();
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
  await page.getByRole("tab", { name: /Registration/ }).click();
  const button = page.getByRole("button", { name: "Registration" });
  await expect(button).toHaveAttribute("aria-expanded", "true"); // open by default in its own tab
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

test("the map marks the image being registered, then says how it went", async ({ page }) => {
  const correlation = { pair: "Not matched yet ↔ Overview", phase: "Rotation and scale", done: 3, total: 10,
    seconds: 0.4, score: null, outcome: "" };
  const status: Record<string, unknown> = { phase: "Matching images", detail: correlation.pair, compare: true,
    done: 0, total: 1, failed: 0, correlation, recent: [] };
  await page.route("**/api/registration", route => route.fulfill({ json: status }));
  await page.goto("/");
  const label = page.locator(".map").getByRole("status");
  await expect(label).toContainText("Registering");
  await expect(label).toContainText("Rotation and scale · with Overview");
  await expect(label.getByRole("progressbar")).toHaveAttribute("value", "3");
  Object.assign(status, { correlation: null, recent: [{ ...correlation, phase: "Finished", done: 1, total: 1, outcome: "Accepted" }] });
  await expect(label).toContainText("Matched to Overview");
  await expect(label).toBeHidden({ timeout: 6000 });
});

test("the queue lists what is being registered and what is waiting", async ({ page }) => {
  const status: Record<string, unknown> = { phase: "Matching images", detail: "B ↔ A", compare: true, done: 1, total: 4, failed: 0,
    queue: [{ name: "B", state: "now" }, { name: "C", state: "image" }, { name: "D.emd", state: "file" }], queued: 60 };
  await page.route("**/api/registration", route => route.fulfill({ json: status }));
  await page.goto("/");
  await page.getByRole("tab", { name: /Registration/ }).click();
  const queue = page.getByRole("group", { name: "Queue" });
  await expect(queue.getByRole("listitem")).toHaveText(["BNow", "CTo match", "D.emdTo read"]);
  await expect(queue).toContainText("59 waiting");
  await expect(queue).toContainText("and 57 more");
  Object.assign(status, { phase: "Up to date", done: 4, queue: [], queued: 0 });
  await expect(queue).toContainText("Nothing to register");
});
