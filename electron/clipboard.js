"use strict";

async function readLink(clipboard) {
  return (await clipboard.readText()).trim();
}

module.exports = { readLink };
