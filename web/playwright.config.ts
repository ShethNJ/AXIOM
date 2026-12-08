/**
 * End-to-end journey (owned by wUI-test). Chromium only, 127.0.0.1 only, no external network.
 *   npm run e2e                       bundles web/dist (vite build), then runs e2e/*.spec.ts
 *   E2E_SKIP_BUILD=1 npm run e2e      reuse the existing web/dist
 *   CPATH_PYTHON=<python> npm run e2e choose the interpreter (default: C:/dev/cp-venv, else `python`)
 * Each Playwright worker starts its own backend (`python -m cpath.cli serve` on a free port, temp job store)
 * and reads the one-time login token from the server's stdout; see e2e/fixtures.ts.
 */
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  testIgnore: "mission-replay.spec.ts",
  globalSetup: "./e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0, // the login token is one-time: a retry would hide a real failure behind a new server
  timeout: 120_000,
  expect: { timeout: 15_000 },
  outputDir: "../var/e2e/test-results", // var/ is gitignored
  reporter: [["list"], ["json", { outputFile: "../var/e2e/results.json" }]],
  use: {
    ...devices["Desktop Chrome"],
    browserName: "chromium",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    actionTimeout: 15_000,
    navigationTimeout: 30_000,
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
});
