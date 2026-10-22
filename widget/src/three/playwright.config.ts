import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: ".", testMatch: "browser.spec.ts", workers: 1, retries: 0, timeout: 30_000,
  outputDir: "test-results",
  use: { baseURL: "http://127.0.0.1:8035", viewport: { width: 1440, height: 1000 },
    launchOptions: { executablePath: process.env.RIG_CHROMIUM_EXECUTABLE,
      args: ["--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] } },
});
