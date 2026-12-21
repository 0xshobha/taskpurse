import { expect, test } from "@playwright/test";
import config from "../next.config";

test("allow the longest research read to return its own result or timeout", () => {
  // public_research in taskpurse/run.py enforces the 95-second API deadline.
  const researchDeadline = 95_000;
  expect(config.experimental?.proxyTimeout ?? 30_000).toBeGreaterThan(
    researchDeadline,
  );
});
