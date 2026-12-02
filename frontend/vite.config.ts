import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  envDir: "..", // read VITE_API_URL from the repo-root .env (the one place the backend port is set)
  server: { port: 5173 },
});
