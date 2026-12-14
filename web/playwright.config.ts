import { defineConfig, devices } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  fullyParallel: false,
  workers: 1,
  timeout: 30000,
  use: {
    baseURL: "http://127.0.0.1:13000",
    locale: "es-ES",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "desktop",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 1000 },
      },
    },
    {
      name: "tablet",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 768, height: 1024 },
      },
    },
    {
      name: "mobile",
      use: { ...devices["iPhone 13"], defaultBrowserType: "chromium" },
    },
  ],
  webServer: [
    {
      command:
        "uv run --locked --project api python api/scripts/serve_web_test_api.py",
      cwd: "..",
      url: "http://127.0.0.1:18000/health",
      reuseExistingServer: false,
    },
    {
      command:
        "uv run --locked --project web/server python web/server/server.py",
      cwd: "..",
      url: "http://127.0.0.1:13000/health",
      env: {
        CODEX_WEB_PORT: "13000",
        CODEX_WEB_API_BASE_URL: "http://127.0.0.1:18000/v1",
      },
      reuseExistingServer: false,
    },
  ],
});
