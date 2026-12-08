import { defineConfig, devices } from "@playwright/test";

const baseURL = "http://127.0.0.1:4178";

export default defineConfig({
  testDir: "./e2e",
  testMatch: "mission-replay.spec.ts",
  outputDir: "./test-results/mission-replay",
  reporter: [["list"], ["json", { outputFile: "./test-results/mission-replay.json" }]],
  workers: 1,
  timeout: 60000,
  use: {
    ...devices["Desktop Chrome"],
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: { downloadsPath: "./test-results/downloads" },
  },
  webServer: {
    command: "node node_modules/vite/bin/vite.js --configLoader native --mode replay --host 127.0.0.1 --port 4178 --strictPort",
    url: baseURL + "/missions",
    reuseExistingServer: false,
    timeout: 30000,
  },
});
