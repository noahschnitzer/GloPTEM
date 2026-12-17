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

test("an image recorded with EDS takes the EDS colour and symbol", async ({ page }) => {
  const shape = (name: string) => page.getByRole("button", { name: new RegExp(`^${name}`) }).locator(".shape path");
  await expect(shape("Matched to the overview")).toHaveAttribute("fill", "rgb(0,158,115)");
  await expect(shape("Not matched yet")).toHaveAttribute("fill", "rgb(86,180,233)");
  await expect(page.getByRole("button", { name: /^Matched to the overview STEM image with EDS/ })
    .getByRole("img").locator("title")).toHaveText("STEM image with EDS");
  const eds = await shape("Matched to the overview").getAttribute("d");
  expect(eds).not.toEqual(await shape("Not matched yet").getAttribute("d"));
  await expect(page.getByLabel("Map key")).toContainText("EDS");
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

test("close images pack into a circle that bursts into their thumbnails", async ({ page }) => {
  const pack = page.getByRole("button", { name: /images packed here/ }).first();
  const label = (await pack.getAttribute("aria-label"))!;
  const names = label.replace(/^.*packed here: /, "").split(", ");
  await pack.click();
  await expect(pack).toHaveAttribute("aria-expanded", "true");
  const nodes = page.locator(".packs .node");
  await expect(nodes).toHaveCount(names.length);
  await nodes.filter({ hasText: names[0]! }).or(page.getByRole("button", { name: names[0]!, exact: true })).first().click();
  await expect(page.locator("aside section").nth(1).getByRole("heading", { level: 2 })).toHaveText(names[0]!);
  await page.keyboard.press("Escape");
  await expect(nodes).toHaveCount(0);
});

test("the selected image is never packed", async ({ page }) => {
  const pack = page.getByRole("button", { name: /images packed here/ }).first();
  const name = (await pack.getAttribute("aria-label"))!.replace(/^.*packed here: /, "").split(", ")[0]!;
  await page.getByRole("button", { name: new RegExp(`^${name}`) }).first().click();
  await expect(page.getByRole("button", { name: new RegExp(`packed here: .*\\b${name}\\b`) })).toHaveCount(0);
});

test("turning circles off shows every packed image on its own, and G turns them back on", async ({ page }) => {
  const packs = page.getByRole("button", { name: /images packed here/ });
  await expect(packs.first()).toBeVisible();
  await page.getByLabel("Gather into circles", { exact: true }).uncheck();
  await expect(packs).toHaveCount(0);
  await page.getByLabel("Gather into circles", { exact: true }).blur(); // keys go to the map, not the checkbox
  await page.keyboard.press("g");
  await expect(packs.first()).toBeVisible();
});

test("the coverage and match toggles leave no errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(e.message));
  await page.getByLabel("Coverage", { exact: true }).check();
  await page.getByLabel("Matches", { exact: true }).check(); // off at first
  await page.waitForTimeout(300);
  expect(errors).toEqual([]);
});

test("the list nests images inside the image that holds them, and hides a branch at once", async ({ page }) => {
  const overview = page.getByLabel(/^Show Overview and the \d+ images inside it on the map$/);
  await expect(overview).toBeChecked();
  const child = page.getByLabel("Show Not matched yet on the map", { exact: true });
  await child.uncheck();
  await expect(overview).not.toBeChecked();
  expect(await overview.evaluate((box: HTMLInputElement) => box.indeterminate)).toBe(true);
  await overview.check(); // shows the whole branch again
  await expect(child).toBeChecked();
  await overview.uncheck();
  await expect(child).not.toBeChecked();

  const collapse = page.getByRole("button", { name: /^Collapse the \d+ images inside Overview$/ });
  await collapse.click();
  await expect(child).toBeHidden();
  await page.getByRole("button", { name: /^Expand the \d+ images inside Overview$/ }).click();
  await expect(child).toBeVisible();
});

test("show all, hide all and invert set what the map shows", async ({ page }) => {
  const child = page.getByLabel("Show Not matched yet on the map", { exact: true });
  const showAll = page.getByRole("button", { name: "Show all" });
  await expect(showAll).toBeDisabled();
  await child.uncheck();
  await page.getByRole("button", { name: /^Invert/ }).click();
  await expect(child).toBeChecked();
  await expect(page.getByLabel(/^Show Overview/)).not.toBeChecked(); // everything else is hidden now
  await page.getByRole("button", { name: "Hide all" }).click();
  await expect(child).not.toBeChecked();
  await expect(page.getByRole("button", { name: "Hide all" })).toBeDisabled();
  await showAll.click();
  await expect(child).toBeChecked();
});

test("the side panel has a general tab and a registration tab with corrections", async ({ page }) => {
  const list = page.getByRole("heading", { name: "Acquisitions" });
  await expect(list).toBeVisible();
  await page.getByRole("tab", { name: /Registration/ }).click();
  await expect(list).toBeHidden();
  const corrections = page.getByRole("region", { name: "Corrections" });
  await expect(corrections).toContainText("matched");
  await expect(corrections).toContainText("Matched to the overview");
  await page.getByRole("tab", { name: "General" }).click();
  await expect(list).toBeVisible();
});

test("from the Registration tab, an image is moved by hand, registered near there, or registered in a box", async ({ page }) => {
  const sent: Record<string, { acquisition_id: string; parent_id?: string; position?: number[]; box?: number[][] | null }[]> = { placements: [], searches: [] };
  for (const route of ["placements", "searches"]) {
    await page.route(`**/api/${route}`, async (r) => {
      sent[route]!.push(r.request().postDataJSON());
      await r.fulfill(route === "searches" ? { status: 422, json: { detail: "Not found in the box: too little in common." } } : { json: null });
    });
  }
  await expect(page.locator(".map-buttons").getByRole("button", { name: "Move" })).toHaveCount(0); // not on the map
  await page.getByRole("button", { name: /^Matched to the overview/ }).click();
  await page.getByRole("button", { name: "Overview", exact: true }).click();
  await page.getByRole("tab", { name: "Registration" }).click();
  const manual = page.locator("section.manual");
  const map = (await page.locator(".map").boundingBox())!;
  const [x, y] = [map.x + map.width / 2, map.y + map.height / 2];

  await manual.getByRole("button", { name: "Move" }).click();
  await expect(page.getByRole("group", { name: "Place by hand" })).toBeVisible();
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 40, y + 30, { steps: 5 });
  await page.mouse.up();
  await expect(page.getByRole("group", { name: "Place by hand" })).toBeHidden(); // saved
  await expect(manual.getByRole("button", { name: "Move" })).toHaveAttribute("aria-pressed", "false");
  expect(sent.placements![0]).toMatchObject({ parent_id: "overview" });
  expect(sent.placements![0]!.position).toHaveLength(2);

  await manual.getByRole("button", { name: "Register near here" }).click();
  await expect(manual.getByRole("alert")).toHaveText("Not found in the box: too little in common.");
  expect(sent.searches![0]!.box).toBeNull();

  await manual.getByRole("button", { name: "Register in a box" }).click();
  const box = page.getByRole("group", { name: "Register in a box" });
  await expect(box).toContainText("Drag a box where"); // ready for the drag
  await page.mouse.move(x - 60, y - 40);
  await page.mouse.down();
  await page.mouse.move(x + 60, y + 40, { steps: 5 });
  await page.mouse.up();
  await expect(box.getByRole("alert")).toHaveText("Not found in the box: too little in common.");
  const [[x0, y0], [x1, y1]] = sent.searches![1]!.box!;
  expect(x1! - x0!).toBeGreaterThan(0); // left to right, metres
  expect(y0! - y1!).toBeGreaterThan(0); // map y points up, so dragging down lowers it
  await page.keyboard.press("Escape");
  await expect(box).toBeHidden();
  await expect(manual.getByRole("button", { name: "Register in a box" })).toHaveAttribute("aria-pressed", "false");
});

