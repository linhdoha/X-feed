"use strict";

const $ = (id) => document.getElementById(id);
let state = null;
let channelFingerprint = "";
let editingChannel = null;
let backendFailed = false;
let themeError = "";
let commandError = "";
let storageError = "";
let edgeInboxError = "";
let browserLinks = [];

function renderEdgeLinks() {
  const list = $("edge-link-list");
  list.replaceChildren();
  for (const post of browserLinks) {
    const item = document.createElement("li");
    const details = document.createElement("div");
    const source = document.createElement("strong");
    const url = document.createElement("span");
    source.textContent = post.source;
    url.textContent = post.url;
    url.title = post.url;
    details.append(source, url);
    const actions = document.createElement("div");
    const use = document.createElement("button");
    use.className = "text-button";
    use.textContent = "Dùng link";
    use.disabled = Boolean(state?.busy);
    use.addEventListener("click", () => {
      if ($("url").value.trim()) {
        showError("Hãy xử lý hoặc xóa link hiện tại trước khi dùng link từ Edge.");
        $("url").focus();
        return;
      }
      $("url").value = post.url;
      browserLinks = browserLinks.filter((entry) => entry.id !== post.id);
      saveBrowserLinks();
      showError("");
      renderEdgeLinks();
      $("url").focus();
    });
    const remove = document.createElement("button");
    remove.className = "text-button";
    remove.textContent = "Bỏ";
    remove.addEventListener("click", () => {
      browserLinks = browserLinks.filter((entry) => entry.id !== post.id);
      saveBrowserLinks();
      renderEdgeLinks();
    });
    actions.append(use, remove);
    item.append(details, actions);
    list.append(item);
  }
  $("edge-inbox").hidden = browserLinks.length === 0;
}

function saveBrowserLinks() {
  try {
    localStorage.setItem("veyra-edge-inbox", JSON.stringify(browserLinks));
    edgeInboxError = "";
  } catch {
    edgeInboxError = "Không lưu được danh sách link từ Edge trên máy này.";
  }
  displayErrors();
}

function loadBrowserLinks() {
  try {
    const saved = localStorage.getItem("veyra-edge-inbox");
    if (saved) {
      const parsed = JSON.parse(saved);
      if (!Array.isArray(parsed)) throw new Error("Invalid inbox.");
      browserLinks = parsed.filter((post) =>
        post && typeof post.id === "string" && typeof post.url === "string" &&
        typeof post.source === "string" && Number.isFinite(post.receivedAt)).slice(-500);
    }
  } catch {
    edgeInboxError = "Không thể đọc danh sách link Edge đã lưu.";
  }
  renderEdgeLinks();
}

function displayErrors() {
  const text = [commandError, themeError, storageError, edgeInboxError].filter(Boolean).join(" ");
  $("global-error").textContent = text;
  $("global-error").hidden = !text;
}

function showError(message) {
  commandError = message;
  displayErrors();
}

function errorText(error) {
  return String(error?.message || error).replace(/^Error invoking remote method '[^']+': Error: /, "");
}

async function perform(method, params = {}) {
  try {
    const updated = await window.cliprelay.command(method, params);
    showError("");
    render(updated);
    return true;
  } catch (error) {
    showError(errorText(error));
    if (state) render(state);
    return false;
  }
}

