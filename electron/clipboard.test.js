"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readLink } = require("./clipboard");

test("awaits and trims plain text from the Electron clipboard", async () => {
  const clipboard = { readText: async () => "  https://example.com/video  " };
  assert.equal(await readLink(clipboard), "https://example.com/video");
});

test("reports an empty clipboard and propagates read errors", async () => {
  assert.equal(await readLink({ readText: async () => "" }), "");
  await assert.rejects(readLink({ readText: async () => { throw Error("unavailable"); } }), /unavailable/);
});
