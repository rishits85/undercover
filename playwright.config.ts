import { defineConfig } from "@playwright/test";

// The tests run their own backend, dashboard and a stand-in for the agent
// service, on their own ports and database, so they never touch the servers
// started by `npm run dev`.
export const AGENT_STAND_IN = "http://127.0.0.1:8003";

export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/test-results",
  reporter: "list",
  use: { baseURL: "http://localhost:5174" },
  webServer: [
    {
      command: "node e2e/agent_stand_in.ts 8003",
      url: `${AGENT_STAND_IN}/api/health`,
    },
    {
      command:
        "uv run -m backend.seed && uv run -m uvicorn backend.main:app --port 8001",
      url: "http://127.0.0.1:8001/api/health",
      env: {
        UNDERCOVER_DB: "e2e/undercover.db",
        UNDERCOVER_AGENT: AGENT_STAND_IN,
      },
    },
    {
      command: "npx vite dashboard --port 5174 --strictPort",
      url: "http://localhost:5174",
      env: { UNDERCOVER_API: "http://127.0.0.1:8001" },
    },
  ],
});
