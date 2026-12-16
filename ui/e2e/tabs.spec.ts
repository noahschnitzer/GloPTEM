import { expect, type Page, test } from "@playwright/test";

const LAUNCHER = "http://127.0.0.1:8127";

/** Pick a file in the picker. Opens nothing yet. */
async function pick(page: Page, name: string) {
  await page.getByRole("button", { name: /^Open\b/ }).click();
  const picker = page.getByRole("dialog", { name: "Choose experiment" });
  await picker.getByLabel("Directory path").fill("/tmp/gloptem-e2e");
  await picker.getByRole("button", { name: "Go" }).click();
  await picker.getByRole("button", { name }).click();
}

test("the start page offers two things, and exported files open in tabs", async ({ page }) => {
  await page.goto(LAUNCHER);
  await expect(page.locator(".choices button")).toHaveText([/^Open/, /^Live acquisition/]);
  await pick(page, "u2.gloptem.zip");
  await expect(page.getByRole("group", { name: "What was found" })).toContainText("Already registered");
  await page.getByRole("button", { name: "Open", exact: true }).click();
  const first = page.getByRole("tab", { name: /U2 placement cases$/ });
  await expect(first).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: "Acquisitions" })).toBeVisible();

  // Its files are not on this computer, so there is nowhere to save beside.
  await page.getByText("Export", { exact: true }).click();
  await page.getByRole("button", { name: "Save beside the data" }).click();
  await expect(page.getByText("Use Download instead")).toBeVisible();

  // The same file again is a second, separate session, with its own address.
  const add = page.getByRole("tab", { name: "+ Open or start" });
  await add.click();
  await pick(page, "u2.gloptem.zip");
  await page.getByRole("button", { name: "Open", exact: true }).click();
  const second = page.getByRole("tab", { name: /U2 placement cases-2$/ });
  await expect(second).toHaveAttribute("aria-selected", "true");
  await page.getByText("Export", { exact: true }).click();
  await expect(page.getByRole("link", { name: "Download" })).toHaveAttribute("href", /^\/api\/s\/[0-9a-f]+\/export\?/);
  await first.click();
  await expect(first).toHaveAttribute("aria-selected", "true");

  // A closed one is under Recent.
  await page.getByRole("button", { name: "Close U2 placement cases-2" }).click();
  await expect(second).toHaveCount(0);
  await add.click();
  await page.locator(".recent").getByRole("button", { name: "U2 placement cases-2" }).click();
  await expect(second).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: "Close U2 placement cases-2" }).click();
  await page.getByRole("button", { name: /^Close U2 placement cases$/ }).click();
});

test("what is in a folder is shown before it is opened", async ({ page }) => {
  let started: Record<string, unknown> = {};
  const saved = { path: "/data/x/Lamella_2026-12-16.gloptem.zip", name: "Lamella", exported_at: "2026-12-16T10:00:00", images: 93, matches: 3, covered: 93, problem: "" };
  await page.route("**/api/setup/inspect?*", route => route.fulfill({ json: { path: "/data/x", name: "Lamella", watch: "/data/x", files: 95, exports: [saved] } }));
  await page.route("**/api/setup/start", route => { started = route.request().postDataJSON(); return route.fulfill({ status: 400, json: { detail: "Stopped by the test" } }); });
  await page.goto(LAUNCHER);
  await pick(page, "u2.gloptem.zip");
  const found = page.getByRole("group", { name: "What was found" });
  await expect(found).toContainText("2 new files will be registered");
  const open = page.getByRole("button", { name: "Open", exact: true });
  await open.click();
  await expect(page.getByRole("alert").first()).toContainText("Stopped by the test");
  expect(started).toMatchObject({ name: "Lamella", mode: "new", watch: ["/data/x"], include_existing: true, registration: saved.path, host: "" });
  await found.getByLabel("Register everything again").check();
  await expect(found).toContainText("95 microscope files will be registered");
  await open.click();
  await expect.poll(() => started.registration).toBe("");
});

