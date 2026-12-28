import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  plugins: [react()],
  build: { chunkSizeWarningLimit: 1400 },
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
