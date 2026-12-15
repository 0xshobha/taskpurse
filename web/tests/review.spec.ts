import { expect, test, type Page } from "@playwright/test";
import {
  columns,
  normalize,
  parseRows,
  instructions,
  displayUsdc,
} from "../app/verify/review";

const burn = "d4edaed00f7b72fe576e5f3f6ded637c2def17e625289d8dd2ca8611c8bc5326";
const deposit =
  "8f2151bd9c4f14c10cd3df33bb3411e462c3187fdc2ac37e95ea41fae7ed845d";
const recipient = "0x32e75afd623a2203876aca849099898e7869b2ab";
const path = "**/api/v1/transfers/check";
const url = "https://stellar.expert/explorer/testnet/tx/" + burn;
const horizon = "https://horizon-testnet.stellar.org/transactions/" + burn;
const evidence = process.env.EVIDENCE;
const status = (page: Page) => page.getByText("Public testnet records matched");
const input = (page: Page) =>
  page.getByLabel("Stellar Testnet transaction hash");
const press = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true }).click();

async function download(page: Page, name: string) {
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name, exact: true }).click(),
  ]);
  const stream = await file.createReadStream();
  let body = "";
  for await (const chunk of stream) body += chunk.toString();
  return body;
}

test("normalize supported public links and preserve exact amounts", () => {
  for (const ref of [
    burn,
    " " + burn.toUpperCase() + " ",
    url,
    url + "/",
    horizon,
  ])
    expect(normalize(ref)).toEqual(burn);
  for (const ref of [
    burn + "0",
    burn.slice(1),
    "0x" + burn,
    horizon + "?x=2",
    url.replace("testnet", "public"),
    "http://invalid/" + burn,
  ])
    expect(() => instructions(ref)).toThrow();
  for (const amount of ["0", "-1", "1e9", "1.0000001", "9".repeat(32)])
    expect(() => instructions(burn, recipient, amount)).toThrow();
  expect(() => instructions(burn, "0x" + "0".repeat(40))).toThrow();
  expect(displayUsdc("9007199254.740993")).toEqual("9,007,199,254.740993");
  expect(displayUsdc("0.600000")).toEqual("0.60");
  expect(
    parseRows(
      columns +
        "\r\n" +
        horizon +
        "\t" +
        recipient +
        "\t0.60\t0.66\n" +
        deposit,
    ),
  ).toEqual([
    { burn, recipient, credit_usdc: "0.60", max_debit_usdc: "0.66" },
    { burn: deposit },
  ]);
  expect(() => parseRows([burn, url].join("\n"))).toThrow("Row 2");
  expect(() => parseRows([burn, "", "", "", "1"].join(","))).toThrow("four");
  expect(() =>
    parseRows(
      Array.from({ length: 11 }, (_, i) => i.toString().padStart(64, "0")).join(
        "\n",
      ),
    ),
  ).toThrow("10 transfers");
});

test("prevent truncated, wrong-network, duplicate and incomplete requests", async ({
  page,
}) => {
  let calls = 0;
  await page.route(path, (route) => {
    calls++;
    return route.abort();
  });
  await page.goto("/verify");
  await input(page).fill(burn + "b");
  await expect(input(page)).toHaveValue(burn + "b");
  await press(page, "Verify transfer");
  await expect(page.locator("form").getByRole("alert")).toContainText(
    "64-character",
  );
  await input(page).fill("0x" + burn);
  await press(page, "Verify transfer");
  await expect(page.locator("form").getByRole("alert")).toContainText(
    "original Stellar burn",
  );
  await input(page).fill(url);
  await expect(input(page)).toHaveValue(burn);
  await page.getByText("Compare instructions").click();
  await page.getByLabel("Maximum debit").fill("0.0000001");
  await press(page, "Verify transfer");
  await expect(page.locator("form").getByRole("alert")).toContainText(
    "six decimals",
  );
  await press(page, "Batch review");
  await page.getByLabel("Stellar burns").fill(url + "\n" + burn);
  await press(page, "Review transfers");
  await expect(page.locator("form").getByRole("alert")).toContainText(
    "Duplicate burn",
  );
  const template = page.getByRole("link", { name: "Download CSV template" });
  await expect(template).toHaveCount(0);
  await page.getByText("Spreadsheet format").click();
  await expect(template).toBeVisible();
  expect((await download(page, "Download CSV template")).trim()).toBe(columns);
  expect(calls).toBe(0);
});

test("edit and stop prevent stale lookups and further batch requests", async ({
  page,
}) => {
  let calls = 0;
  await page.route(path, async (route) => {
    calls++;
    await route.request().response();
  });
  await page.goto("/verify");
  await input(page).fill(horizon);
  await input(page).press("Enter");
  await expect.poll(() => calls).toBe(1);
  await input(page).fill(deposit);
  await expect(page.getByText("Reading public records…")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Verify transfer" }),
  ).toBeVisible();
  await press(page, "Batch review");
  await page.getByLabel("Stellar burns").fill(burn + "\n" + deposit);
  await press(page, "Review transfers");
  await expect.poll(() => calls).toBe(2);
  await press(page, "Stop checking");
  await expect(page.getByText("Check stopped")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Retry open rows" }),
  ).toBeVisible();
  await expect(status(page)).toHaveCount(0);
  expect(calls).toBe(2);
});

