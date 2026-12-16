import { expect, test } from "@playwright/test";

// A simulated lamella whose true focus is 60x - 25y + 30x² nm, with x and y in micrometres.
test.use({ baseURL: "http://127.0.0.1:8124" });

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Focus" }).click();
  await expect(page.getByText("7 of 8 places in focus")).toBeVisible();
  await page.getByText("Coordinates, conditions and list").click();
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
  await expect(answer).toContainText("Focus next at the dashed ring");
  expect((await plot.boundingBox())!.y).toBe(edge.y); // the plot stays still under the pointer
  await answer.getByRole("button", { name: "Show" }).click();
  await expect(answer.getByRole("button", { name: "Show" })).toHaveCount(0);
});

test("marking a place as not in focus leaves it out, also after a reload", async ({ page }) => {
  const focus = page.getByRole("region", { name: "Focus", exact: true });
  await focus.getByRole("button", { name: /^Place 3, .* in focus$/ }).press("Enter");
  await focus.getByRole("button", { name: "Not in focus" }).click();
  await expect(page.getByText("6 of 8 places in focus")).toBeVisible();
  await page.reload();
  await page.getByRole("tab", { name: "Focus" }).click();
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
  await expect(focus.getByRole("status", { name: "Predicted focus" })).toContainText("Click your target");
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

test("a new image at the target shows how far off the prediction was", async ({ page }) => {
  const focus = page.getByRole("region", { name: "Focus", exact: true });
  await focus.getByLabel("Stage x").fill("0.1");
  await focus.getByLabel("y", { exact: true }).fill("0.1");
  await focus.getByRole("button", { name: "Predict" }).click();
  const answer = focus.getByRole("status", { name: "Predicted focus" });
  const told = Number((await answer.locator("strong").innerText()).split(" ")[0]!.replace("−", "-"));
  await page.route("**/api/focus**", async (route) => {
    const response = await route.fetch();
    const view = await response.json();
    view.points.push({ ...view.points.at(-1), id: "new", name: "New", images: ["new"], x: 0.1e-6, y: 0.1e-6, defocus: (told + 4) * 1e-9, status: "in focus" });
    if (view.prediction) view.prediction.defocus += 3e-9; // the new image would change the answer
    await route.fulfill({ response, json: view });
  });
  await expect(answer).toContainText("The prediction was 4.0 nm off");
});

test("focus has its own tab, apart from the image list", async ({ page }) => {
  const focus = page.getByRole("region", { name: "Focus", exact: true });
  await expect(page.getByRole("heading", { name: "Acquisitions" })).toBeHidden();
  await page.getByRole("tab", { name: "General" }).click();
  await expect(focus).toBeHidden();
  await expect(page.getByRole("heading", { name: "Acquisitions" })).toBeVisible();
  await page.getByRole("tab", { name: "Focus" }).click();
  await expect(page.getByText("7 of 8 places in focus")).toBeVisible();
});

test("the plot lies over the overview, and a click on the image asks for that stage position", async ({ page }) => {
  // The example has no pictures, so serve one for the overview.
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNoAAAAggCBd81ytgAAAABJRU5ErkJggg==", "base64");
  await page.route("**/api/previews", (route) => route.fulfill({ json: { overview: ["HAADF"] } }));
  await page.route("**/api/acquisitions/overview/preview**", (route) => route.fulfill({ body: png, contentType: "image/png" }));
  await page.reload();
  await page.getByRole("tab", { name: "Focus" }).click();
  const focus = page.getByRole("region", { name: "Focus", exact: true });
  const plot = focus.getByRole("group", { name: /Focus points/ });
  await expect(plot.locator("image")).toHaveCount(1);
  await expect(focus).toContainText("Click your target on the image");
  await focus.getByRole("button", { name: "Overview", exact: true }).click();
  const [frame, image] = [(await plot.boundingBox())!, (await plot.locator("image").boundingBox())!];
  expect(Math.abs(image.width - frame.width)).toBeLessThan(3);

  // Midway between places 1 and 3 is stage 0, 0, whichever way the map is turned.
  const middle = async (name: RegExp) => {
    const b = (await plot.getByRole("button", { name }).boundingBox())!;
    return [b.x + b.width / 2, b.y + b.height / 2] as const;
  };
  await focus.getByRole("button", { name: "Fit" }).click();
  const [one, three] = [await middle(/^Place 1,/), await middle(/^Place 3,/)];
  await page.mouse.click((one[0] + three[0]) / 2, (one[1] + three[1]) / 2);
  await focus.getByText("Coordinates, conditions and list").click();
  expect(Math.abs(Number(await focus.getByLabel("Stage x").inputValue()))).toBeLessThan(0.01);
  expect(Math.abs(Number(await focus.getByLabel("y", { exact: true }).inputValue()))).toBeLessThan(0.01);
});
