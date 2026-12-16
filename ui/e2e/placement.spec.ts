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

test("a spectrum from the same scan is shown with its image, not on its own", async ({ page }) => {
  await expect(page.getByRole("button", { name: /^Matched to the overview EDS/ })).toHaveCount(0);
  await page.getByRole("button", { name: /^Matched to the overview/ }).click();
  await expect(page.locator("aside section").nth(1)).toContainText("STEM image with EDS");
});

test("sidebar symbols distinguish plain STEM from a combined EDS scan by shape, colour and label", async ({ page }) => {
  const stem = page.getByRole("button", { name: /^Not matched yet STEM image/ }).getByRole("img");
  const eds = page.getByRole("button", { name: /^Matched to the overview STEM image with EDS/ }).getByRole("img");
  await expect(stem).toHaveCSS("stroke", "rgb(86, 180, 233)");
  await expect(eds).toHaveCSS("stroke", "rgb(0, 158, 115)");
  await expect(eds.locator("title")).toHaveText("STEM image with EDS");
  expect(await stem.locator("path").getAttribute("d")).not.toEqual(await eds.locator("path").getAttribute("d"));
});

test("the side panel is resized by dragging its edge, or with the arrow keys", async ({ page }) => {
  const aside = page.locator("aside");
  const before = (await aside.boundingBox())!.width;
  const edge = (await page.getByRole("separator", { name: "Side panel width" }).boundingBox())!;
  await page.mouse.move(edge.x + edge.width / 2, edge.y + 100);
  await page.mouse.down();
  await page.mouse.move(edge.x + edge.width / 2 - 100, edge.y + 100, { steps: 5 });
  await page.mouse.up();
  expect((await aside.boundingBox())!.width).toBeCloseTo(before + 100, -1);
  await page.getByRole("separator").press("ArrowRight");
  expect((await aside.boundingBox())!.width).toBeCloseTo(before + 84, -1);
});
