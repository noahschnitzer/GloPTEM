import { expect, test } from "@playwright/test";

// examples/u2/records.jsonl: the icon header, hover cards, right-click menus, the palette and the shortcuts
test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: /Lattice: several fits/ })).toBeVisible();
});

const row = (page: import("@playwright/test").Page, name: string) => page.locator("aside .list").getByRole("button", { name: new RegExp(`^${name}`) });

test("an icon shows its name and shortcut on hover", async ({ page }) => {
  await page.getByLabel("Coverage", { exact: true }).hover();
  const tip = page.getByRole("tooltip");
  await expect(tip).toContainText("Coverage");
  await expect(tip.locator("kbd")).toHaveText("C");
  await page.mouse.move(600, 500);
  await expect(tip).toBeHidden();
});

test("the palette finds an image and selects it", async ({ page }) => {
  await page.keyboard.press("ControlOrMeta+k");
  const palette = page.getByRole("dialog", { name: "Command palette" });
  await expect(palette).toBeVisible();
  await page.keyboard.type("placed by");
  await expect(palette.getByRole("option").first()).toContainText("Placed by hand");
  await page.keyboard.press("Enter");
  await expect(palette).toBeHidden();
  await expect(row(page, "Placed by hand")).toHaveAttribute("aria-pressed", "true");
});

test("the palette runs actions", async ({ page }) => {
  await page.getByRole("button", { name: "Find an action or an image" }).click();
  await page.keyboard.type("stage positions");
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Stage only")).toBeChecked();
});

test("a right click on a row offers its actions", async ({ page }) => {
  await row(page, "Not matched yet").click({ button: "right" });
  const menu = page.getByRole("menu");
  await expect(menu).toContainText("Not matched yet");
  await menu.getByRole("menuitem", { name: /Hide on the map/ }).click();
  await expect(menu).toBeHidden();
  await expect(page.locator("aside .list li.hidden")).toHaveCount(1);
  await row(page, "Not matched yet").click({ button: "right" });
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toBeHidden();
});

test("the filter narrows the list, and keeps what holds a match", async ({ page }) => {
  const all = await page.locator("aside .list li").count();
  await page.keyboard.press("/");
  await expect(page.getByLabel("Filter the images")).toBeFocused();
  await page.keyboard.type("slip");
  await expect(row(page, "Taken just after a slip")).toBeVisible();
  await expect(row(page, "Matches disagree")).toHaveCount(0);
  expect(await page.locator("aside .list li").count()).toBeLessThan(all);
  await page.keyboard.press("Escape");
  await expect(page.locator("aside .list li")).toHaveCount(all);
});

