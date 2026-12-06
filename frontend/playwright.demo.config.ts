import { defineConfig } from "@playwright/test";

// Demo-video runner: drives the hosted app full-screen in real Chrome with an on-screen
// teleprompter and pauses for the presenter's voice. Run via scripts/record-demo.ps1.
const windowed = process.env.DEMO_WINDOWED === "1";

export default defineConfig({
  testDir: "../tests/demo",
  testMatch: /\.demo\.spec\.ts$/,
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: 45 * 60 * 1000,
  reporter: [["list"]],
  use: {
    baseURL: process.env.DEMO_URL,
    headless: false,
    channel: process.env.DEMO_CHANNEL ?? "chrome",
    viewport: null,
    permissions: ["microphone"],
    video: "off",
    actionTimeout: 20_000,
    launchOptions: {
      args: [
        "--use-fake-ui-for-media-stream",
        "--autoplay-policy=no-user-gesture-required",
        windowed ? "--window-size=1366,860" : "--start-fullscreen",
      ],
      ignoreDefaultArgs: ["--enable-automation"],
    },
  },
});
