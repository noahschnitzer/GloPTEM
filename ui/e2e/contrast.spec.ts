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
  await expect(scale).toHaveValue("global");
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

test("a global scale covers pictures that are not on screen, without fetching them", async ({ page }) => {
  const fetched: string[] = [];
  const grey = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAAAAABX3VL4AAAADklEQVR4nGNoaGBoaAAABgYCASzBUNcAAAAASUVORK5CYII=", "base64");
  const range = (high: number) => ({ low: 0, high, minimum: 0, maximum: high });
  let other = 100;
  await page.route("**/api/previews", (route) => route.fulfill({ json: { overview: ["HAADF"], tiny: ["HAADF"] } }));
  await page.route("**/api/levels", (route) => route.fulfill({ json: { "overview/HAADF": range(100), "tiny/HAADF": range(other) } }));
  await page.route("**/api/acquisitions/*/preview?*", (route) => {
    fetched.push(route.request().url());
    return route.fulfill({ headers: { "X-Levels": JSON.stringify(range(100)) }, contentType: "image/png", body: grey });
  });
  const sample = async () => {
    await page.goto("/");
    await expect.poll(() => fetched.length).toBeGreaterThan(0);
    await page.waitForTimeout(500);
    return page.screenshot({ clip: { x: 240, y: 495, width: 10, height: 10 } });
  };
  const alone = await sample();
  other = 1000; // an unmatched close-up, in a stack and so not drawn, is ten times brighter
  expect((await sample()).equals(alone)).toBe(false);
  expect(fetched.every((url) => url.includes("/overview/"))).toBe(true);
});

test("auto contrast uses the part of the main image that can be seen", async ({ page }) => {
  // Left half 100 to 110, right half 200 to 210, but recorded with a bright spot at 1000.
  await page.route("**/api/previews", (route) => route.fulfill({ json: { overview: ["HAADF"] } }));
  await page.goto("/");
  const png = await page.evaluate(async () => {
    const canvas = new OffscreenCanvas(128, 128);
    const context = canvas.getContext("2d")!;
    for (let y = 0; y < 128; y++)
      for (let x = 0; x < 128; x++) {
        const value = x < 2 && y < 2 ? 1000 : (x < 64 ? 100 : 200) + (((x >> 3) + (y >> 3)) % 2) * 10;
        const grey = Math.round((value / 1000) * 65535);
        context.fillStyle = `rgb(${grey >> 8} ${grey & 255} 0)`;
        context.fillRect(x, y, 1, 1);
      }
    return [...new Uint8Array(await (await canvas.convertToBlob()).arrayBuffer())];
  });
  const levels = { low: 0, high: 1000, minimum: 0, maximum: 1000 };
  await page.route("**/api/levels", (route) => route.fulfill({ json: { "overview/HAADF": levels } }));
  await page.route("**/api/acquisitions/*/preview?*", (route) =>
    route.fulfill({ headers: { "X-Levels": JSON.stringify(levels) }, contentType: "image/png", body: Buffer.from(png) }));
  await page.reload();
  let clip = { x: 180, y: 470, width: 60, height: 60 }; // a clear part of the image
  /** Darkest and brightest grey there. */
  const extremes = async () => {
    const shot = (await page.screenshot({ clip })).toString("base64");
    return page.evaluate(async (data) => {
      const image = await createImageBitmap(await (await fetch(`data:image/png;base64,${data}`)).blob());
      const context = new OffscreenCanvas(image.width, image.height).getContext("2d")!;
      context.drawImage(image, 0, 0);
      const reds = [...context.getImageData(0, 0, image.width, image.height).data].filter((_, k) => k % 4 === 0);
      return [Math.min(...reds), Math.max(...reds)] as const;
    }, shot);
  };
  const spread = async () => {
    const [low, high] = await extremes();
    return high - low;
  };
  await page.waitForTimeout(800);
  expect(await spread()).toBeLessThan(12); // 10 of 1000 units
  const auto = page.getByRole("button", { name: "Auto contrast" });
  await auto.click();
  await expect.poll(spread).toBeGreaterThan(15); // 10 of 110 units
  // Zoom in on the left half: now only 100 to 110 can be seen, so it fills the whole range.
  await page.mouse.move(210, 500);
  await page.mouse.wheel(0, -400);
  await page.mouse.wheel(0, -400);
  clip = { x: 100, y: 400, width: 300, height: 170 }; // above the scale bar, which sits over the timeline
  await expect.poll(spread).toBeGreaterThan(200);
  await auto.click();
  await expect.poll(spread).toBeLessThan(12);
});
