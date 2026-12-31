import { expect, test } from "@playwright/test";

test("staff can see savings and retry an interrupted comparison", async ({ page }) => {
  test.skip(!!process.env.GROUNDS_URL, "FastAPI streaming endpoint");
  await page.route("**/api/advice/stream", route => route.fulfill({
    contentType: "text/event-stream",
    body: 'data: {"run":1,"note":"Open lots"}\n\ndata: {"option":{"measure":"open_lots","lost":1,"title":"Open lots","needs":"","effects":[]}}\n\ndata: {"error":"busy"}\n\n',
  }), { times: 1 });
  await page.goto("/");
  await page.getByRole("button", {name: "I'm UVA staff"}).click();
  await expect(page.locator(".versus .good")).toContainText("Best single change so far");
  await expect(page.locator(".changes")).toContainText("min saved");
  await page.getByRole("button", {name: "Retry comparison"}).click();
  await expect(page.locator(".comparison-status")).toContainText("min saved per fan");
});
