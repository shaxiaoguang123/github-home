import { defineConfig, devices } from "@playwright/test";
import { evidencePath } from "./e2e/evidence";
const historical = ["**/next_research.spec.ts", "**/product_reading.spec.ts"];
export default defineConfig({
  testDir: "./e2e",
  testIgnore: process.env.E2E_SUITE === "flows" ? ["**/visual.spec.ts"] : [],
  timeout: 90000,
  expect: { timeout: 12000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [
    ["list"],
    ["json", { outputFile: evidencePath("playwright-results.json") }],
    [
      "html",
      {
        outputFolder: process.env.E2E_EVIDENCE_DIR
          ? evidencePath("html")
          : "../playwright-report",
        open: "never",
      },
    ],
  ],
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : [
        {
          command:
            "uv run --directory .. --locked python scripts/e2e_server.py",
          url: "http://127.0.0.1:8137/api/health",
          timeout: 120000,
          reuseExistingServer: false,
          stdout: "ignore",
          stderr: "pipe",
        },
        {
          command:
            "uv run --directory .. --locked python scripts/e2e_server.py --legacy-research",
          url: "http://127.0.0.1:8141/api/health",
          timeout: 120000,
          reuseExistingServer: false,
        },
      ],
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://127.0.0.1:8137",
    trace: "on",
    screenshot: "only-on-failure",
    video: process.env.E2E_VIDEO === "off" ? "off" : "retain-on-failure",
    actionTimeout: 15000,
    launchOptions: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE
      ? {
          executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE,
          args: ["--no-sandbox", "--disable-dev-shm-usage"],
        }
      : undefined,
  },
  projects: [
    {
      name: "legacy-research",
      testMatch: historical,
      use: {
        ...devices["Desktop Chrome"],
        baseURL:
          process.env.E2E_LEGACY_BASE_URL ||
          process.env.E2E_BASE_URL ||
          "http://127.0.0.1:8141",
      },
    },
    ...(process.env.E2E_WEBKIT
      ? [
          {
            name: "webkit",
            testMatch: [
              "**/v3*.spec.ts",
              "**/import_recovery.spec.ts",
              "**/responsive.spec.ts",
            ],
            use: { ...devices["Desktop Safari"], launchOptions: {} },
          },
        ]
      : []),
    {
      name: "chromium",
      testIgnore: [
        ...historical,
        ...(process.env.E2E_SUITE === "flows" ? ["**/visual.spec.ts"] : []),
      ],
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 900 },
      },
    },
  ],
  outputDir: process.env.E2E_EVIDENCE_DIR
    ? evidencePath("traces")
    : "../test-results",
});
