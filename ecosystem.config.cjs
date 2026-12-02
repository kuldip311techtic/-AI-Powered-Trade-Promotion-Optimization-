/**
 * PM2 process file for the TPO POC.
 *
 * Backend  → http://0.0.0.0:77
 * Frontend → http://0.0.0.0:66  (serves frontend/dist)
 *
 * Before first start on the server:
 *   make setup
 *   # set APP_ENV=production, DATABASE_URL, LLM keys in .env
 *   cd frontend && VITE_API_URL=http://YOUR_HOST:77 npm run build
 *   npm install -g serve   # if needed
 *   pm2 start ecosystem.config.cjs
 *   pm2 save && pm2 startup
 *
 * Note: ports 66 and 77 are privileged (<1024). Run PM2 as root,
 * or use setcap / authbind, or put nginx in front on 80/443.
 */
module.exports = {
  apps: [
    {
      name: "tpo-backend",
      cwd: "./backend",
      script: ".venv/bin/uvicorn",
      args: "app.main:app --host 0.0.0.0 --port 77 --workers 2",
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
      script: "npx",
      args: "serve -s dist -l 66",
      interpreter: "none",
      env: {
        NODE_ENV: "production",
      },
      max_memory_restart: "256M",
      time: true,
    },
  ],
};
