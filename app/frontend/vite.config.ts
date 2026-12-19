import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  appType: "mpa",
  server: {
    proxy: {
      "/ask": "http://127.0.0.1:8000",
      "/api": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
      "/voice": "http://127.0.0.1:8000",
    },
  },
  build: {
    rollupOptions: {
      input: {
        chat: "index.html",
        documents: "documents.html",
        data: "data.html",
        dashboard: "dashboard.html",
        workbench: "workbench.html",
      },
    },
  },
});