test("keys switch layers, tabs and the selection", async ({ page }) => {
  await page.locator(".map").click({ position: { x: 5, y: 300 } });
  await page.keyboard.press("c");
  await expect(page.getByLabel("Coverage", { exact: true })).toBeChecked();
  await page.keyboard.press("s");
  await expect(page.getByLabel("Stage only")).toBeChecked();
  await page.keyboard.press("4");
  await expect(page.getByRole("tab", { name: "Log" })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("1");
  await page.keyboard.press("ArrowDown");
  await expect(page.locator("aside .list button[aria-pressed=true]")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(page.locator("aside .list button[aria-pressed=true]")).toHaveCount(0);
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
});

test("the side panel folds away and comes back", async ({ page }) => {
  await page.getByRole("button", { name: "Hide the side panel" }).click();
  await expect(page.locator("aside")).toHaveCount(0);
  await page.keyboard.press("\\");
  await expect(page.locator("aside")).toBeVisible();
});

test("hiding everything says so on the map, and can be undone", async ({ page }) => {
  await page.getByRole("button", { name: "Hide all" }).click();
  const notice = page.locator(".hidden-notice");
  await expect(notice).toContainText("Every image is hidden");
  await notice.getByRole("button", { name: "Undo" }).click();
  await expect(notice).toBeHidden();
  await row(page, "Not matched yet").click({ button: "right" });
  await page.getByRole("menuitem", { name: "Show only this" }).click();
  await expect(notice).toContainText("hidden");
  await page.locator(".map").click({ position: { x: 5, y: 300 } });
  await page.keyboard.press("ControlOrMeta+z");
  await expect(notice).toBeHidden();
});

test("zooming in shows where the view is, and goes back, forward and up", async ({ page }) => {
  const map = page.locator(".map");
  const back = map.getByRole("button", { name: "Back", exact: true });
  const forward = map.getByRole("button", { name: "Forward", exact: true });
  await expect(back).toBeDisabled();
  await expect(map.getByRole("img", { name: /Overview of the whole map/ })).toHaveCount(0); // all of it is in view

  await row(page, "Matched to the overview").first().click();
  await page.keyboard.press("f");
  const trail = map.getByRole("navigation", { name: "Where the view is" });
  const inChild = trail.locator("[aria-current]", { hasText: "Matched to the overview" });
  await expect(inChild).toBeVisible();
  await expect(back).toBeEnabled();

  await page.keyboard.press("[");
  await expect(forward).toBeEnabled();
  await expect(inChild).toHaveCount(0); // back at the overview
  await page.keyboard.press("]");
  await expect(inChild).toBeVisible();
  await page.getByRole("button", { name: "Up a level" }).click();
  await expect(inChild).toHaveCount(0);

  await row(page, "Smaller than its uncertainty").click();
  await page.keyboard.press("f");
  await expect(map.getByRole("img", { name: /Overview of the whole map/ })).toBeVisible(); // only part is in view now
});

test("following the selection zooms the map to an image chosen in the list", async ({ page }) => {
  const trail = page.getByRole("navigation", { name: "Where the view is" });
  await page.getByLabel("Follow the selection", { exact: true }).check();
  await row(page, "Matched to the overview").first().click();
  await expect(trail).toBeVisible();
  await page.keyboard.press("l");
  await expect(page.getByLabel("Follow the selection", { exact: true })).not.toBeChecked();
});

test("the timeline shows a stretch of the session, plays it, and hides", async ({ page }) => {
  const rows = page.locator("aside section").first().getByRole("button", { name: /^Matched to the overview/ });
  const end = page.getByRole("slider", { name: "Timeline", exact: true });
  const start = page.getByRole("slider", { name: "Timeline start" });
  const n = Number(await end.getAttribute("max"));
  expect(n).toBeGreaterThan(2);
  await expect(end).toHaveValue(String(n));

  // Only the first image: the rest are left off the map, but not counted as hidden.
  await end.fill("1");
  await expect(page.locator(".replay-now strong")).not.toBeEmpty();
  await expect(page.getByText(/images hidden/)).toHaveCount(0);
  await end.blur(); // keys are left to the slider while it has focus
  await page.keyboard.press(".");
  await expect(end).toHaveValue("2");

  // Two ends: from the second image to the third.
  await end.fill("3");
  await start.fill("2");
  await expect(page.locator(".replay-now span")).toContainText("2/");

  // The stretch between the handles is dragged to scrub, keeping its width; arrows do the same.
  const window_ = page.getByRole("slider", { name: "Timeline window" });
  const box = (await page.locator(".replay-track").boundingBox())!;
  const middle = (await window_.boundingBox())!;
  const [x, y] = [middle.x + middle.width / 2, middle.y + middle.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + box.width / (n - 1) + 2, y, { steps: 5 });
  await page.mouse.up();
  await expect(start).toHaveValue("3");
  await expect(end).toHaveValue("4");
  await window_.press("ArrowLeft");
  await expect(start).toHaveValue("2");
  await expect(end).toHaveValue("3");

  await page.getByRole("button", { name: "Show every image taken" }).click();
  await expect(end).toHaveValue(String(n));
  await expect(start).toHaveValue("1");

  await page.getByRole("button", { name: "Play the session" }).click();
  await expect(end).toHaveValue("1");
  await expect(end).not.toHaveValue("1", { timeout: 3000 });
  await page.getByRole("button", { name: "Pause" }).click();

  await page.getByRole("button", { name: "Hide the timeline" }).click();
  await expect(end).toHaveCount(0);
  await expect(rows.first()).toBeVisible();
  await page.locator("body").focus();
  await page.keyboard.press("t");
  await expect(end).toHaveValue(String(n));

  // The survey stays faintly behind the rest unless turned off.
  const keep = page.getByLabel("Keep the survey");
  await expect(keep).toBeChecked();
  await page.keyboard.press("b");
  await expect(keep).not.toBeChecked();
});
