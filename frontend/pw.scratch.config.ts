import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: [["list"]],
  outputDir: "/tmp/claude-1000/-home-techtic-Projects-Agents--AI-Powered-Trade-Promotion-Optimization-/9040ad8c-5906-4208-9bf2-46c6f7f114e9/scratchpad/pw-out",
  use: { baseURL: "http://localhost:5273", headless: true, screenshot: "only-on-failure", trace: "off" },
  webServer: [
    {
      command: "rm -f ../storage/e2e_ui.sqlite && mkdir -p ../storage && cd ../backend && APP_ENV=local CORS_ORIGINS='[\"http://localhost:5273\"]' DATABASE_URL=sqlite:///../storage/e2e_ui.sqlite .venv/bin/python -m uvicorn app.main:app --port 8101",
      url: "http://localhost:8101/api/health",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "VITE_USE_MOCKS=false VITE_API_URL=http://localhost:8101 npm run dev -- --port 5273 --strictPort",
      url: "http://localhost:5273",
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
