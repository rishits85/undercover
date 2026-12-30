// A stand-in for the agent service, so the end-to-end tests never reach the one
// `npm run dev` starts. It records each claim the backend asks it to resume, on
// GET /api/calls, and each dispatch or evaluation it is asked to start, with its
// body, on GET /api/starts. The port comes from playwright.config.ts.
import { createServer } from "node:http";

const calls: string[] = [];
const starts: { path: string; body: unknown }[] = [];
const port = Number(process.argv[2]);

createServer((request, response) => {
  const url = request.url ?? "";
  const resume = /^\/api\/claims\/(CLM-\d+)\/resume$/.exec(url);
  response.setHeader("content-type", "application/json");
  if (request.method === "POST" && resume) {
    calls.push(resume[1]);
    response.statusCode = 202;
    response.end(JSON.stringify({ status: "accepted" }));
  } else if (
    request.method === "POST" &&
    (url === "/api/dispatches" || url === "/api/evaluations")
  ) {
    let text = "";
    request.on("data", (chunk: Buffer) => (text += chunk.toString()));
    request.on("end", () => {
      starts.push({ path: url, body: JSON.parse(text) as unknown });
      response.statusCode = 202;
      response.end(JSON.stringify({ status: "accepted" }));
    });
  } else if (request.method === "GET" && url === "/api/calls") {
    response.end(JSON.stringify(calls));
  } else if (request.method === "GET" && url === "/api/starts") {
    response.end(JSON.stringify(starts));
  } else if (request.method === "GET" && url === "/api/health") {
    response.end(JSON.stringify({ status: "ok" }));
  } else {
    response.statusCode = 404;
    response.end(JSON.stringify({ detail: "Not found" }));
  }
}).listen(port, "127.0.0.1");
