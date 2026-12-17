import { expect, test } from "@playwright/test";

// A grid is planned for real here, so this session has its own server.
test.use({ baseURL: "http://127.0.0.1:8128" });

test("a planned grid says where to put the stage for the next cell, and asks to take a cell again if it landed too far off", async ({ page }) => {
  // The server works out each cell's state and stage reading. Here the first cell is made to have landed 60 nm off.
  await page.route("**/api/grids/progress", async (r) => {
    const response = await r.fetch();
    if (!response.ok()) return r.fulfill({ response });
    const real = await response.json();
    expect(real.cells).toHaveLength(4);
    expect(real.cells.every((c: { state: string; stage: number[] | null }) => c.state === "waiting" && c.stage?.length === 2)).toBe(true);
    const cells = real.cells.map((c: object, k: number) => (k === 0 ? { ...c, state: "off", acquisition_id: "matched", offset: [6e-8, 0] } : c));
    await r.fulfill({ json: { ...real, cells } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: /^Matched to the overview/ }).click();
  await page.getByRole("tab", { name: "Registration" }).click();
  const grid = page.locator("section.grid-plan");
  await grid.getByLabel("Rows").fill("2");
  await grid.getByLabel("Columns").fill("2");
  await grid.getByRole("button", { name: "Plan grid" }).click();
  const run = grid.getByRole("group", { name: "Grid progress" });
  await expect(run).toContainText("1 of 4 taken, 0 joined to a neighbour, 1 too far off");
  await expect(run.getByRole("alert")).toContainText("Row 1, column 1 landed 60 nm from the plan, more than half the");
  await expect(run.getByRole("alert")).toContainText("Take it again.");
  await expect(run.locator(".stage")).toHaveText(/^Stage x -?\d+\.\d{3} µm, y -?\d+\.\d{3} µm$/);

  // Stitching reads the raw files, which this session does not have, so the server's answer is made up.
  const plan = (await (await page.request.get("/api/grids/progress")).json()).plan_id;
  let pictures = 0;
  await page.route("**/api/grids/stitch", (r) =>
    r.fulfill({ json: { plan_id: plan, file: "grid-1.tif", used: 1, total: 4, missing: ["Matched to the overview"], shape: [2048, 2048], corners: [[0, -1e-6], [0, 0], [1e-6, 0], [1e-6, -1e-6]] } }),
  );
  await page.route("**/api/grids/stitched*", (r) => {
    pictures += 1;
    return r.fulfill({ contentType: "image/png", body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg==", "base64") });
  });
  await run.getByRole("button", { name: "Stitch" }).click();
  const done = run.getByRole("status", { name: "Stitched" });
  await expect(done).toContainText("Joined 1 of 4 cells into grid-1.tif, 2048 × 2048 pixels.");
  await expect(done).toContainText("Left out, as their raw files were not found: Matched to the overview.");
  await expect.poll(() => pictures).toBeGreaterThan(0); // drawn on the map
  await expect(run.getByRole("button", { name: "Stitch again" })).toBeEnabled();
  await done.getByLabel("Show on the map").uncheck();
  await expect(done.getByLabel("Show on the map")).not.toBeChecked();
});
