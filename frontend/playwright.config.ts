import { defineConfig } from "@playwright/test";

// The e2e run starts its own backend (fresh SQLite file, real pipeline, template-mode narrative) and the Vite dev
// server (proxying /api). Nothing is mocked: this is the spec's 5-step demo path against the real API.
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: "http://localhost:5173", headless: true, screenshot: "only-on-failure", trace: "retain-on-failure" },
  webServer: [
    {
      command:
        "rm -f ../storage/e2e.sqlite && mkdir -p ../storage && cd ../backend && APP_ENV=local DATABASE_URL=sqlite:///../storage/e2e.sqlite .venv/bin/python -m uvicorn app.main:app --port 8000",
      url: "http://localhost:8000/api/health",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "VITE_USE_MOCKS=false npm run dev -- --port 5173 --strictPort",
      url: "http://localhost:5173",
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
