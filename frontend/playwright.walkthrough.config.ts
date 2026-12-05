import { defineConfig } from "@playwright/test";

// Slow, headed, narrated walkthrough of the Sutra prototype.
// Run via: powershell -File scripts/run-e2e-walkthrough.ps1
const slowMo = Number(process.env.SUTRA_WALK_SLOWMO_MS ?? 600);

export default defineConfig({
  testDir: "../tests/e2e",
  testMatch: /walkthrough\.spec\.ts$/,
  workers: 1,
  fullyParallel: false,
  timeout: 10 * 60 * 1000,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report-walkthrough" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:3000",
    headless: process.env.SUTRA_WALK_HEADLESS === "1",
    viewport: { width: 1480, height: 900 },
    video: "on",
    trace: "retain-on-failure",
    launchOptions: { slowMo },
  },
});