test("a live session starts from the folders of the last one, or continues it", async ({ page }) => {
  let started: Record<string, unknown> = {};
  const last = { name: "Monday", mode: "resume", operator: "F", specimen: "L1", watch: ["/velox"], host: "scope.example", microscope_port: 7521,
    interval: 1, velox_clock: 2, gms_clock: 0, include_existing: false, match: true, remove_incomplete: false, registration: "" };
  await page.route("**/api/setup/sessions", route => route.fulfill({ json: { root: "/s", cwd: "/", today: "2026-12-16", sessions: [last] } }));
  await page.route("**/api/setup/start", route => { started = route.request().postDataJSON(); return route.fulfill({ status: 400, json: { detail: "Stopped by the test" } }); });
  await page.goto(LAUNCHER);
  await page.getByRole("button", { name: /^Live acquisition/ }).click();
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect.poll(() => started).toMatchObject({ name: "2026-12-16_01", mode: "new", watch: ["/velox"], velox_clock: 2, specimen: "", host: "" }); // logging is never on by itself
  await page.getByLabel("Session", { exact: true }).selectOption("Monday");
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await expect.poll(() => started).toMatchObject({ name: "Monday", mode: "resume", host: "scope.example" });
});

test("files are chosen in the computer's own window when it has one", async ({ page }) => {
  let dialog = "any";
  const asked: string[] = [];
  await page.route("**/api/setup/sessions", route => route.fulfill({ json: { root: "/s", cwd: "/", today: "2026-12-16", sessions: [], dialog } }));
  await page.route("**/api/setup/choose?*", route => {
    asked.push(new URL(route.request().url()).searchParams.get("what")!);
    return route.fulfill({ json: { path: asked.length === 1 ? "" : "/data/x" } }); // cancelled the first time
  });
  await page.route("**/api/setup/inspect?*", route => route.fulfill({ json: { path: "/data/x", name: "x", watch: "/data/x", files: 3, exports: [] } }));
  await page.goto(LAUNCHER);
  const open = page.getByRole("button", { name: /^Open\b/ });
  await open.click();
  await expect.poll(() => asked).toEqual(["any"]);
  await expect(open).toBeEnabled(); // cancelled, so still on the start page
  await open.click();
  await expect(page.getByRole("group", { name: "What was found" })).toContainText("3 microscope files");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("button", { name: "← Back" }).click();
  await page.getByRole("button", { name: /^Live acquisition/ }).click();
  await page.getByRole("button", { name: "Browse" }).click();
  await expect(page.getByLabel("Watch folder 1")).toHaveValue("/data/x");

  dialog = "separate"; // Windows has one window for folders and another for files
  await page.goto(LAUNCHER);
  await open.click();
  await page.getByRole("button", { name: "Choose a folder" }).click();
  await expect(page.getByRole("group", { name: "What was found" })).toBeVisible();
  expect(asked).toEqual(["any", "any", "folder", "folder"]);
});

test("a session that logs the microscope is labelled as live acquisition", async ({ page }) => {
  const settings = (name: string, host: string, mode: string) => ({
    name, mode, operator: "", specimen: "", watch: [], host, microscope_port: 7521, interval: 1,
    velox_clock: 0, gms_clock: 0, include_existing: false, match: true,
  });
  const sessions = [
    { key: "a", kind: "live", settings: settings("Tonight", "scope.example", "new") },
    { key: "b", kind: "watching", settings: settings("Folder", "", "new") },
    { key: "c", kind: "saved", settings: settings("Earlier", "", "view") },
  ];
  await page.route("**/api/setup", route => route.fulfill({
    json: { enabled: true, key: "c", active: sessions[2]!.settings, opened: "", sessions },
  }));
  await page.goto(LAUNCHER);
  await expect(page.getByRole("tab", { name: "Live acquisition Tonight" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Watching Folder" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Earlier" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Live acquisition Earlier" })).toHaveCount(0);
});

