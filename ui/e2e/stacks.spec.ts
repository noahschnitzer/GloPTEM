import { expect, type Page, test } from "@playwright/test";

// Placing an image changes the session, so these tests have a server of their own.
test.use({ baseURL: "http://127.0.0.1:8126" });

const deck = (page: Page) => page.getByRole("button", { name: /unmatched images inside Overview/ });
const fan = (page: Page) => page.getByRole("region", { name: "Unmatched images inside Overview" });

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(deck(page)).toHaveAccessibleName(/^3 unmatched/);
});

test("unmatched images are stacked on the image they lie in, and turn like a card index", async ({ page }) => {
  await deck(page).click();
  await expect(fan(page)).toContainText("1 of 3");
  await expect(fan(page)).toContainText("definitely inside Overview");
  const first = await fan(page).locator("strong").innerText();
  await page.keyboard.press("ArrowRight");
  await expect(fan(page)).toContainText("2 of 3");
  await expect(fan(page).locator("strong")).not.toHaveText(first);
  await fan(page).hover();
  await page.mouse.wheel(0, 70);
  await expect(fan(page)).toContainText("3 of 3");
  await fan(page).getByLabel("Stage error").fill("5000");
  await expect(fan(page)).toContainText("probably inside Overview");
  await fan(page).getByRole("button", { name: "Close" }).click();
  await expect(fan(page)).toHaveCount(0);

  // Choosing one in the list opens its stack at that card.
  await page.locator("aside section").first().getByRole("button", { name: /^Smaller than its uncertainty/ }).click();
  await expect(fan(page).locator("strong")).toHaveText("Smaller than its uncertainty");
  await page.getByLabel("Stack unmatched").uncheck();
  await expect(fan(page)).toHaveCount(0);
  await expect(deck(page)).toHaveCount(0);
});

test("an image is placed by hand from its stack, and goes back when that is rejected", async ({ page }) => {
  await page.locator("aside section").first().getByRole("button", { name: /^Not matched yet/ }).click();
  await fan(page).getByRole("button", { name: /^Place here/ }).click();
  const placing = page.getByRole("group", { name: "Place by hand" });
  const map = (await page.locator(".map").boundingBox())!;
  await page.waitForTimeout(300);
  await page.mouse.click(map.x + 20, map.y + map.height / 2); // beside the overview
  await expect(placing.getByRole("alert")).toContainText("outside the image");
  await page.mouse.move(map.x + map.width / 2, map.y + map.height / 2);
  await page.mouse.click(map.x + map.width / 2, map.y + map.height / 2);
  await expect(placing).toHaveCount(0);
  const details = page.locator("aside section").nth(1);
  await expect(details).toContainText("By hand");
  await expect(fan(page)).toHaveCount(0); // still selected, but no longer in a stack
  await details.getByRole("button", { name: "Reject this match" }).last().click();
  await expect(fan(page).locator("strong")).toHaveText("Not matched yet");
});
