"use strict";

const $ = (id) => document.getElementById(id);
const tokenPattern = /^[a-f0-9]{64}$/i;

function setStatus(message) {
  $("status").textContent = message;
}

async function refresh(showToken = false) {
  const { token = "", enabled = false, outbox = [], lastStatus = "" } =
    await chrome.storage.local.get(["token", "enabled", "outbox", "lastStatus"]);
  if (showToken) $("pairing-token").value = token;
  $("enabled").checked = enabled;
  $("enabled").disabled = !token;
  setStatus(`${lastStatus || (enabled ? "Đang theo dõi." : "Đang tắt.")} ${outbox.length ? `Còn ${outbox.length} link chờ gửi.` : ""}`);
}

$("save-token").addEventListener("click", async () => {
  const token = $("pairing-token").value.trim();
  if (!tokenPattern.test(token)) {
    setStatus("Mã ghép đôi phải có 64 ký tự hex. Lấy mã trong Cài đặt của Veyra.");
    return;
  }
  await chrome.storage.local.set({ token });
  await refresh(true);
});

$("enabled").addEventListener("change", async () => {
  await chrome.storage.local.set({ enabled: $("enabled").checked });
  await chrome.runtime.sendMessage({ type: "flush-outbox" }).catch(() => {});
  await refresh();
});

$("test-connection").addEventListener("click", async () => {
  const { token } = await chrome.storage.local.get("token");
  if (!token) {
    setStatus("Trước hết hãy lưu mã ghép đôi từ Veyra.");
    return;
  }
  try {
    const response = await fetch("http://127.0.0.1:47831/v1/health", {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (response.ok) setStatus("Đã kết nối với Veyra trên máy này.");
    else setStatus(response.status === 401 ? "Mã ghép đôi không đúng." : `Veyra trả về lỗi ${response.status}.`);
  } catch {
    setStatus("Không kết nối được. Hãy mở Veyra rồi thử lại.");
  }
});

$("send-pending").addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "flush-outbox" }).catch(() => {});
  await refresh();
});

chrome.storage.onChanged.addListener(() => refresh().catch(() => setStatus("Không đọc được trạng thái extension.")));
refresh(true).catch(() => setStatus("Không đọc được trạng thái extension."));
