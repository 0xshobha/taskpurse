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
    const [brief] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("link", { name: "Save public research brief" }).click(),
    ]);
    const stream = await brief.createReadStream();
    let text = "";
    for await (const chunk of stream) text += chunk.toString();
    expect(text).toContain(
      "content_sha256 = 0d85fb80661a6676e63d9f0a3a6f238d2bcd77629d64cf5cf2e4e8623a2243dc",
    );
    expect(text).toContain(
      "pool = yieldblox\n- start = 65943628\n- count = 8\n- follow = 24",
    );
    expect(text).toContain("ba4547d022cf");
    await expect(
      page.getByRole("link", { name: "Agent dispatch" }),
    ).toHaveAttribute("href", /d4edaed00f7b72/);
    const stellarProof = page.getByText("Verify the Stellar events");
    await stellarProof.click();
    await expect(page.locator(".run")).toContainText(
      "0779017d698a629cb2d899c2c68c16c2250c2de478506d7654fcfdb94ecc7087",
    );
    await expect(
      page.getByRole("link", { name: "Signed code upload" }),
    ).toHaveAttribute("href", /20f607ced86/);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    await stellarProof.click();
    await expect(page.locator(".credit")).toContainText("71739963");
    await expect(page.locator(".credit")).toContainText("0.052273");
    await expect(page.locator(".credit")).toContainText("0.0058026 test XLM");
    await expect(page.locator(".sale")).toContainText("71748280");
    await expect(
      page.getByRole("link", { name: "Payment block" }),
    ).toHaveAttribute("href", /0x17e2f00da6d9/);
    await expect(page.locator(".run")).toContainText(
      "Matches the recovered report.",
    );
    await expect(page.locator(".sale")).toContainText("payments disabled");
    expect(text).toContain("matches the saved report");
    await page.getByText("Check the order").click();
    await expect(page.locator(".sale")).toContainText(
      "0xba639f128abbfc4b8ea202365b1630ea7399f8020d1bb9490743d5ac586937f9",
    );
    await expect(page.locator(".sale")).toContainText("0.6 test USDC paid");
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    await page.getByText("Check the order").click();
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

test("recheck only the unavailable payment evidence", async ({ page }) => {
  test.setTimeout(155000);
  await page.setViewportSize({ width: 320, height: 860 });
  let researchReads = 0;
  const writes: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/api/v1/run/research")) researchReads++;
    if (request.method() !== "GET") writes.push(request.method());
  });
  await page.route("**/api/v1/run", (route) => route.abort(), { times: 1 });
  await page.goto("/run");
  await expect(page.getByText(/couldn’t verify the full record/)).toBeVisible();
  await expect(page.locator(".sale")).toHaveCount(0);
  await expect(
    page.getByRole("link", { name: "Save public research brief" }),
  ).toBeVisible({ timeout: 99000 });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator(".sale")).toContainText("71748280");
  expect(researchReads).toBe(1);
  expect(writes).toEqual([]);
});

test("keep the treasury in place while the answer loads on a phone", async ({
  page,
}) => {
  test.setTimeout(130000);
  await page.setViewportSize({ width: 390, height: 900 });
  let release!: () => void;
  const ready = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/v1/run/research", async (route) => {
    await ready;
    await route.continue();
  });
  await page.goto("/run");
  const treasury = page.locator(".runSection").nth(1);
  await expect(treasury).toContainText("0.447727 test USDC left");
  await page.evaluate(() => document.fonts.ready);
  const before = (await treasury.boundingBox())!;
  release();
  await expect(page.locator(".run")).toContainText(
    "Matches the recovered report.",
    { timeout: 99000 },
  );
  const after = (await treasury.boundingBox())!;
  expect(Math.abs(after.y - before.y)).toBeLessThan(40);
});
