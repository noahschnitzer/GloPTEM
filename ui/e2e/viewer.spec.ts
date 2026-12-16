import { expect, type Page, test } from "@playwright/test";

// Comments change the session, so this shares the server of curate.spec.ts.
test.use({ baseURL: "http://127.0.0.1:8125" });

const RANGE = { minimum: 0, maximum: 1, low: 0, high: 1 };

async function open(page: Page) {
  const asked: string[] = [];
  await page.route("**/api/previews", (route) => route.fulfill({ json: { overview: ["HAADF"], tiny: ["HAADF", "BF"] } }));
  const picture = await page.evaluate(async () => {
    const canvas = new OffscreenCanvas(8, 8);
    canvas.getContext("2d")!.fillRect(0, 0, 4, 8);
    return [...new Uint8Array(await (await canvas.convertToBlob()).arrayBuffer())];
  });
  await page.route("**/api/acquisitions/**", async (route) => {
    asked.push(route.request().url().split("/acquisitions/")[1]!);
    const levels = route.request().url().includes("/fft") ? { ...RANGE, bounds: [-1e10, -1e10, 1e10, 1e10], source: "raw", scaled: true } : RANGE;
    await route.fulfill({ contentType: "image/png", headers: { "X-Levels": JSON.stringify(levels) }, body: Buffer.from(picture) });
  });
  await page.goto("/");
  await expect(page.locator("aside .list li").first()).toBeVisible();
  await page.waitForTimeout(500); // until the whole session has arrived
  return asked;
}
const row = (page: Page, name: string) => page.locator("aside .list button .name", { hasText: name });

test("double-clicking an image opens it, though selecting it moves the list", async ({ page }) => {
  const asked = await open(page);
  const name = (await row(page, "").last().textContent())!;
  const before = await page.locator("aside .list li").count();
  await row(page, name).last().dblclick();
  const viewer = page.locator(".viewer");
  await expect(viewer).toHaveAccessibleName(`Image ${name}`);
  await expect(page.locator("aside .list li")).toHaveCount(before); // nothing was removed
  for (const card of ["Image", "FFT", "Metadata", "Comments"]) await expect(viewer.getByRole("region", { name: card, exact: true })).toBeVisible();
  await expect(viewer.getByRole("region", { name: "Metadata" })).toContainText("Pixel size");

  await row(page, "Overview").first().click(); // it follows the selection
  await expect(viewer).toHaveAccessibleName(/^Image Overview/);
  await expect.poll(() => asked.some((a) => a.startsWith("overview/fft?detector=HAADF"))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(viewer).toHaveCount(0);
});

test("two slow clicks only select, and the map opens an image too", async ({ page }) => {
  await open(page);
  await row(page, "Overview").first().click();
  await page.waitForTimeout(700);
  await row(page, "Overview").first().click();
  await expect(page.locator(".viewer")).toHaveCount(0);
  await page.getByRole("button", { name: "Overview", exact: true }).click();
  await page.waitForTimeout(300);
  const map = (await page.locator(".map").boundingBox())!;
  await page.mouse.dblclick(map.x + map.width / 2 - 200, map.y + map.height / 2 - 200);
  await expect(page.locator(".viewer")).toBeVisible();
});

test("double-clicking a card fills the view, and pointing at the FFT gives the spacing", async ({ page }) => {
  await open(page);
  await row(page, "Overview").first().dblclick();
  const viewer = page.locator(".viewer");
  const fft = viewer.getByRole("region", { name: "FFT" });
  const image = viewer.getByRole("region", { name: "Image", exact: true });
  await expect(fft.locator("canvas")).toBeVisible();
  const small = (await fft.boundingBox())!;
  await fft.locator(".canvas").dblclick();
  await expect(image).toBeHidden();
  expect((await fft.boundingBox())!.width).toBeGreaterThan(1.8 * small.width);

  const box = (await fft.locator(".canvas").boundingBox())!;
  const perPixel = 20 / Math.min(box.width, box.height); // 1/nm
  await expect(async () => { // a hand keeps moving; one jump can come before the larger card is drawn
    await page.mouse.move(box.x + box.width / 2 + 5 / perPixel, box.y + box.height / 2 + 1);
    await page.mouse.move(box.x + box.width / 2 + 5 / perPixel, box.y + box.height / 2);
    await expect(fft.locator(".told")).toContainText(/d = (19\d|20\d) pm/, { timeout: 300 });
  }).toPass({ timeout: 5000 });

  await fft.getByLabel("Contrast").dblclick(); // a control, not the card
  await expect(image).toBeHidden();
  await page.keyboard.press("Escape");
  await expect(image).toBeVisible();
  await expect(viewer).toBeVisible();
});

test("a comment is saved with its image", async ({ page }) => {
  await open(page);
  await row(page, "Overview").first().dblclick();
  const comments = page.locator(".viewer").getByRole("region", { name: "Comments" });
  const text = `Thin area ${Date.now()}`;
  await comments.getByRole("textbox").fill(text);
  await comments.getByRole("button", { name: "Add" }).click();
  await expect(comments.getByRole("listitem").filter({ hasText: text })).toBeVisible();
  await expect(comments.getByRole("textbox")).toHaveValue("");
  await page.reload();
  await expect(page.locator(".timeline li", { hasText: text })).toContainText("Overview");
});
