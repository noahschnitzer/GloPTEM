import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

test("the session can be exported as one file, with or without images and older positions", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("status")).toContainText("Connected");
  await page.getByText("Export", { exact: true }).click();
  const link = page.getByRole("link", { name: "Download" });
  await expect(link).toHaveAttribute("href", "/api/export?previews=true&solutions=all");
  await page.getByLabel("Include the images").uncheck();
  await page.getByLabel("Keep only the latest positions").check();
  await expect(link).toHaveAttribute("href", "/api/export?previews=false&solutions=latest");
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(download.suggestedFilename()).toMatch(/\.gloptem\.zip$/);
  const bytes = await readFile(await download.path());
  expect(bytes.subarray(0, 2).toString()).toBe("PK"); // a zip file
});
