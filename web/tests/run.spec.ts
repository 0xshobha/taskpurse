import { test, expect } from "@playwright/test";

for (const width of [1440, 320])
  test("recompute public trial at " + width, async ({ page }) => {
    test.setTimeout(130000);
    await page.setViewportSize({ width, height: 1000 });
    const writes: string[] = [];
    page.on("request", (r) => {
      if (r.method() !== "GET") writes.push(r.method());
    });
    await page.goto("/");
    await page.getByRole("link", { name: "See the testnet run" }).click();
    await expect(page).toHaveURL(/\/run$/);
    await expect(page.locator(".run")).toContainText(
      "0.447727 test USDC left",
      { timeout: 45000 },
    );
    await expect(page.locator(".run")).toContainText(
      "1.0804561 USDC withdrawn again",
      { timeout: 99000 },
    );
    await expect(page.locator(".strip .hit")).toHaveCount(1);
    const compare = page.getByText("Reproduce this result");
    await compare.click();
    await expect(page.locator(".checksum code").first()).toHaveText(
      "0d85fb80661a6676e63d9f0a3a6f238d2bcd77629d64cf5cf2e4e8623a2243dc",
    );
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    await compare.click();
    await expect(
      page.getByRole("link", { name: "Agent dispatch" }),
    ).toHaveAttribute("href", /d4edaed00f7b72/);
    await expect(page.locator(".credit")).toContainText("71739963");
    await expect(
      page.getByRole("link", { name: "Ledger 65943651" }),
    ).toHaveAttribute("href", /ba4547d02/);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    expect(writes).toEqual([]);
    if (process.env.EVIDENCE)
      await page.screenshot({
        path: process.env.EVIDENCE + "/run-" + width + ".png",
        fullPage: true,
      });
  });
