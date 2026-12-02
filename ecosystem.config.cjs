/**
 * PM2 process file for the TPO POC.
 *
 * Backend  → http://0.0.0.0:9596
 * Frontend → http://0.0.0.0:9697  (vite preview of frontend/dist)
 *
 * Before first start on the server:
 *   make setup
 *   # set APP_ENV=production, DATABASE_URL, LLM keys in .env
 *   cd frontend && VITE_API_URL=http://YOUR_HOST:9596 npm run build
 *   pm2 start ecosystem.config.cjs
 *   pm2 save && pm2 startup
 */
module.exports = {
  apps: [
    {
      name: "tpo-backend",
      cwd: "./backend",
      script: ".venv/bin/uvicorn",
      args: "app.main:app --host 0.0.0.0 --port 9596 --workers 2",
      interpreter: "none",
      env: {
        APP_ENV: "production",
      },
      max_memory_restart: "512M",
      time: true,
    },
    {
      name: "tpo-frontend",
      cwd: "./frontend",
      script: "./node_modules/.bin/vite",
      args: "preview --host 0.0.0.0 --port 9697",
      interpreter: "none",
      env: {
        NODE_ENV: "production",
      },
      max_memory_restart: "256M",
      time: true,
    },
  ],
};
