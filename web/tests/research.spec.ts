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
test("separate gross withdrawal amounts and save the editor's source brief", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 920 });
  await page.goto("/research");
  await page.getByRole("button", { name: "Follow this position" }).click();
  await expect(page.locator(".volume")).toContainText("666,447.4288301 USDC", {
    timeout: 72000,
  });
  await expect(page.locator(".volume")).toContainText("0.09 USDC");
  await expect(page.locator(".follow")).toContainText("34 of the next 35");
  await expect(page.locator(".follow details .row")).toHaveCount(34);
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Save research brief" }).click(),
  ]);
  const stream = await file.createReadStream();
  let body = "";
  for await (const chunk of stream) body += chunk.toString();
  expect(body).toContain("666,447.5188301 USDC");
  expect(body).toContain(
    "90d5f8c0c0eeb3152d8fe123ef23fbb40758ccc69180b0c92c35e200627849cb",
  );
  expect(body.match(/effects\?limit=200/g)).toHaveLength(35);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
  if (process.env.EVIDENCE)
    await page
      .locator(".follow")
      .screenshot({ path: process.env.EVIDENCE + "/fixed-follow-320.png" });
  await page.getByRole("link", { name: /Read the next eight/ }).click();
  await expect(page).toHaveURL(/start=65934736&end=65934744/);
  await expect(page.locator(".net")).toContainText("−89,512.2930908");
});

test("copy the selected interval, advance to its follow-up and clear stale code", async ({
  page,
  context,
}) => {
  test.setTimeout(150000);
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.setViewportSize({ width: 320, height: 900 });
  await page.goto("/research?pool=yieldblox&start=65943628&end=65943636");
  const panel = page
    .locator("details")
    .filter({ hasText: "Run this investigation from code" });
  await panel.locator("summary").click();
  const copy = async (name: string) => {
    await panel.getByRole("button", { name: "Copy " + name }).click();
    await expect(panel.getByText("Copied").first()).toBeVisible();
    const text = await page.evaluate(() => navigator.clipboard.readText());
    expect(text).toBe(
      await panel
        .getByRole("button", { name: "Copy " + name })
        .locator("..")
        .locator("code")
        .textContent(),
    );
    return text;
  };
  const args = { pool: "yieldblox", start: 65943628, count: 8 };
  expect(JSON.parse(await copy("MCP request"))).toEqual({
    name: "taskpurse_check_pool",
    arguments: args,
  });
  expect(await copy("cURL command")).toContain(
    new URL(page.url()).origin +
      "/api/v1/research?pool=yieldblox&start=65943628&end=65943636",
  );
  await page.getByRole("button", { name: "Follow this position" }).click();
  await expect(panel).toContainText("taskpurse_follow_position", {
    timeout: 88000,
  });
  await expect(panel.getByText("Copied")).toHaveCount(0);
  const invocation = await copy("MCP request");
  expect(JSON.parse(invocation)).toEqual({
    name: "taskpurse_follow_position",
    arguments: { ...args, follow: 16 },
  });
  const cmd = await copy("cURL command");
  expect(cmd).toContain(
    `--json '{"pool":"yieldblox","start":65943628,"end":65943636,"follow":16}' '${new URL(page.url()).origin}/api/v1/follow'`,
  );
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
  if (process.env.EVIDENCE) {
    const fs = await import("node:fs/promises");
    await fs.writeFile(process.env.EVIDENCE + "/query.json", invocation);
    await fs.writeFile(process.env.EVIDENCE + "/query.txt", cmd);
    await panel.screenshot({ path: process.env.EVIDENCE + "/query.png" });
  }
  await page.getByRole("button", { name: /Did new lenders/ }).click();
  await expect(panel).not.toContainText("65943628");
  await expect(panel).toContainText("65944279");
  await expect(panel.getByText("Copied")).toHaveCount(0);
});
