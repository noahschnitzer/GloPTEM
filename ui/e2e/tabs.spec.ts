import { expect, test } from "@playwright/test";

const LAUNCHER = "http://127.0.0.1:8126";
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
