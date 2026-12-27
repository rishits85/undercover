import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  // Only `npm run dev` reads .env at the repo root. The tests (mode "test" and
  // "e2e") read it from dashboard/, which has none, and set their own values.
  envDir: mode === "development" ? resolve(import.meta.dirname, "..") : ".",
  server: {
    proxy: { "/api": process.env.UNDERCOVER_API ?? "http://127.0.0.1:8000" },
  },
  test: {
    environment: "jsdom",
    env: {
      VITE_SUPABASE_URL: "http://auth.test",
      VITE_SUPABASE_PUBLISHABLE_KEY: "test-key",
    },
    setupFiles: ["src/setupTests.ts"],
    coverage: {
      include: ["src/**"],
      exclude: ["src/main.tsx", "src/vite-env.d.ts"],
      thresholds: { statements: 80 },
    },
  },
}));
