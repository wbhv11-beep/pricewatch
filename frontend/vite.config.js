import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Every request that starts with /api is forwarded to the Python backend (port 8000).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://localhost:8000", changeOrigin: false } },
  },
});
