// A stand-in for OpenRouter's Decisions endpoint, so the end-to-end tests never
// call the judge. Every rationale gets a B, 2.10, with the same grounds and a
// different section. The port comes from playwright.config.ts.
import { createServer } from "node:http";

const port = Number(process.argv[2]);

const answer = {
  model: "typesafe/jev-1.13",
  answers: {
    grade: {
      type: "score",
      score: 2.1,
      probabilities: { "0": 0.05, "1": 0.1, "2": 0.55, "3": 0.3 },
    },
    same_grounds: { type: "noul", noul: 0.9 },
    same_section: { type: "noul", noul: 0.2 },
  },
  usage: { input_tokens: 300, output_tokens: 3, cost: 0.00002 },
};

createServer((request, response) => {
  response.setHeader("content-type", "application/json");
  if (request.method === "POST" && request.url === "/api/alpha/decisions") {
    request.resume();
    request.on("end", () => response.end(JSON.stringify(answer)));
  } else if (request.method === "GET" && request.url === "/health") {
    response.end(JSON.stringify({ status: "ok" }));
  } else {
    response.statusCode = 404;
    response.end(JSON.stringify({ error: "Not found" }));
  }
}).listen(port, "127.0.0.1");
