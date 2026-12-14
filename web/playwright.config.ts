import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  timeout: 65000,
  workers: 1,
  use: { baseURL: "http://127.0.0.1:3032", reducedMotion: "reduce" },
  expect: { timeout: 45000 },
});