function renderChannels(channels) {
  const fingerprint = JSON.stringify(channels);
  if (fingerprint === channelFingerprint) return;
  channelFingerprint = fingerprint;
  const previous = $("channel").value;
  $("channel").replaceChildren();
  if (!channels.length) {
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "Chưa có kênh — thêm trong Cài đặt";
    $("channel").append(placeholder);
  }
  $("channel-list").replaceChildren();
  for (const [index, channel] of channels.entries()) {
    const option = document.createElement("option");
    option.value = channel.id;
    option.textContent = `${channel.name} (${channel.id})`;
    $("channel").append(option);
    const item = document.createElement("li");
    const label = document.createElement("div");
    const name = document.createElement("strong");
    const id = document.createElement("span");
    name.textContent = channel.name;
    id.textContent = channel.id;
    label.append(name, id);
    const buttons = document.createElement("div");
    const edit = document.createElement("button");
    edit.className = "text-button";
    edit.textContent = "Sửa";
    edit.addEventListener("click", () => {
      editingChannel = index;
      $("channel-name").value = channel.name;
      $("channel-id").value = channel.id;
      $("save-channel").textContent = "Lưu thay đổi";
      $("cancel-channel").hidden = false;
      $("channel-name").focus();
    });
    const remove = document.createElement("button");
    remove.className = "text-button";
    remove.textContent = "Xóa";
    remove.addEventListener("click", async () => {
      if (!await window.cliprelay.confirm("deleteChannel")) return;
      const updated = state.channels.filter((_, position) => position !== index);
      if (await perform("set_channels", { channels: updated })) resetChannelForm();
    });
    buttons.append(edit, remove);
    item.append(label, buttons);
    $("channel-list").append(item);
  }
  if (channels.some((channel) => channel.id === previous)) $("channel").value = previous;
}

function render(updated) {
  if (!updated) return;
  state = updated;
  renderChannels(state.channels);
  $("mode").value = state.mode;
  $("folder").textContent = state.folder;
  $("status").textContent = state.status;
  $("detail").textContent = state.detail;
  $("progress").value = state.progress;
  $("progress-value").textContent = `${Math.round(state.progress)}%`;
  $("retry").hidden = !state.canRetry;
  $("monitor-status").textContent = state.monitorStatus;
  $("monitor").setAttribute("aria-checked", String(state.monitorRunning));
  $("telegram-saved").textContent = state.hasTelegramToken ? "· Đã lưu" : "· Chưa lưu";
  $("x-saved").textContent = state.hasXToken ? "· Đã lưu" : "· Chưa lưu";
  $("reveal").disabled = !state.lastFile;
  for (const id of ["post", "download", "retry", "mode", "channel", "choose-folder", "save-telegram",
    "delete-telegram", "save-x", "delete-x", "save-channel"]) $(id).disabled = state.busy || backendFailed;
  $("monitor").disabled = backendFailed || (state.busy && !state.monitorRunning);
  $("save-x").disabled ||= state.monitorRunning;
  $("delete-x").disabled ||= state.monitorRunning;
  $("post").textContent = state.busy ? "Đang xử lý…" : "Đăng lên Telegram ↗";
  const errors = [state.channelError, state.modeError, state.folderError, state.tokenError, state.xTokenError].filter(Boolean);
  storageError = errors.join(" ");
  displayErrors();
}

function resetChannelForm() {
  editingChannel = null;
  $("channel-name").value = "";
  $("channel-id").value = "";
  $("save-channel").textContent = "Thêm kênh";
  $("cancel-channel").hidden = true;
}

