"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const crypto = require("node:crypto");

function createWorker(fetch) {
  const data = { enabled: true, token: "token", outbox: [] };
  const event = { addListener() {} };
  const chrome = {
    storage: { local: {
      async get(keys) {
        const names = Array.isArray(keys) ? keys : [keys];
        return Object.fromEntries(names.map((key) => [key, structuredClone(data[key])]));
      },
      async set(value) { Object.assign(data, structuredClone(value)); },
    } },
    runtime: { onMessage: event, onStartup: event, onInstalled: event },
    alarms: { create() {}, onAlarm: event },
  };
  const context = vm.createContext({ chrome, crypto, URL, fetch });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "edge-extension", "background.js"), "utf8"), context);
  return { data, enqueue: vm.runInContext("enqueue", context) };
}

test("concurrent likes are not lost when the desktop app is offline", async () => {
  const worker = createWorker(async () => { throw new Error("offline"); });
  const sender = { tab: { url: "https://x.com/home" } };
  await Promise.all([
    worker.enqueue({ url: "https://x.com/a/status/1" }, sender),
    worker.enqueue({ url: "https://x.com/a/status/2" }, sender),
  ]);
  assert.deepEqual(worker.data.outbox.map((item) => item.url).sort(),
    ["https://x.com/a/status/1", "https://x.com/a/status/2"]);
});

test("delivery removes only its item when another like arrives during the request", async () => {
  let resolveFirst;
  let fetchStarted;
  const started = new Promise((resolve) => { fetchStarted = resolve; });
  let nextStarted;
  const next = new Promise((resolve) => { nextStarted = resolve; });
  let calls = 0;
  const worker = createWorker(async () => {
    if (++calls === 1) {
      fetchStarted();
      return new Promise((resolve) => { resolveFirst = resolve; });
    }
    nextStarted();
    throw new Error("offline");
  });
  const sender = { tab: { url: "https://x.com/home" } };
  await worker.enqueue({ url: "https://x.com/a/status/1" }, sender);
  await started;
  await worker.enqueue({ url: "https://x.com/a/status/2" }, sender);
  resolveFirst({ status: 202 });
  await next;
  assert.deepEqual(worker.data.outbox.map((item) => item.url), ["https://x.com/a/status/2"]);
});
