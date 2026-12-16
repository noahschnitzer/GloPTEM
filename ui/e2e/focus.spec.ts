import { expect, test } from "@playwright/test";

// A simulated lamella whose true focus is 60x - 25y + 30x² nm, with x and y in micrometres.
test.use({ baseURL: "http://127.0.0.1:8124" });

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Focus", exact: true }).click();
  await expect(page.getByText("7 of 8 places in focus")).toBeVisible();
});

test("a typed place gets a defocus close to the truth, and agrees with a click there", async ({ page }) => {
  const focus = page.getByRole("region", { name: "Focus", exact: true });
  await focus.getByLabel("Stage x").fill("0.15");
  await focus.getByLabel("y", { exact: true }).fill("-0.1");
  await focus.getByRole("button", { name: "Predict" }).click();
  const answer = focus.getByRole("status", { name: "Predicted focus" });
  await expect(answer).toContainText("± ");
  const value = Number((await answer.locator("strong").innerText()).split(" ")[0]!.replace("−", "-"));
  expect(Math.abs(value - (60 * 0.15 + 2.5 + 30 * 0.15 ** 2))).toBeLessThan(5);
  await expect(answer.getByLabel("Warnings")).toHaveCount(0);

  const plot = focus.getByRole("group", { name: /Focus points/ });
  const edge = (await plot.boundingBox())!;
  await plot.click({ position: { x: edge.width - 4, y: 60 } });
  await expect(answer.getByLabel("Warnings")).toContainText("not surrounded");
});

test("marking a place as not in focus leaves it out, also after a reload", async ({ page }) => {
  const focus = page.getByRole("region", { name: "Focus", exact: true });
  await focus.getByRole("button", { name: /^Place 3, .* in focus$/ }).press("Enter");
  await focus.getByRole("button", { name: "Not in focus" }).click();
  await expect(page.getByText("6 of 8 places in focus")).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Focus", exact: true }).click();
  await expect(page.getByText("6 of 8 places in focus")).toBeVisible();
  await focus.getByRole("button", { name: /^Place 3, .* left out$/ }).press("Enter");
  await focus.getByRole("button", { name: "In focus", exact: true }).click();
  await expect(page.getByText("7 of 8 places in focus")).toBeVisible();
});

test("a place reached without refocusing counts once confirmed", async ({ page }) => {
  const focus = page.getByRole("region", { name: "Focus", exact: true });
  await focus.getByRole("button", { name: /^Moved on without refocusing/ }).press("Enter");
  await expect(focus).toContainText("the defocus was not changed");
  await focus.getByRole("button", { name: "In focus", exact: true }).click();
  await expect(page.getByText("8 of 8 places in focus")).toBeVisible();
});

test("conditions are kept apart, and dragging does not predict", async ({ page }) => {
  const focus = page.getByRole("region", { name: "Focus", exact: true });
  await expect(focus.locator(".covered rect").first()).toBeAttached();
  const plot = focus.getByRole("group", { name: /Focus points/ });
  const edge = (await plot.boundingBox())!;
  await page.mouse.move(edge.x + 40, edge.y + 120);
  await page.mouse.down();
  await page.mouse.move(edge.x + 90, edge.y + 160, { steps: 4 });
  await page.mouse.up();
  await expect(focus.getByRole("status", { name: "Predicted focus" })).toHaveCount(0);
  await focus.getByLabel("Conditions").selectOption({ index: 1 });
  await expect(page.getByText("1 of 1 places in focus")).toBeVisible();
});

test("an old answer is not shown when the server fails", async ({ page }) => {
  const focus = page.getByRole("region", { name: "Focus", exact: true });
  await focus.getByLabel("Stage x").fill("0");
  await focus.getByLabel("y", { exact: true }).fill("0");
  await focus.getByRole("button", { name: "Predict" }).click();
  const answer = focus.getByRole("status", { name: "Predicted focus" });
  await expect(answer.locator("strong")).toBeVisible();
  await page.route("**/api/focus**", (route) => route.abort());
  await expect(focus.getByRole("alert")).toBeVisible();
  await expect(answer.locator("strong")).toHaveCount(0);
});
