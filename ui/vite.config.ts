import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

const target = loadEnv("development", ".", "GLOPTEM_").GLOPTEM_API || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  build: { outDir: "../src/gloptem/server/static", emptyOutDir: true, chunkSizeWarningLimit: 1500 },
  server: { proxy: { "/api": { target, ws: true } } },
});
