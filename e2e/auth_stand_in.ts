// A stand-in for Supabase Auth, so the end-to-end tests never reach the real
// one. It signs tokens with a key of its own and publishes the public key, as
// Supabase does, so the backend checks them in the same way. Each handler in
// data/handlers.json signs in with the password in playwright.config.ts. It
// answers the browser's cross-origin checks. The port comes from the command.
import {
  createPrivateKey,
  createPublicKey,
  generateKeyPairSync,
  randomUUID,
  sign,
} from "node:crypto";
import { readFileSync } from "node:fs";
import { createServer, type ServerResponse } from "node:http";

const port = Number(process.argv[2]);
const password = process.argv[3];
const KEY_ID = "stand-in";

const { privateKey } = generateKeyPairSync("ec", { namedCurve: "P-256" });
const key = createPrivateKey(
  privateKey.export({ format: "pem", type: "pkcs8" }),
);
const jwk = {
  ...createPublicKey(key).export({ format: "jwk" }),
  kid: KEY_ID,
  alg: "ES256",
  use: "sig",
};

const handlers = JSON.parse(
  readFileSync(new URL("../data/handlers.json", import.meta.url), "utf8"),
) as { email: string }[];

const encode = (data: object | Buffer) =>
  (Buffer.isBuffer(data) ? data : Buffer.from(JSON.stringify(data))).toString(
    "base64url",
  );

function token(email: string, expiresAt: number): string {
  const header = encode({ alg: "ES256", typ: "JWT", kid: KEY_ID });
  const body = encode({
    sub: email,
    email,
    aud: "authenticated",
    role: "authenticated",
    exp: expiresAt,
  });
  const signature = sign("sha256", Buffer.from(`${header}.${body}`), {
    key,
    dsaEncoding: "ieee-p1363",
  });
  return `${header}.${body}.${encode(signature)}`;
}

function user(email: string) {
  return {
    id: randomUUID(),
    aud: "authenticated",
    role: "authenticated",
    email,
    app_metadata: { provider: "email" },
    user_metadata: {},
    created_at: new Date().toISOString(),
  };
}

function answer(response: ServerResponse, status: number, body?: object) {
  response.setHeader("access-control-allow-origin", "*");
  response.setHeader("access-control-allow-headers", "*");
  response.setHeader("access-control-allow-methods", "GET, POST, OPTIONS");
  response.statusCode = status;
  if (body === undefined) {
    response.end();
    return;
  }
  response.setHeader("content-type", "application/json");
  response.end(JSON.stringify(body));
}

createServer((request, response) => {
  const [pathname, query] = (request.url ?? "").split("?");
  const url = { pathname, searchParams: new URLSearchParams(query) };
  if (request.method === "OPTIONS") {
    answer(response, 204);
  } else if (url.pathname === "/auth/v1/.well-known/jwks.json") {
    answer(response, 200, { keys: [jwk] });
  } else if (
    request.method === "POST" &&
    url.pathname === "/auth/v1/token" &&
    url.searchParams.get("grant_type") === "password"
  ) {
    let text = "";
    request.on("data", (chunk: Buffer) => (text += chunk.toString()));
    request.on("end", () => {
      const login = JSON.parse(text) as { email: string; password: string };
      if (
        login.password !== password ||
        !handlers.some((handler) => handler.email === login.email)
      ) {
        answer(response, 400, {
          code: 400,
          error_code: "invalid_credentials",
          msg: "Invalid login credentials",
        });
        return;
      }
      const expiresAt = Math.floor(Date.now() / 1000) + 3600;
      answer(response, 200, {
        access_token: token(login.email, expiresAt),
        token_type: "bearer",
        expires_in: 3600,
        expires_at: expiresAt,
        refresh_token: randomUUID(),
        user: user(login.email),
      });
    });
  } else if (request.method === "POST" && url.pathname === "/auth/v1/logout") {
    answer(response, 204);
  } else {
    answer(response, 404, { msg: "Not found" });
  }
}).listen(port, "127.0.0.1");