test("a watch is opt-in, finite and stops on edit", async ({ page }) => {
  await page.clock.install();
  let calls = 0;
  await page.route(path, (route) => {
    calls++;
    return route.fulfill({
      json: {
        instructions: { burn },
        stage: "circle",
        recorded: false,
        status: "awaiting_circle",
        ledger: 1,
        checked_at: "2026-12-14T19:00:00Z",
        guidance: "Wait for Circle.",
        retryable: true,
        stellar_url: horizon,
        circle_url: "https://iris-api-sandbox.circle.com/",
        mint: null,
        credit: null,
        differences: [],
      },
    });
  });
  await page.goto("/verify");
  await input(page).fill(burn);
  await press(page, "Verify transfer");
  const watch = page.getByRole("button", { name: /Watch for up to/ });
  await expect(watch).toBeVisible();
  await page.clock.fastForward(95000);
  expect(calls).toBe(1);
  await watch.click();
  for (let left = 3; left > 0; left--) {
    await expect(page.getByRole("status").first()).toContainText(
      left + " more reads",
    );
    await page.clock.fastForward(30500);
  }
  await expect(page.getByText(/Watch finished/)).toBeVisible();
  expect(calls).toBe(4);
  await watch.click();
  await input(page).fill(deposit);
  await page.clock.fastForward(95000);
  expect(calls).toBe(4);
  await expect(status(page)).toHaveCount(0);
});

test("one-click transfer reconciles public sources and flags a one-millionth difference", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.setViewportSize({ width: 1366, height: 860 });
  await page.goto("/verify");
  const example = page.getByRole("button", {
    name: "Check Nightshift example",
  });
  await expect(example).toBeInViewport();
  if (evidence)
    await page.screenshot({
      path: evidence + "/transfer-start.png",
      fullPage: true,
    });
  await example.focus();
  await page.keyboard.press("Enter");
  await expect(status(page)).toBeVisible();
  await expect(page.getByText("Matches", { exact: true })).toHaveCount(2);
  await expect(
    page.getByText("0.652273 of 0.66 test USDC", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Job d475a6db-8a1a-5fca-84c0-15360932ef7e"),
  ).toBeVisible();
  await expect(input(page)).toHaveValue(burn);
  await expect(
    page.getByRole("heading", { name: "0.60 test USDC arrived" }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Ledger 6249240" }),
  ).toHaveAttribute("href", horizon);
  await expect(
    page.getByRole("link", { name: "Forwarding fee" }),
  ).toHaveAttribute("href", /iris-api-sandbox/);
  await expect(
    page.getByRole("link", { name: "Check the seller payment" }),
  ).toHaveAttribute("href", "/run#order");
  for (const width of [1440, 1024, 768, 375, 320]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
    if (evidence)
      await page.screenshot({
        path: evidence + "/transfer-" + width + ".png",
        fullPage: true,
      });
  }
  await page.getByText("Message nonce and identifiers").click();
  await press(page, "Copy Stellar burn hash");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(burn);
  await page.getByText("Compare instructions").click();
  await expect(page.getByLabel("Expected Base recipient")).toHaveValue(
    recipient,
  );
  await page.getByLabel("Expected credit").fill("0.600001");
  await expect(status(page)).toHaveCount(0);
  await press(page, "Verify transfer");
  await expect(
    page.getByText("Instructions differ", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Differs", { exact: true })).toHaveCount(1);
  const saved = JSON.parse(await download(page, "JSON"));
  expect(saved.rows[0].report.differences).toEqual(["credit"]);
  expect(saved.rows[0].report.credit.credit_usdc).toBe("0.600000");
  expect(saved.confirmed_only.credit_usdc).toBe("0.000000");
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
});

test("real batch retries only interrupted rows and exports only confirmed totals", async ({
  page,
}) => {
  test.skip(
    !process.env.REFERENCE_BURN,
    "Checks the recorded deposit while RPC history is available",
  );
  const calls: string[] = [];
  await page.route(path, (route) => {
    const id = route.request().postDataJSON().burn;
    calls.push(id);
    if (id === deposit && calls.length === 2) return route.abort();
    return route.continue();
  });
  await page.goto("/verify");
  await press(page, "Batch review");
  await page
    .getByLabel("Stellar burns")
    .fill(columns + "\n" + url + "," + recipient + ",0.60,0.66\n" + deposit);
  await press(page, "Review transfers");
  await expect(
    page.getByText(/1 confirmed · 0 to review · 1 open/),
  ).toBeVisible();
  await press(page, "Retry open rows");
  await expect(
    page.getByText(/1 confirmed · 1 to review · 0 open/),
  ).toBeVisible();
  expect(calls).toEqual([burn, deposit, deposit]);
  await expect(
    page.getByText(/0.60 credited \+ 0.052273 fees = 0.652273/),
  ).toBeVisible();
  await page.getByRole("button", { name: /8f2151bd/ }).click();
  await expect(page.getByText(/separate operation/)).toBeVisible();
  await expect(status(page)).toHaveCount(0);
  const json = JSON.parse(await download(page, "JSON"));
  expect(json.rows.map((r: { status: string }) => r.status)).toEqual([
    "confirmed",
    "unsupported",
  ]);
  expect(json.confirmed_only).toEqual({
    credit_usdc: "0.600000",
    fee_usdc: "0.052273",
    debit_usdc: "0.652273",
  });
  const csv = (await download(page, "CSV")).trim().split("\r\n");
  expect(csv).toHaveLength(3);
  expect(csv[0]).toContain("credit_status");
  expect(csv[0]).toContain("base_mint_tx");
  expect(csv[1]).toContain("confirmed,complete");
  expect(csv[1]).toContain(
    "Stellar Testnet,Base Sepolia,yes,d475a6db-8a1a-5fca-84c0-15360932ef7e,unchecked,unchecked",
  );
  expect(csv[2]).toContain(
    "Stellar Testnet,Base Sepolia,no,,unchecked,unchecked",
  );
  expect(csv[2]).toContain("unsupported,stellar");
  await page.setViewportSize({ width: 320, height: 870 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
  if (evidence)
    await page.screenshot({
      path: evidence + "/batch-320.png",
      fullPage: true,
    });
});
