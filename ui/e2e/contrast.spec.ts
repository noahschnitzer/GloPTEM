import { expect, test } from "@playwright/test";

test("global scale, detector settings and local display gain", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/api/previews", route =>
    route.fulfill({ json: { overview: ["HAADF"], matched: ["HAADF"] } }));
  await page.route("**/api/acquisitions/*/preview?*", route => {
    // Identical mid-grey pixels, acquired over disjoint intensity ranges with different detector gains.
    const low = route.request().url().includes("/overview/") ? 0 : 100;
    const levels = { low, high: low + 100, minimum: low, maximum: low + 100, gain: low ? 2 : 1, bias: 0 };
    return route.fulfill({
      headers: { "X-Levels": JSON.stringify(levels) },
      contentType: "image/png",
      body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAAAAABX3VL4AAAADklEQVR4nGNoaGBoaAAABgYCASzBUNcAAAAASUVORK5CYII=", "base64"),
    });
  });
  await page.goto("/");
  await page.locator(".contrast summary").click();
  await page.getByRole("button", { name: /^Matched to the overview/ }).click();
  await expect(page.locator(".contrast")).toContainText("Recorded gain 2");
  await page.locator("aside .list button[aria-pressed]").first().click(); // the first row, not its collapse arrow
  await expect(page.locator(".contrast")).toContainText("Recorded gain 1");
  const scale = page.locator(".contrast select").first();
  const adjust = page.locator(".contrast select").last();
  const gain = page.getByRole("slider", { name: /Display gain/ });
  await scale.selectOption("detector");
  // Sample a clear spot on the overview below the controls.
  const sample = () => page.screenshot({ clip: { x: 240, y: 495, width: 10, height: 10 } });
  const grey = await sample();
  await scale.selectOption("global");
  await expect.poll(async () => (await sample()).equals(grey)).toBe(false);
  await scale.selectOption("detector");
  await expect.poll(async () => (await sample()).equals(grey)).toBe(true);
  await adjust.selectOption("selected");
  await gain.press("ArrowRight");
  await expect(gain).toHaveValue("1.05");
  await adjust.selectOption("all");
  await expect(gain).toHaveValue("1");
  expect(errors).toEqual([]);
});
