import { test, expect } from "@playwright/test";

test.use({
  launchOptions: { args: ["--enable-unsafe-swiftshader"] },
  reducedMotion: "no-preference",
});
test("render the three-dimensional scale", async ({ page }) => {
  test.skip(!process.env.WEBGL, "Require WebGL on this host");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  await expect(page.locator("canvas.ready")).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  if (process.env.EVIDENCE)
    await page.screenshot({
      path: process.env.EVIDENCE + "/webgl-inspect.png",
    });
});
