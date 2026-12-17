import { expect, test } from "@playwright/test";

test("3D review uses the bundled renderer and leaves the launcher available", async ({ page }) => {
  await page.goto("http://127.0.0.1:8127");
  const image = { shape: [2, 2, 2], pitch: [1, 1, 1], bytes: "AAECAwQFBgc=" };
  const rigid = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];
  const payload = { version: 1, title: "Example", reference: image, fields: [
    { name: "field.mrc", ncc: .23, score: .1, passed: false, methods: { rigid }, image }
  ] };
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.getByRole("button", { name: "Review 3D registration report" }).click()
  ]);
  await chooser.setFiles({ name: "index.html", mimeType: "text/html",
    buffer: Buffer.from('<script type="application/json" id="volume-data">' +
      JSON.stringify(payload) + '</script><script>document.title="External"</script>') });
  const review = page.frameLocator('dialog.volume-review iframe');
  await expect(review.locator("title")).toHaveJSProperty("textContent", "GloPTEM · Volume review");
  await expect(review.locator("#stats")).toHaveText("Rigid NCC 0.230 · Review");
  for (const axis of ["XY","XZ","YZ"]) {
    const slider = review.getByLabel(axis + " slice");
    await expect(slider).toBeVisible();
    await slider.fill("0");
    await expect(slider).toHaveValue("0");
  }
  await page.getByRole("button", { name: "Specimen twin", exact: true }).click();
  await expect(review.locator("#badge")).toHaveText("Registration replay");
  await expect(review.locator("#signals")).toHaveCount(0);
  await expect(review.locator("#matches")).toHaveText("Reference only at this depth");
  await page.getByRole("button", { name: "Registration review", exact: true }).click();
  await expect(review.locator("#stats")).toHaveText("Rigid NCC 0.230 · Review");
  await page.getByRole("button", { name: "Close report" }).click();
  await expect(page.getByRole("heading", { name: "Start" })).toBeVisible();
});

test("the twin adds synthetic scans, rewinds and saves a portable state", async ({ page }, testInfo) => {
  await page.goto("http://127.0.0.1:8127");
  await page.getByRole("button", { name: "Launch specimen twin demo" }).click();
  const frame = page.frameLocator("dialog.volume-review iframe");
  await expect(frame.locator("#eventCount")).toHaveText("Acquisition 20 of 20", { timeout: 20000 });
  await expect(frame.locator("#matches button")).toHaveCount(5);
  await expect(frame.locator("#stats")).toContainText("14 registered · 1 for review");
  await frame.locator("#map").click({ position: { x: 5, y: 5 } });
  await expect(frame.locator("#chemState")).toHaveText("Unmeasured");
  await frame.locator("#addChem").click();
  await expect(frame.locator("#exposure")).toHaveText("4×");
  await frame.locator("#addDiff").click();
  await expect(frame.locator("#exposure")).toHaveText("6×");
  await frame.locator("#prev").click();
  await expect(frame.locator("#diffState")).toHaveText("Unmeasured");
  await expect(frame.locator("#addDiff")).toBeDisabled();
  await frame.locator("#depth").fill("16");
  const [download] = await Promise.all([page.waitForEvent("download"), frame.locator("#snapshot").click()]);
  const snapshot = testInfo.outputPath("snapshot.html");
  await download.saveAs(snapshot);
  await page.goto("file://" + snapshot);
  await expect(page.locator("#eventCount")).toHaveText("Acquisition 21 of 22");
  await expect(page.locator("#depth")).toHaveValue("16");
  await expect(page.locator("#exposure")).toHaveText("4×");
  await page.locator("#next").click();
  await expect(page.locator("#exposure")).toHaveText("6×");
  await page.locator("#reset").click();
  await expect(page.locator("#eventCount")).toHaveText("Acquisition 20 of 20");
});
