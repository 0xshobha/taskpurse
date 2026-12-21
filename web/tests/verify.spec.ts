import { test, expect } from "@playwright/test";

test("publish examples and exclude private records from search", async ({
  request,
  page,
}) => {
  await page.goto("/developers");
  const example = page.locator('a[href*="/api/v1/research?"]').first();
  await expect(example).toBeVisible();
  const schema = await request.get("/api/openapi.json");
  expect(schema.ok()).toBeTruthy();
  expect((await schema.json()).paths["/v1/research"].get).toBeTruthy();
  for (const path of ["/sitemap.xml", "/llms.txt"]) {
    const content = await (await request.get(path)).text();
    expect(content).toContain("/developers");
    expect(content).not.toContain("/previews");
    expect(content).not.toContain("/transfers/");
  }
  const fresh = await request.get("/api/v1/previews/latest");
  expect(fresh.headers()["x-robots-tag"]).toContain("noindex");
  expect(fresh.headers()["cache-control"]).toContain("no-store");
});

test("reject partial hashes before lookup", async ({ page }) => {
  await page.goto("/verify");
  const hash = page.getByLabel("Stellar Testnet transaction hash");
  await hash.fill("deadbeef");
  await page.getByRole("button", { name: "Verify transfer" }).click();
  expect(
    await hash.evaluate((x: HTMLInputElement) => x.validity.patternMismatch),
  ).toBeTruthy();
});

test("verify a public transfer in a narrow viewport", async ({ page }) => {
  const id = process.env.REFERENCE_BURN;
  test.skip(!id, "Supply a recent verified Stellar testnet burn");
  await page.setViewportSize({ width: 320, height: 850 });
  await page.goto("/verify");
  const hash = page.getByLabel("Stellar Testnet transaction hash");
  await hash.fill(id!);
  await page.getByRole("button", { name: "Verify transfer" }).click();
  const status = page.getByText("Public testnet records matched");
  await expect(status).toBeVisible();
  await expect(page.getByRole("link", { name: /Block \d/ })).toHaveAttribute(
    "href",
    /^https:\/\/sepolia\.basescan\.org\/tx\/0x/,
  );
  await page
    .getByText("Message nonce and identifiers", { exact: true })
    .click();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  if (process.env.EVIDENCE)
    await page.screenshot({
      path: process.env.EVIDENCE + "/check-320.png",
      fullPage: true,
    });
  await hash.fill("");
  await expect(status).toHaveCount(0);
});

test("verify the deployed fixed treasury without a wallet", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 980 });
  await page.goto("/verify");
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("link", { name: "Skip to content" }),
  ).toBeFocused();
  await page.route("**/api/v1/treasury", (route) => route.abort(), {
    times: 1,
  });
  await page.getByRole("button", { name: "Check treasury" }).click();
  const panel = page.locator(".treasury");
  await expect(panel).toContainText("Current contract state is unavailable");
  await expect(
    panel.getByRole("link", { name: "verify the recorded dispatch" }),
  ).toHaveAttribute("href", "/run");
  await expect(panel.locator(".verified")).toHaveCount(0);
  await page.getByRole("button", { name: "Retry treasury check" }).click();
  await expect(panel).toContainText("Deployment and code matched", {
    timeout: 35000,
  });
  await expect(panel).toContainText("0.4 test USDC");
  await expect(panel).toContainText("New dispatches blocked");
  await expect(panel).toContainText("0.047727 test USDC above the reserve");
  await expect(panel.getByRole("meter")).toHaveAttribute("value", "0.652273");
  await expect(panel).toContainText("of 0.66 test USDC");
  await panel.getByText("Contract and code hash").click();
  await expect(panel.locator("code").first()).toContainText("CBJTRQ6F");
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
  if (process.env.EVIDENCE)
    await panel.screenshot({
      path: process.env.EVIDENCE + "/treasury-320.png",
    });
});

test("copy public requests with the current origin on mobile", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.setViewportSize({ width: 320, height: 750 });
  await page.goto("/verify");
  await page.getByText("Expected recipient and cURL request").click();
  await expect(
    page.getByText("0x32e75afd623a2203876aca849099898e7869b2ab"),
  ).toBeVisible();
  for (const [name, path] of [
    ["transfer", "transfers/check"],
    ["YieldBlox", "follow"],
  ]) {
    if (name === "YieldBlox") await page.goto("/developers");
    await page
      .getByRole("button", { name: "Copy " + name + " command" })
      .click();
    const value = await page.evaluate(() => navigator.clipboard.readText());
    expect(value).toContain(new URL(page.url()).origin + "/api/v1/" + path);
    expect(value).toContain(
      name === "transfer" ? '"burn":"recorded"' : '"follow":16',
    );
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(320);
  }
});
