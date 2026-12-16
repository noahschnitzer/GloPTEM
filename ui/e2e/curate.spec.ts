import { expect, type Page, test } from "@playwright/test";

// These change the session, so they have their own server and put back what they can.
test.use({ baseURL: "http://127.0.0.1:8125" });

const list = (page: Page) => page.locator("aside section").first();
const row = (page: Page, name: string) => list(page).getByRole("button", { name: new RegExp(`^${name}`) });

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(row(page, "Not matched yet")).toBeVisible();
});

test("images are removed from the map and the solver, and brought back", async ({ page }) => {
  await row(page, "Not matched yet").click();
  const solved = page.waitForResponse("**/api/decisions");
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  expect((await solved).status()).toBe(200);
  await expect(row(page, "Not matched yet")).toHaveCount(0);
  await page.reload();
  await page.getByText("Removed (1)").click();
  await page.getByRole("button", { name: "Restore Not matched yet" }).click();
  await expect(row(page, "Not matched yet")).toBeVisible();
  await expect(page.getByText(/^Removed/)).toHaveCount(0);
});

test("the reference cannot be removed, and the reason is shown", async ({ page }) => {
  await row(page, "Overview").click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(page.getByRole("group", { name: "Selected images" }).getByRole("alert")).toContainText("defines the map");
  await expect(row(page, "Overview")).toBeVisible();
});

test("several images are grouped, selected together and ungrouped", async ({ page }) => {
  await row(page, "Not matched yet").click();
  await row(page, "Matches disagree").click({ modifiers: ["ControlOrMeta"] });
  const selection = page.getByRole("group", { name: "Selected images" });
  await expect(selection).toContainText("2 selected");
  await selection.getByLabel("Group name").fill("Misplaced");
  await selection.getByRole("button", { name: "Group", exact: true }).click();
  const group = page.getByRole("button", { name: "Select the 2 images in group Misplaced" });
  await expect(group).toBeVisible();
  await page.getByRole("button", { name: "Clear" }).click();
  await page.getByLabel("Show group Misplaced on the map").uncheck();
  await expect(page.getByLabel("Show Not matched yet on the map", { exact: true })).not.toBeChecked();
  await group.click();
  await expect(selection).toContainText("2 selected");
  await selection.getByRole("button", { name: "Ungroup" }).click();
  await expect(group).toHaveCount(0);
});

test("a wrong match is rejected while checking, and can be accepted again", async ({ page }) => {
  await page.getByRole("button", { name: /^Check placements/ }).click();
  const check = page.getByRole("region", { name: "Check placements" });
  await check.getByRole("list", { name: "Placements to check" }).getByRole("button", { name: /^Same area again/ }).click();
  await check.getByLabel(/^Fade/).fill("0.4");
  await check.getByRole("button", { name: "Wrong place" }).click();
  await expect(check.getByRole("button", { name: /^Same area again/ })).toHaveCount(0);
  await row(page, "Same area again").click();
  const details = page.locator("aside section").nth(1);
  await expect(details.getByRole("button", { name: "Reject this match" })).toHaveAttribute("aria-pressed", "true");
  await expect(details).toContainText("Stage only");
  await details.getByRole("button", { name: "Accept this match" }).click();
  await expect(details).toContainText("Matched");
});

test("incomplete scans stand out, and are all removed in one click", async ({ page }) => {
  // The example has no incomplete scans, so say that some were stopped early. The reference is one of them.
  const reached: Record<string, number> = { overview: 0.5, predicted: 0.25, repeat: 0.989 };
  await page.routeWebSocket(/\/api\/events/, (ws) => {
    const server = ws.connectToServer();
    server.onMessage((message) => {
      const stored = JSON.parse(String(message));
      if (stored.record.type === "acquisition") stored.record.scanned = reached[stored.record.id] ?? 1;
      ws.send(JSON.stringify(stored));
    });
  });
  await page.reload();
  await expect(row(page, "Not matched yet")).toContainText("Incomplete, 25%");
  await expect(row(page, "Same area again")).toContainText("Incomplete, 98%");
  await expect(row(page, "Overview")).toContainText("Incomplete, 50%");
  await expect(row(page, "Placed by hand")).not.toContainText("Incomplete");
  await expect(page.getByRole("list", { name: "Map key" })).toContainText("Incomplete scan");

  const notice = page.getByRole("group", { name: "Incomplete scans" });
  await expect(notice).toContainText("2 incomplete scans"); // the reference has to stay
  await page.screenshot({ path: "test-results/incomplete.png" });
  await notice.getByRole("button", { name: "Remove all" }).click();
  await expect(notice).toHaveCount(0);
  await expect(row(page, "Not matched yet")).toHaveCount(0);
  await expect(row(page, "Same area again")).toHaveCount(0);
  await expect(row(page, "Overview")).toBeVisible();
  await page.getByText("Removed (2)").click();
  await page.getByRole("button", { name: "Restore all" }).click();
  await expect(notice).toContainText("2 incomplete scans");
});