test("a grid is planned over the selected image from the Registration tab", async ({ page }) => {
  let sent: Record<string, unknown> | undefined;
  await page.route("**/api/grids", async (r) => {
    sent = r.request().postDataJSON();
    await r.fulfill({ status: 422, json: { detail: "a grid needs an image with a known pixel size" } });
  });
  await page.getByRole("tab", { name: "Registration" }).click();
  const grid = page.locator("section.grid-plan");
  await expect(grid.getByRole("button", { name: "Plan grid" })).toBeDisabled();
  await page.getByRole("tab", { name: "General" }).click();
  await page.getByRole("button", { name: /^Matched to the overview/ }).click(); // any image can be divided
  await page.getByRole("tab", { name: "Registration" }).click();
  await grid.getByLabel("Rows").fill("4");
  await grid.getByLabel("Overlap %").fill("20");
  await expect(grid).toContainText("12 cells, at least 101 s of scanning"); // 4 x 3 cells of 2048² at 2 µs
  await grid.getByRole("button", { name: "Plan grid" }).click();
  await expect(grid.getByRole("alert")).toHaveText("a grid needs an image with a known pixel size");
  expect(sent).toMatchObject({ parent_id: "matched", rows: 4, columns: 3, overlap: 0.2, pixels: 2048 });
  expect(sent!.dwell_time as number).toBeCloseTo(2e-6, 12);
});