function switchView(view) {
  $("workspace").hidden = view !== "workspace";
  $("settings").hidden = view !== "settings";
  document.querySelectorAll(".nav-item").forEach((button) => {
    const active = button.dataset.view === view;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  document.querySelector("main").scrollTop = 0;
}

window.ClipRelayTheme({
  element: document.documentElement,
  inputs: document.querySelectorAll('input[name="theme"]'),
  media: window.matchMedia("(prefers-color-scheme: light)"),
  storage: localStorage,
  reportError: (message) => { themeError = message; displayErrors(); },
});
document.querySelectorAll(".nav-item").forEach((button) => {
  button.addEventListener("click", () => switchView(button.dataset.view));
});
$("paste").addEventListener("click", async () => {
  try {
    const text = await window.cliprelay.paste();
    if (!text) throw new Error("Không tìm thấy link trong clipboard.");
    $("url").value = text;
    showError("");
    $("url").focus();
  } catch (error) { showError(errorText(error)); }
});
async function start(downloadOnly) {
  if (!state) return;
  const discard = state.canRetry && await window.cliprelay.confirm("discard");
  if (state.canRetry && !discard) return;
  await perform("start", { url: $("url").value, channel: $("channel").value, download_only: downloadOnly, discard_retry: discard });
}
$("post").addEventListener("click", () => start(false));
$("download").addEventListener("click", () => start(true));
$("url").addEventListener("keydown", (event) => { if (event.key === "Enter") start(false); });
$("mode").addEventListener("change", () => perform("set_mode", { mode: $("mode").value }));
$("retry").addEventListener("click", async () => {
  if (await window.cliprelay.confirm("retry")) await perform("retry", { channel: $("channel").value });
});
$("monitor").addEventListener("click", () => perform("toggle_monitor", { enabled: !state.monitorRunning, channel: $("channel").value }));
$("choose-folder").addEventListener("click", async () => {
  try {
    const updated = await window.cliprelay.chooseFolder();
    if (updated) { showError(""); render(updated); }
  } catch (error) { showError(errorText(error)); }
});
$("open-folder").addEventListener("click", async () => {
  try { await window.cliprelay.openFolder(); } catch (error) { showError(errorText(error)); }
});
$("reveal").addEventListener("click", async () => {
  try { await window.cliprelay.revealFile(); } catch (error) { showError(errorText(error)); }
});
for (const [kind, field] of [["telegram", "telegram-token"], ["x", "x-token"]]) {
  $(`save-${kind}`).addEventListener("click", async () => {
    if (await perform("save_token", { kind, value: $(field).value })) $(field).value = "";
  });
  $(`delete-${kind}`).addEventListener("click", async () => {
    if (await window.cliprelay.confirm("deleteToken") && await perform("delete_token", { kind })) $(field).value = "";
  });
}
$("save-channel").addEventListener("click", async () => {
  const channels = state.channels.slice();
  const entry = { name: $("channel-name").value, id: $("channel-id").value };
  if (editingChannel === null) channels.push(entry);
  else channels[editingChannel] = entry;
  if (await perform("set_channels", { channels })) resetChannelForm();
});
$("cancel-channel").addEventListener("click", resetChannelForm);
loadBrowserLinks();
$("clear-edge-inbox").addEventListener("click", async () => {
  if (!await window.cliprelay.confirm("clearEdgeInbox")) return;
  browserLinks = [];
  saveBrowserLinks();
  renderEdgeLinks();
});
$("edge-pair").addEventListener("click", async () => {
  try {
    $("edge-pairing-token").value = await window.cliprelay.edgePairingToken();
    $("edge-pairing-token").hidden = false;
    $("edge-pairing-token").focus();
    $("edge-pairing-token").select();
  } catch (error) {
    showError(errorText(error));
  }
});
$("edge-pair-rotate").addEventListener("click", async () => {
  if (!await window.cliprelay.confirm("rotateEdgePairing")) return;
  try {
    $("edge-pairing-token").value = await window.cliprelay.rotateEdgePairing();
    $("edge-pairing-token").hidden = false;
    $("edge-pairing-token").focus();
    $("edge-pairing-token").select();
  } catch (error) {
    showError(errorText(error));
  }
});
window.cliprelay.edgeBridgeStatus().then((status) => {
  $("edge-bridge-status").textContent = status;
}).catch((error) => {
  $("edge-bridge-status").textContent = errorText(error);
});
window.cliprelay.onEvent(({ event, data }) => {
  if (event === "state") render(data);
  else if (event === "clear_url" && $("url").value === data) $("url").value = "";
  else if (event === "edge_like" && data && !browserLinks.some((post) => post.id === data.id)) {
    browserLinks.push(data);
    browserLinks = browserLinks.slice(-500);
    saveBrowserLinks();
    renderEdgeLinks();
  }
  else if (event === "backend_error" || event === "protocol_error") {
    backendFailed = true;
    showError(data);
    if (state) render(state);
  } else if (event === "notice") showError(data);
});
for (const id of ["post", "download", "retry", "mode", "channel", "choose-folder", "save-telegram",
  "delete-telegram", "save-x", "delete-x", "save-channel", "monitor"]) $(id).disabled = true;
perform("state");
