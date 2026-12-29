"use strict";

const http = require("node:http");
const { timingSafeEqual } = require("node:crypto");

const DEFAULT_PORT = 47831;
const MAX_BODY_BYTES = 8192;
const EXTENSION_ORIGIN = /^chrome-extension:\/\/[a-p]{32}$/;

function classifyPostUrl(value) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error("Link không hợp lệ.");
  }
  if (url.protocol !== "https:" || url.username || url.password) {
    throw new Error("Chỉ nhận link HTTPS công khai.");
  }

  const host = url.hostname.toLowerCase();
  const isHost = (domain) => host === domain || host.endsWith(`.${domain}`);
  let source;
  let isPost = false;
  if (isHost("x.com") || isHost("twitter.com")) {
    source = "X";
    isPost = /\/status\/\d+\/?$/i.test(url.pathname);
  } else if (isHost("instagram.com")) {
    source = "Instagram";
    isPost = /\/(?:p|reel|tv)\/[a-z0-9_-]+\/?$/i.test(url.pathname);
  } else if (isHost("threads.net") || isHost("threads.com")) {
    source = "Threads";
    isPost = /\/post\/[a-z0-9_-]+\/?$/i.test(url.pathname);
  } else if (isHost("youtube.com")) {
    source = "YouTube";
    isPost = (url.pathname === "/watch" && Boolean(url.searchParams.get("v"))) ||
      /^\/shorts\/[a-z0-9_-]+\/?$/i.test(url.pathname);
  } else if (host === "youtu.be") {
    source = "YouTube";
    isPost = /^\/[a-z0-9_-]+\/?$/i.test(url.pathname);
  } else if (isHost("tiktok.com")) {
    source = "TikTok";
    isPost = /\/video\/\d+\/?$/i.test(url.pathname);
  } else if (isHost("facebook.com") || host === "fb.watch") {
    source = "Facebook";
    isPost = /\/(?:posts|videos|reel|permalink|photo|watch|share)\/|\/(?:story|photo)\.php$/i.test(url.pathname) ||
      (url.pathname === "/watch" && Boolean(url.searchParams.get("v"))) ||
      (url.pathname.endsWith(".php") && Boolean(url.searchParams.get("story_fbid")));
  }
  if (!isPost) throw new Error("Không nhận diện được link bài viết của mạng xã hội được hỗ trợ.");
  url.hash = "";
  return { url: url.href, source };
}

function createEdgeBridge({ tokenProvider, onLike, port = DEFAULT_PORT }) {
  if (typeof tokenProvider !== "function" || typeof onLike !== "function") {
    throw new TypeError("tokenProvider and onLike are required.");
  }
  const acceptedIds = new Set();
  const server = http.createServer(async (request, response) => {
    const origin = request.headers.origin || "";
    if (!EXTENSION_ORIGIN.test(origin)) {
      response.writeHead(403).end();
      return;
    }
    response.setHeader("Access-Control-Allow-Origin", origin);
    response.setHeader("Vary", "Origin");
    response.setHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
    response.setHeader("Access-Control-Allow-Headers", "Authorization, Content-Type");
    response.setHeader("Cache-Control", "no-store");
    if (request.headers["access-control-request-private-network"] === "true") {
      response.setHeader("Access-Control-Allow-Private-Network", "true");
    }

    if (request.method === "OPTIONS" &&
        (request.url === "/v1/like" || request.url === "/v1/health")) {
      response.writeHead(204).end();
      return;
    }
    if ((request.method !== "GET" && request.method !== "POST") ||
        (request.url !== "/v1/health" && request.url !== "/v1/like")) {
      response.writeHead(404).end();
      return;
    }
    let expectedToken;
    try {
      expectedToken = tokenProvider();
    } catch {
      response.writeHead(503).end();
      return;
    }
    const suppliedToken = (request.headers.authorization || "").replace(/^Bearer\s+/i, "");
    const suppliedBytes = Buffer.from(suppliedToken);
    const expectedBytes = Buffer.from(expectedToken || "");
    if (!expectedBytes.length || suppliedBytes.length !== expectedBytes.length ||
        !timingSafeEqual(suppliedBytes, expectedBytes)) {
      response.writeHead(401).end();
      return;
    }
    if (request.method === "GET" && request.url === "/v1/health") {
      response.writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify({ running: true }));
      return;
    }
    if (request.method !== "POST" || request.url !== "/v1/like") {
      response.writeHead(405).end();
      return;
    }
    if (!/^application\/json(?:\s*;|$)/i.test(request.headers["content-type"] || "")) {
      response.writeHead(415).end();
      return;
    }

    let raw = "";
    let size = 0;
    request.setEncoding("utf8");
    for await (const chunk of request) {
      size += Buffer.byteLength(chunk);
      if (size > MAX_BODY_BYTES) {
        request.resume();
        response.writeHead(413).end();
        return;
      }
      raw += chunk;
    }
    let payload;
    let post;
    try {
      payload = JSON.parse(raw);
      if (!payload || typeof payload.id !== "string" ||
          !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(payload.id)) {
        throw new Error("Invalid id.");
      }
      post = classifyPostUrl(payload.url);
      if (acceptedIds.has(payload.id)) {
        response.writeHead(202, { "Content-Type": "application/json" })
          .end(JSON.stringify({ accepted: true, duplicate: true }));
        return;
      }
    } catch (error) {
      response.writeHead(400, { "Content-Type": "application/json" })
        .end(JSON.stringify({ error: error.message }));
      return;
    }
    try {
      await onLike({ id: payload.id, ...post });
      acceptedIds.add(payload.id);
      if (acceptedIds.size > 2000) acceptedIds.clear();
    } catch {
      response.writeHead(503).end();
      return;
    }
    response.writeHead(202, { "Content-Type": "application/json" })
      .end(JSON.stringify({ accepted: true }));
  });

  return {
    listen() {
      return new Promise((resolve, reject) => {
        const fail = (error) => reject(error);
        server.once("error", fail);
        server.listen(port, "127.0.0.1", () => {
          server.removeListener("error", fail);
          resolve(server.address().port);
        });
      });
    },
    close() {
      if (!server.listening) return Promise.resolve();
      server.closeAllConnections();
      return new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
    },
  };
}

module.exports = { createEdgeBridge, classifyPostUrl, DEFAULT_PORT };
