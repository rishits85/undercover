// A stand-in for the agent service, so the end-to-end tests never reach the one
// `npm run dev` starts. It records each claim the backend asks it to resume and
// lists them on GET /api/calls. The port comes from playwright.config.ts.
import { createServer } from "node:http";

const calls: string[] = [];
const port = Number(process.argv[2]);

createServer((request, response) => {
  const resume = /^\/api\/claims\/(CLM-\d+)\/resume$/.exec(request.url ?? "");
  response.setHeader("content-type", "application/json");
  if (request.method === "POST" && resume) {
    calls.push(resume[1]);
    response.statusCode = 202;
    response.end(JSON.stringify({ status: "accepted" }));
  } else if (request.method === "GET" && request.url === "/api/calls") {
    response.end(JSON.stringify(calls));
  } else if (request.method === "GET" && request.url === "/api/health") {
    response.end(JSON.stringify({ status: "ok" }));
  } else {
    response.statusCode = 404;
    response.end(JSON.stringify({ detail: "Not found" }));
  }
}).listen(port, "127.0.0.1");
