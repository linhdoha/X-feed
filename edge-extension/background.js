"use strict";

const API = "http://127.0.0.1:47831/v1";
const OUTBOX_LIMIT = 100;
let sending = false;
let outboxLock = Promise.resolve();

function withOutboxLock(operation) {
  const result = outboxLock.then(operation);
  outboxLock = result.catch(() => {});
  return result;
}

function socialSite(value) {
  try {
    const url = new URL(value);
    if (url.protocol !== "https:") return null;
    const host = url.hostname.toLowerCase();
    for (const [site, domains] of Object.entries({
      X: ["x.com", "twitter.com"],
      Instagram: ["instagram.com"],
      Threads: ["threads.net", "threads.com"],
      YouTube: ["youtube.com", "youtu.be"],
      TikTok: ["tiktok.com"],
      Facebook: ["facebook.com", "fb.watch"],
    })) {
      if (domains.some((domain) => host === domain || host.endsWith(`.${domain}`))) return site;
    }
    return null;
  } catch {
    return null;
  }
}

function senderIsSupported(tabUrl, postUrl) {
  const tabSite = socialSite(tabUrl);
  return tabSite !== null && tabSite === socialSite(postUrl);
}

async function updateStatus(status) {
  await chrome.storage.local.set({ lastStatus: status, lastStatusAt: Date.now() });
}

async function enqueue(message, sender) {
  if (!sender.tab || !senderIsSupported(sender.tab.url, message.url)) {
    return { accepted: false, reason: "Tab hoặc link không thuộc mạng xã hội được hỗ trợ." };
  }
  const result = await withOutboxLock(async () => {
    const { enabled, token, outbox = [] } = await chrome.storage.local.get(["enabled", "token", "outbox"]);
    if (!enabled || !token) return { accepted: false, reason: "Theo dõi đang tắt hoặc chưa ghép đôi." };
    if (outbox.some((item) => item.url === message.url)) return { accepted: true, queued: false };
    if (outbox.length >= OUTBOX_LIMIT) {
      await updateStatus("Hàng chờ đã đầy. Mở Veyra để đồng bộ trước khi Like thêm.");
      return { accepted: false, reason: "Hàng chờ đã đầy." };
    }
    outbox.push({ id: crypto.randomUUID(), url: message.url, addedAt: Date.now() });
    await chrome.storage.local.set({ outbox });
    await updateStatus("Đã ghi nhận Like; đang gửi link tới Veyra.");
    return { accepted: true, queued: true };
  });
  if (result.queued) flushOutbox();
  return result;
}

async function removeOutboxItem(id) {
  await withOutboxLock(async () => {
    const { outbox = [] } = await chrome.storage.local.get("outbox");
    await chrome.storage.local.set({ outbox: outbox.filter((item) => item.id !== id) });
  });
}

async function flushOutbox() {
  if (sending) return;
  sending = true;
  try {
    while (true) {
      const { token, outbox = [] } = await chrome.storage.local.get(["token", "outbox"]);
      if (!token || !outbox.length) break;
      const item = outbox[0];
      let response;
      try {
        response = await fetch(`${API}/like`, {
          method: "POST",
          headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
          body: JSON.stringify(item),
        });
      } catch {
        await updateStatus("Veyra chưa kết nối. Link được giữ để thử lại.");
        break;
      }
      if (response.status === 202) {
        await removeOutboxItem(item.id);
        await updateStatus("Link đã được chuyển tới Veyra.");
        continue;
      }
      if (response.status === 400) {
        await removeOutboxItem(item.id);
        await updateStatus("Một link không hợp lệ đã bị bỏ qua.");
        continue;
      }
      await updateStatus(response.status === 401
        ? "Mã ghép đôi không hợp lệ. Hãy nhập lại mã trong Veyra."
        : "Không gửi được link; sẽ thử lại sau.");
      break;
    }
  } finally {
    sending = false;
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === "flush-outbox") {
    flushOutbox().then(() => sendResponse({ sent: true })).catch(() => sendResponse({ sent: false }));
    return true;
  }
  if (!message || message.type !== "liked-post" || typeof message.url !== "string") return false;
  enqueue(message, sender).then(sendResponse).catch(() => {
    updateStatus("Không lưu được link Like vào hàng chờ. Hãy mở lại extension.");
    sendResponse({ accepted: false, reason: "Không lưu được hàng chờ." });
  });
  return true;
});

chrome.alarms.create("retry-outbox", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener(() => flushOutbox());
chrome.runtime.onStartup.addListener(() => flushOutbox());
chrome.runtime.onInstalled.addListener(() => flushOutbox());
