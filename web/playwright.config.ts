import { defineConfig } from "@playwright/test";

// Needs TEST_DATABASE_URL (see README). PYTHON names the interpreter that has
// the backend's requirements.
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  timeout: 60_000,
  // the installed Google Chrome, so no browser is downloaded
  use: { baseURL: "http://localhost:4173", channel: "chrome", trace: "retain-on-failure" },
  webServer: [
    {
      command: `"${process.env.PYTHON ?? "python"}" ../tests/e2e_server.py`,
      url: "http://127.0.0.1:8001/health",
      timeout: 120_000,
    },
    {
      command: "npm run build && npm run preview -- --port 4173 --strictPort",
      url: "http://localhost:4173",
      env: { VITE_API_URL: "http://localhost:8001" },
    },
  ],
});
