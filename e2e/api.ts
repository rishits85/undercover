import { type APIRequestContext, expect } from "@playwright/test";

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
