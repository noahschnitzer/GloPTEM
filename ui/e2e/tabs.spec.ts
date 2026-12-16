import { expect, test } from "@playwright/test";

const LAUNCHER = "http://127.0.0.1:8127";
const FILE = "/tmp/gloptem-e2e/u2.gloptem.zip";

test("exported files open in tabs that can be switched and closed", async ({ page }) => {
  await page.goto(LAUNCHER);
  // Nothing is open yet, so the setup page offers to open a file.
  await expect(page.getByRole("heading", { name: "Set up your session" })).toBeVisible();
  await page.getByLabel("Open an exported file").setInputFiles(FILE);
  const first = page.getByRole("tab", { name: /U2 placement cases$/ });
  await expect(first).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: "Acquisitions" })).toBeVisible();
  await expect(page.getByRole("status")).toContainText("Connected");

  // The same file again is a second, separate session. Its tab is selected, and the first stays open.
  await page.getByLabel("Open an exported file").setInputFiles(FILE);
  const second = page.getByRole("tab", { name: /U2 placement cases-2$/ });
  await expect(second).toHaveAttribute("aria-selected", "true");
  await expect(first).toHaveAttribute("aria-selected", "false");
  await expect(page.getByRole("heading", { name: "Acquisitions" })).toBeVisible();

  // Each tab asks the server for its own session.
  await page.getByText("Export", { exact: true }).click();
  await expect(page.getByRole("link", { name: "Download" })).toHaveAttribute("href", /^\/api\/s\/[0-9a-f]+\/export\?/);

  await first.click();
  await expect(first).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: "Acquisitions" })).toBeVisible();

  // The setup page is a tab too, so another session can be started while these stay open.
  await page.getByRole("tab", { name: "+ New session" }).click();
  await expect(page.getByRole("heading", { name: "Set up your session" })).toBeVisible();
  await expect(first).toBeVisible();

  await page.getByRole("tab", { name: "+ New session" }).click();
  await page.getByRole("button", { name: "Close U2 placement cases-2" }).click();
  await expect(second).toHaveCount(0);
  await expect(first).toBeVisible();
});

test("a file that is not an export is refused with a message", async ({ page }) => {
  await page.goto(LAUNCHER);
  await page.getByLabel("Open an exported file").setInputFiles({
    name: "notes.zip", mimeType: "application/zip", buffer: Buffer.from("not a bundle"),
  });
  await expect(page.getByRole("alert")).toContainText("not a GloPTEM bundle");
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

test("a past experiment opens from its folder, with the registration saved there", async ({ page }) => {
  const name = `Past ${Date.now()}`;
  await page.goto(LAUNCHER);
  await page.getByRole("tab", { name: "+ New session" }).or(page.getByRole("heading", { name: "Set up your session" })).first().click();
  await page.getByRole("button", { name: "Open past experiment" }).click();
  const open = page.getByRole("button", { name: "Open experiment" });
  await expect(open).toBeDisabled();
  await page.getByRole("button", { name: "Browse" }).click();
  const picker = page.getByRole("dialog", { name: "Choose experiment" });
  await picker.getByLabel("Directory path").fill("/tmp/gloptem-e2e");
  await picker.getByRole("button", { name: "Go" }).click();
  await picker.getByRole("button", { name: "u2.gloptem.zip" }).click();
  const found = page.getByRole("group", { name: "What was found" });
  await expect(found.getByRole("radio", { name: /Use the saved registration/ })).toBeChecked();
  await expect(found).toContainText("not beside it");
  await page.getByLabel("Session name").fill(name);
  await open.click();
  await expect(page.getByRole("tab", { name })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("heading", { name: "Acquisitions" })).toBeVisible();
  await page.getByText("Export", { exact: true }).click();
  await page.getByRole("button", { name: "Save beside the data" }).click();
  await expect(page.getByText("Use Download instead")).toBeVisible(); // its files are not on this computer
  await page.getByRole("button", { name: `Close ${name}` }).click();
});

test("what is in a folder is shown before it is opened", async ({ page }) => {
  let started: Record<string, unknown> = {};
  const saved = { path: "/data/x/Lamella_2026-12-16.gloptem.zip", name: "Lamella", exported_at: "2026-12-16T10:00:00", images: 93, matches: 3, covered: 93, problem: "" };
  await page.route("**/api/setup/inspect?*", route => route.fulfill({ json: { path: "/data/x", name: "Lamella", watch: "/data/x", files: 95, exports: [saved] } }));
  await page.route("**/api/setup/start", route => { started = route.request().postDataJSON(); return route.fulfill({ status: 400, json: { detail: "Stopped by the test" } }); });
  await page.goto(LAUNCHER);
  await page.getByRole("tab", { name: "+ New session" }).or(page.getByRole("heading", { name: "Set up your session" })).first().click();
  await page.getByRole("button", { name: "Open past experiment" }).click();
  await page.getByLabel("File or folder").fill("/data/x");
  await page.getByLabel("File or folder").press("Enter");
  const found = page.getByRole("group", { name: "What was found" });
  await expect(found).toContainText("95 microscope files");
  await expect(found).toContainText("2 files not in it will be registered");
  await page.getByRole("button", { name: "Open experiment" }).click();
  await expect(page.getByRole("alert").first()).toContainText("Stopped by the test");
  expect(started).toMatchObject({ mode: "new", watch: ["/data/x"], include_existing: true, registration: saved.path, host: "" });
  await found.getByRole("radio", { name: /Register again/ }).check();
  await page.getByRole("button", { name: "Open experiment" }).click();
  await expect.poll(() => started.registration).toBe("");
});
