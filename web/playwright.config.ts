import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  timeout: 600_000,
  expect: { timeout: 240_000 },
  workers: 1,
  use: {
    viewport: { width: 900, height: 640 }, deviceScaleFactor: 0.65,
    baseURL: process.env.GROUNDS_URL || "http://127.0.0.1:8000",
    launchOptions: { executablePath: process.env.CHROMIUM_PATH, args: ["--enable-unsafe-swiftshader"] },
    screenshot: "only-on-failure",
  },
});