test("a grid is planned only inside a box drawn over the image, as soon as the box is drawn", async ({ page }) => {
  const boxes: number[][][] = [];
  let sent: { parent_id: string; box?: number[][] } | undefined;
  await page.route("**/api/grids", async (r) => {
    sent = r.request().postDataJSON();
    boxes.push(sent!.box!);
    await r.fulfill({ status: 422, json: { detail: "the box does not lie on that image" } });
  });
  await page.getByRole("button", { name: /^Matched to the overview/ }).click();
  await page.getByRole("tab", { name: "Registration" }).click();
  const grid = page.locator("section.grid-plan");
  const map = (await page.locator(".map").boundingBox())!;
  const [x, y] = [map.x + map.width / 2, map.y + map.height / 2];
  await grid.getByRole("button", { name: "Plan in a box" }).click();
  const box = page.getByRole("group", { name: "Grid in a box" });
  await expect(box).toContainText("Drag a box over the part of");
  await page.mouse.move(x - 60, y - 40);
  await page.mouse.down();
  await page.mouse.move(x + 60, y + 40, { steps: 5 });
  await page.mouse.up();
  await expect(grid.getByRole("alert")).toHaveText("the box does not lie on that image");
  await expect(box).toBeHidden();
  await expect(grid.getByRole("button", { name: "Plan in a box" })).toHaveAttribute("aria-pressed", "false");
  expect(sent!.parent_id).toBe("matched");
  const [[x0, y0], [x1, y1]] = sent!.box!;
  expect(x1! - x0!).toBeGreaterThan(0); // metres, sent as drawn; the server finds the part of the image
  expect(y0! - y1!).toBeGreaterThan(0);

  // The same box dragged in two jumps: it starts where the button went down, not halfway, where the drag was noticed.
  await grid.getByRole("button", { name: "Plan in a box" }).click();
  await expect(box).toBeVisible();
  await page.mouse.move(x - 60, y - 40);
  await page.mouse.down();
  await page.mouse.move(x + 60, y + 40, { steps: 2 });
  await page.mouse.up();
  await expect.poll(() => boxes.length).toBe(2);
  for (const k of [0, 1]) for (const axis of [0, 1]) expect(boxes[1]![k]![axis]!).toBeCloseTo(boxes[0]![k]![axis]!, 7);
});
