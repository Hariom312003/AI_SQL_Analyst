import { defineConfig } from "@playwright/test";

// Expects the API, worker and web app to be running (see docs/DEPLOYMENT.md).
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  use: { baseURL: process.env.E2E_BASE_URL || "http://localhost:3000", screenshot: "only-on-failure" },
});
