import { type APIRequestContext, expect } from "@playwright/test";
import { AGENT_STAND_IN } from "../playwright.config";

// The tests stand in for the agent by calling the backend through the
// dashboard's proxy, as the agent's API client does.
export async function send(
  request: APIRequestContext,
  path: string,
  data: object,
  method: "post" | "put" = "post",
) {
  const response = await request[method](path, { data });
  expect(response.ok()).toBe(true);
  return (await response.json()) as Record<string, unknown>;
}

// The claims the backend has asked the stand-in for the agent service to resume.
export async function agentCalls(request: APIRequestContext) {
  const response = await request.get(`${AGENT_STAND_IN}/api/calls`);
  return (await response.json()) as string[];
}

// The dispatches and evaluations the backend has asked the stand-in to start.
export async function agentStarts(request: APIRequestContext) {
  const response = await request.get(`${AGENT_STAND_IN}/api/starts`);
  return (await response.json()) as { path: string; body: unknown }[];
}
