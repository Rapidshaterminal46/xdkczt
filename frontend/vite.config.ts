// free signals: https://194-242-56-10.sslip.io/m/gh
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": "http://127.0.0.1:8765",
      "/healthz": "http://127.0.0.1:8765"
    }
  },
  build: {
    outDir: "../data/frontend-build",
    emptyOutDir: true,
    sourcemap: true
  }
});
