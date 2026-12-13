import { defineConfig } from "@playwright/test";

// Live mic test run (10 cases) against the local Gemini Live stack. The runner drives the
// browser; the presenter only speaks from the phone prompter. Run via scripts/run-live10.ps1.
export default defineConfig({
  testDir: "../tests/demo",
  testMatch: /\.live10\.spec\.ts$/,
  workers: 1,
  retries: 0,
  timeout: 30 * 60 * 1000,
  reporter: [["list"]],
  use: {
    baseURL: process.env.LIVE10_URL ?? "http://127.0.0.1:3000",
    headless: false,
    channel: "chrome",
    viewport: null,
    permissions: ["microphone"],
    video: "off",
    actionTimeout: 20_000,
    launchOptions: {
      args: ["--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required", "--window-size=1366,900"],
      ignoreDefaultArgs: ["--enable-automation"],
    },
  },
});
