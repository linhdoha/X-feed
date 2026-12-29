"use strict";

const { after, before, test } = require("node:test");
const assert = require("node:assert/strict");
const { createEdgeBridge, classifyPostUrl } = require("./edge-bridge");

const origin = `chrome-extension://${"a".repeat(32)}`;
const token = "test-pairing-token";
const received = [];
const bridge = createEdgeBridge({
  port: 0,
  tokenProvider: () => token,
  onLike: (post) => received.push(post),
});
let port;

before(async () => { port = await bridge.listen(); });
after(async () => { await bridge.close(); });

async function request(path, { method = "GET", headers = {}, body } = {}) {
  return fetch(`http://127.0.0.1:${port}${path}`, {
    method,
    headers: { Origin: origin, ...headers },
    body,
  });
}

test("accepts only authenticated Edge extension origins", async () => {
  const noOrigin = await fetch(`http://127.0.0.1:${port}/v1/health`);
  assert.equal(noOrigin.status, 403);
  const badOrigin = await fetch(`http://127.0.0.1:${port}/v1/health`, {
    headers: { Origin: "https://example.com", Authorization: `Bearer ${token}` },
  });
  assert.equal(badOrigin.status, 403);
  const noToken = await request("/v1/health");
  assert.equal(noToken.status, 401);
  const preflight = await request("/v1/health", { method: "OPTIONS" });
  assert.equal(preflight.status, 204);
  assert.equal(preflight.headers.get("access-control-allow-origin"), origin);
  const privateNetworkPreflight = await request("/v1/like", {
    method: "OPTIONS",
    headers: { "Access-Control-Request-Private-Network": "true" },
  });
  assert.equal(privateNetworkPreflight.headers.get("access-control-allow-private-network"), "true");
  const health = await request("/v1/health", { headers: { Authorization: `Bearer ${token}` } });
  assert.deepEqual(await health.json(), { running: true });
});

test("accepts validated post links once and acknowledges retries", async () => {
  const id = "e1578c18-95b2-4cba-9e40-b59bb4093ae1";
  const response = await request("/v1/like", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ id, url: "https://x.com/person/status/123" }),
  });
  assert.equal(response.status, 202);
  assert.deepEqual(await response.json(), { accepted: true });
  assert.deepEqual(received.pop(), { id, url: "https://x.com/person/status/123", source: "X" });

  const retry = await request("/v1/like", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ id, url: "https://x.com/person/status/123" }),
  });
  assert.equal(retry.status, 202);
  assert.deepEqual(await retry.json(), { accepted: true, duplicate: true });
  assert.equal(received.length, 0);
});

test("rejects unsupported, non-HTTPS, and non-post URLs", async () => {
  for (const url of ["https://x.com.attacker.test/person/status/123", "http://x.com/person/status/123",
    "https://x.com/person", "https://facebook.com/home"]) {
    const response = await request("/v1/like", {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ id: crypto.randomUUID(), url }),
    });
    assert.equal(response.status, 400, url);
  }
  assert.deepEqual(classifyPostUrl("https://www.youtube.com/watch?v=abc"), {
    url: "https://www.youtube.com/watch?v=abc", source: "YouTube",
  });
});

test("classifies supported social post URL formats", () => {
  const posts = [
    ["https://x.com/person/status/123", "X"],
    ["https://www.instagram.com/reel/abc_123/", "Instagram"],
    ["https://www.threads.net/@person/post/abc_123", "Threads"],
    ["https://www.threads.com/@person/post/abc_123", "Threads"],
    ["https://youtu.be/abc_123", "YouTube"],
    ["https://www.tiktok.com/@person/video/123", "TikTok"],
    ["https://www.facebook.com/person/posts/123", "Facebook"],
  ];
  for (const [url, source] of posts) assert.equal(classifyPostUrl(url).source, source, url);
});

test("does not acknowledge delivery until the receiver commits it", async () => {
  let finish;
  const pending = new Promise((resolve) => { finish = resolve; });
  const localBridge = createEdgeBridge({ port: 0, tokenProvider: () => token, onLike: () => pending });
  const localPort = await localBridge.listen();
  try {
    let completed = false;
    const response = fetch(`http://127.0.0.1:${localPort}/v1/like`, {
      method: "POST",
      headers: { Origin: origin, Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ id: crypto.randomUUID(), url: "https://x.com/person/status/123" }),
    }).then((result) => { completed = true; return result; });
    await new Promise((resolve) => setTimeout(resolve, 50));
    assert.equal(completed, false);
    finish();
    assert.equal((await response).status, 202);
  } finally {
    finish();
    await localBridge.close();
  }
});
