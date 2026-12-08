/// <reference types="vitest/config" />
import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The backend (python -m cpath.cli serve / python -m cpath.api) binds 127.0.0.1 only.
const API_TARGET = process.env.CPATH_API ?? "http://127.0.0.1:8765";

export default defineConfig(({ mode }) => ({
  define: mode === "replay" ? { "import.meta.env.VITE_REPLAY": JSON.stringify("1") } : undefined,
  cacheDir: ".cache/vite",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  server: {
    host: "127.0.0.1",
    proxy: { "/api": { target: API_TARGET, changeOrigin: false } },
  },
  build: { outDir: "dist", sourcemap: true, chunkSizeWarningLimit: 1200 },
  test: {
    globals: true,
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
  },
}));
