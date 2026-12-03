import { defineConfig } from "@playwright/test";

// The e2e run starts its own backend (fresh SQLite file, real pipeline, template-mode narrative) and the Vite dev
// server (proxying /api). Nothing is mocked: this is the spec's 5-step demo path against the real API.
// Ports default to the usual dev ports; set E2E_API_PORT / E2E_WEB_PORT (e.g. 18001 / 15173) to run next to `make dev`.
// The LLM keys are blanked so the run is always in template mode, whatever the repo-root .env holds.
const API_PORT = process.env.E2E_API_PORT ?? "8001";
const WEB_PORT = process.env.E2E_WEB_PORT ?? "5173";
// E2E_MODE=classic starts the backend in classic mode (TPO_MODE); unset = the backend default (scorecard mode).
// E2E_DB overrides the throwaway SQLite file (default ../storage/e2e.sqlite, relative to backend/).
const MODE_ENV = process.env.E2E_MODE ? `TPO_MODE=${process.env.E2E_MODE} ` : "";
const DB_FILE = process.env.E2E_DB ?? "../storage/e2e.sqlite";
const API_URL = `http://localhost:${API_PORT}`;
const WEB_URL = `http://localhost:${WEB_PORT}`;

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: WEB_URL, headless: true, screenshot: "only-on-failure", trace: "retain-on-failure" },
  webServer: [
    {
      command: `rm -f "${DB_FILE}" && mkdir -p ../storage && cd ../backend && ${MODE_ENV}APP_ENV=local DATABASE_URL=sqlite:///${DB_FILE} ANTHROPIC_API_KEY= OPENAI_API_KEY= CORS_ORIGINS=${WEB_URL},http://127.0.0.1:${WEB_PORT} .venv/bin/python -m uvicorn app.main:app --port ${API_PORT}`,
      url: `${API_URL}/api/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `VITE_API_URL=${API_URL} VITE_USE_MOCKS=false npm run dev -- --port ${WEB_PORT} --strictPort`,
      url: WEB_URL,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
