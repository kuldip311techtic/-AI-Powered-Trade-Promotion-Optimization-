# Deploying a POC

- On the server set `APP_ENV=production`, `DATABASE_URL`, `LLM_PROVIDER`, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`, and any other secrets as
  environment variables (for example a systemd `EnvironmentFile` or the hosting panel). Never in git.
  With `APP_ENV` staging or production, the app refuses to start if `DATABASE_URL` is missing or SQLite.
- The server database is created once by whoever owns the server. `make db-create` and `make db-reset` are
  local-only and refuse to run elsewhere.
- Backend: `uvicorn` (or `gunicorn` with uvicorn workers) behind a reverse proxy.
  Frontend: serve the `npm run build` output (`frontend/dist`) and set `VITE_API_URL` at build time.
- Tables are created from the models on startup. POCs have no migrations.
