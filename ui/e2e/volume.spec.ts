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
  for (const plane of ["0", "1", "2"]) {
    await review.locator("#plane").selectOption(plane);
    const slider = review.getByLabel("Slice position");
    await expect(slider).toBeVisible();
    await slider.fill("0");
    await expect(slider).toHaveValue("0");
  }
  await page.getByRole("button", { name: "Close report" }).click();
  await expect(page.getByRole("heading", { name: "Start" })).toBeVisible();
});
