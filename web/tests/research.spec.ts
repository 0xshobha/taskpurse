import { expect, test } from "@playwright/test";
for (const width of [320, 768, 1024, 1440]) {
  test("public research at " + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 960 });
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));
    await page.goto("/research");
    await expect(
      page.getByRole("heading", {
        name: /15 withdrawals came from 1 position/,
      }),
    ).toBeVisible();
    await expect(page.locator(".net")).toContainText("−1,420,392.1990158");
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    if (process.env.EVIDENCE)
      await page.screenshot({
        path: process.env.EVIDENCE + "/research-" + width + ".png",
        fullPage: true,
      });
    await page.getByRole("button", { name: /Did new lenders/ }).press("Enter");
    await expect(
      page.getByRole("heading", { name: /Repayment explains/ }),
    ).toBeVisible();
    await expect(page.locator("#result-question")).toBeFocused();
    await expect(page.locator("#result-question")).toBeInViewport();
    await expect(page).toHaveURL(/case=inflow/);
    await page.reload();
    await expect(
      page.getByRole("heading", { name: /Repayment explains/ }),
    ).toBeVisible();
    await page.getByRole("button", { name: /Did 62/ }).click();
    await expect(page.locator(".net")).toContainText("−0.0000006");
    await page.getByText(/Inspect 1 ledger/).click();
    await expect(page.getByText(/Transfers −0.0000006/)).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    expect(errors).toEqual([]);
  });
}
test("unavailable source blocks results until retry", async ({ page }) => {
  await page.route("**/api/v1/research?*", (route) => route.abort(), {
    times: 1,
  });
  await page.goto("/research");
  await expect(page.locator(".net")).toHaveCount(0);
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.locator(".net")).toBeVisible();
  await page.getByText("Choose a ledger range").click();
  await page.getByLabel("End · excluded").fill("65934718");
  await page.getByRole("button", { name: "Read ledgers" }).click();
  await expect(page.getByText(/Select 1–8/)).toBeVisible();
  await page.getByLabel("End · excluded").fill("65934719");
  await page.getByRole("button", { name: "Read ledgers" }).click();
  await expect(page.getByText("Range checked")).toBeVisible();
});

test("follow the same YieldBlox position across both pages", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 920 });
  await page.goto("/research?case=repeat");
  await expect(page.locator(".net")).toContainText("−3.241598");
  await page.getByRole("button", { name: "Follow this position" }).click();
  await expect(
    page.getByText(
      "Yes. The same position withdrew 1.0804561 USDC on ledger 65943651 (16 of 16).",
    ),
  ).toBeVisible();
  await expect(page.locator(".track .repeat")).toHaveCount(1);
  await expect(
    page.getByRole("link", { name: "Ledger 65943651" }),
  ).toHaveAttribute("href", /ba4547d022cf/);
  await expect(page.locator(".follow")).toContainText("−1.0804561 USDC");
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  if (process.env.EVIDENCE) {
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    await page.screenshot({
      path: process.env.EVIDENCE + "/repeat-390.png",
      fullPage: true,
    });
  }
});
