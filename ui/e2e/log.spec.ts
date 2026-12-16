import { expect, test } from "@playwright/test";

test("the log tells what happened, can be searched, and selects an image", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("status").first()).toContainText("Connected");
  await page.getByRole("tab", { name: "Log" }).click();
  const history = page.getByRole("list", { name: "History" });
  await expect(history.getByRole("listitem").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Now" })).toContainText("Nothing is running");
  await page.getByLabel("Search the log").fill("overview added");
  await expect(history.getByRole("listitem")).toHaveCount(2);
  await history.getByRole("button", { name: /\dOverview added|\d Overview added/ }).click();
  await page.getByRole("tab", { name: "General" }).click();
  await expect(page.locator("aside .list button[aria-pressed=true]")).toContainText("Overview");
});

test("new entries arrive on top while the tab is open, and what is running is shown", async ({ page }) => {
  const entry = (n: number, kind: string, text: string) => ({ time: `2026-12-16T10:00:0${n}+00:00`, kind, text, detail: "", about: [] });
  const all = [entry(1, "file", "A added"), entry(2, "problem", "B is broken")];
  const asked: string[] = [];
  await page.route("**/api/log?*", route => {
    const query = new URL(route.request().url()).searchParams;
    asked.push(query.get("after")!);
    return route.fulfill({ json: { key: "k", total: all.length, entries: all.slice(query.get("key") === "k" ? Number(query.get("after")) : 0) } });
  });
  await page.route("**/api/registration", route => route.fulfill({ json: { phase: "Matching images", detail: "", compare: true, done: 0, total: 3, failed: 0, queued: 3,
    queue: [], correlation: { pair: "C ↔ A", phase: "Refining peak", done: 2, total: 9, score: null, seconds: 1, outcome: "" } } }));
  await page.goto("/");
  expect(asked).toEqual([]); // only while it is shown
  await page.getByRole("tab", { name: "Log" }).click();
  const rows = page.getByRole("list", { name: "History" }).getByRole("listitem");
  await expect(rows).toHaveText([/10:00:02B is broken/, /10:00:01A added/]);
  const now = page.getByRole("region", { name: "Now" });
  await expect(now).toContainText("Refining peak");
  await expect(now).toContainText("C ↔ A");
  await expect(now).toContainText("2 more waiting");
  all.push(entry(3, "match", "C matched to A"));
  await expect(rows.first()).toContainText("C matched to A");
  expect(asked).toContain("2");
  await page.getByLabel("Show", { exact: true }).selectOption("problem");
  await expect(rows).toHaveCount(1);
});
