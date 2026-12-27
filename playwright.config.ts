import { defineConfig } from "@playwright/test";

// The tests run their own backend, dashboard and stand-ins for the agent
// service, the judge and Supabase Auth, on their own ports and database, so they never
// touch the servers started by `npm run dev` or the real Supabase.
export const AGENT_STAND_IN = "http://127.0.0.1:8003";
export const AUTH_STAND_IN = "http://127.0.0.1:8005";
export const JUDGE_STAND_IN = "http://127.0.0.1:8004";
export const HANDLER_PASSWORD = "e2e-password";
export const SIGNED_IN_AS_DANA = "e2e/.auth/dana.json";

export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/test-results",
  reporter: "list",
  use: { baseURL: "http://localhost:5174" },
  projects: [
    { name: "sign-in", testMatch: /sign_in\.setup\.ts/ },
    {
      name: "dashboard",
      dependencies: ["sign-in"],
      use: { storageState: SIGNED_IN_AS_DANA },
    },
  ],
  webServer: [
    {
      command: "node e2e/agent_stand_in.ts 8003",
      url: `${AGENT_STAND_IN}/api/health`,
    },
    {
      command: "node e2e/judge_stand_in.ts 8004",
      url: `${JUDGE_STAND_IN}/health`,
    },
    {
      command: `node e2e/auth_stand_in.ts 8005 ${HANDLER_PASSWORD}`,
      url: `${AUTH_STAND_IN}/auth/v1/.well-known/jwks.json`,
    },
    {
      command:
        "uv run -m backend.seed && uv run -m uvicorn backend.main:app --port 8001",
      url: "http://127.0.0.1:8001/api/health",
      env: {
        UNDERCOVER_DB: "e2e/undercover.db",
        UNDERCOVER_AGENT: AGENT_STAND_IN,
        VITE_SUPABASE_URL: AUTH_STAND_IN,
        OPENROUTER_URL: JUDGE_STAND_IN,
        OPENROUTER_API_KEY: "e2e-key",
      },
    },
    {
      command: "npx vite dashboard --port 5174 --strictPort --mode e2e",
      url: "http://localhost:5174",
      env: {
        UNDERCOVER_API: "http://127.0.0.1:8001",
        VITE_SUPABASE_URL: AUTH_STAND_IN,
        VITE_SUPABASE_PUBLISHABLE_KEY: "e2e-publishable-key",
      },
    },
  ],
});
