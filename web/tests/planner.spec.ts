import { expect, test } from "@playwright/test";

for (const width of [320, 768, 1024, 1440]) {
  test("estimate at " + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 950 });
    await page.goto("/");
    await expect(page.locator("svg.fallback")).toBeVisible();
    await expect(
      page.getByRole("heading", { name: /Give your agent/ }),
    ).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    if (process.env.EVIDENCE)
      await page.screenshot({
        path: process.env.EVIDENCE + "/home-" + width + ".png",
      });
    const range = page.getByRole("slider", { name: "Protected reserve" });
    await range.press("ArrowRight");
    await expect(
      page
        .getByLabel("Protected reserve", { exact: true })
        .filter({ visible: true })
        .last(),
    ).toHaveValue("0.400001");
    await page.getByLabel("Base balance").fill("1.2");
    await page.getByRole("button", { name: "Compare jobs" }).click();
    await expect(page.locator(".job")).toHaveCount(2);
    await expect(page.locator(".job").first()).toContainText("Base balance");
    await page.reload();
    await page.getByRole("button", { name: "Last preview" }).click();
    await expect(page.locator(".job")).toHaveCount(2);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
  });
}

test("forwarding preview saves one reservation, never a payment", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Compare jobs" }).click();
  await expect(page.locator(".job").first()).toContainText("Circle forwarding");
  await expect(page.locator(".job").last()).toContainText("Protected reserve");
  await page.getByLabel("First priority").selectOption("yieldblox");
  await expect(page.locator(".job")).toHaveCount(0);
  await page.getByRole("button", { name: "Compare jobs" }).click();
  await expect(page.locator(".job").first()).toContainText("YieldBlox V2");
  await expect(page.locator(".job").last()).toContainText("Protected reserve");
});

test("WebGL and non-WebGL paths stay usable", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/");
  await expect(page.locator("canvas.ready, svg.fallback")).toHaveCount(1);
  await page.getByRole("link", { name: "Run free research" }).click();
  await expect(page.locator(".net")).toBeVisible();
});

test("display an uncapped shortfall before fees", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  await page.goto("/");
  await page.getByLabel("Price per job").fill("1.8");
  await expect(page.getByText("0.8 USDC short")).toBeVisible();
  await expect(page.getByText("Preview only · No funds move")).toBeVisible();
});

test("the reserve alone changes whether two jobs fit", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Protected reserve", { exact: true }).last().fill("0");
  await page.getByRole("button", { name: "Compare jobs" }).click();
  await expect(page.locator(".job")).toHaveCount(2);
  await expect(page.locator(".job").last()).toContainText("Circle forwarding");
  await page
    .getByLabel("Protected reserve", { exact: true })
    .last()
    .fill("0.4");
  await page.getByRole("button", { name: "Compare jobs" }).click();
  await expect(page.locator(".job").last()).toContainText("Protected reserve");
});
