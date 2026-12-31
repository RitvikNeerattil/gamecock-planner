import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createServer, request } from "node:http";
import { setTimeout as delay } from "node:timers/promises";

const webOrigin = "http://127.0.0.1:3031";
const prefix = Buffer.alloc(1024 * 1024, "a");
const suffix = Buffer.alloc(8 * 1024 * 1024, "b");
let sawPrefix;
const prefixReceived = new Promise((resolve) => {
  sawPrefix = resolve;
});

const upstream = createServer(async (req, res) => {
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size >= prefix.length) sawPrefix();
  }
  res.setHeader("Content-Type", "application/json");
  res.end(JSON.stringify({ path: req.url, method: req.method, size }));
});

upstream.listen(8000);
await once(upstream, "listening");

const web = spawn(process.execPath, [".next/standalone/server.js"], {
  env: { ...process.env, HOSTNAME: "127.0.0.1", PORT: "3031" },
  stdio: "inherit",
});

let send;

try {
  let home;
  for (let attempt = 0; attempt < 50 && !home; attempt++) {
    home = await fetch(webOrigin).catch(() => undefined);
    if (!home) await delay(100);
  }
  assert.equal(home?.status, 200);
  const csp = home.headers.get("content-security-policy");
  const nonce = csp?.match(/'nonce-([^']+)'/)?.[1];
  assert.ok(nonce);
  assert.match(csp, /'strict-dynamic'/);
  assert.doesNotMatch(csp, /'unsafe-inline'|'unsafe-eval'/);
  const scripts = [...(await home.text()).matchAll(/<script\b[^>]*>/g)];
  assert.ok(scripts.length > 0);
  assert.ok(scripts.every(([tag]) => tag.includes(`nonce="${nonce}"`)));

  send = request(`${webOrigin}/api/test-stream`, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
  });
  const responseReceived = once(send, "response");
  send.write(prefix);
  const timer = AbortSignal.timeout(5000);
  await Promise.race([
    prefixReceived,
    responseReceived.then(() => {
      throw new Error("The upstream responded before the full request arrived");
    }),
    once(timer, "abort").then(() => {
      throw new Error("The upstream did not receive bytes before the request ended");
    }),
  ]);
  send.end(suffix);
  const [response] = await responseReceived;
  let body = "";
  for await (const chunk of response) body += chunk;
  assert.equal(response.statusCode, 200);
  assert.deepEqual(JSON.parse(body), {
    path: "/api/test-stream",
    method: "POST",
    size: prefix.length + suffix.length,
  });

  // curl asks before it sends a large body.
  const asking = request(`${webOrigin}/api/test-expect`, {
    method: "POST",
    headers: { "Content-Length": suffix.length, Expect: "100-continue" },
  });
  asking.once("continue", () => asking.end(suffix));
  asking.flushHeaders();
  const [answer] = await once(asking, "response", { signal: AbortSignal.timeout(5000) });
  let received = "";
  for await (const chunk of answer) received += chunk;
  assert.equal(answer.statusCode, 200, received);
  assert.equal(JSON.parse(received).size, suffix.length);
} finally {
  send?.destroy();
  web.kill();
  upstream.close();
}
