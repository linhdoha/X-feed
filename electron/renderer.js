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
let selectedEdgeId = null;
const edgeThumbnails = new Map();
const edgeThumbnailLoading = new Set();

function renderEdgeLinks() {
  const list = $("edge-link-list");
  list.replaceChildren();
  const jobs = state?.edgeJobs || [];
  $("edge-empty").hidden = jobs.length > 0;
  $("edge-auto").setAttribute("aria-checked", String(Boolean(state?.edgeEnabled)));
  $("edge-auto").disabled = backendFailed || !state;
  $("edge-auto-status").textContent = state?.edgeEnabled
    ? `Đang bật · ${state.edgeChannel} · ${state.edgeRunning} đang chạy`
    : "Đang tắt";
  const labels = { waiting: "Chờ xử lý", downloading: "Đang tải", preparing: "Chuẩn bị nội dung",
    sending: "Đang gửi", previewing: "Đang xem trước", manual: "Đang xử lý thủ công",
    posted: "Đã đăng", failed: "Gặp lỗi", interrupted: "Bị gián đoạn" };
  for (const post of [...jobs].reverse()) {
    const item = document.createElement("li");
    const thumb = document.createElement("button");
    thumb.className = "edge-thumb";
    thumb.type = "button";
    thumb.setAttribute("aria-label", post.thumbnail ? `Phóng lớn ảnh xem trước từ ${post.source}` : `Tải xem trước từ ${post.source}`);
    const imageData = edgeThumbnails.get(post.id);
    if (imageData) {
      const image = document.createElement("img");
      image.src = imageData;
      image.alt = "";
      thumb.append(image);
    } else {
      thumb.textContent = post.thumbnail ? "Đang tải ảnh…" : "Xem trước";
      if (post.thumbnail && !edgeThumbnailLoading.has(post.id)) {
        edgeThumbnailLoading.add(post.id);
        window.cliprelay.edgeThumbnail(post.id).then((data) => {
          if (data) edgeThumbnails.set(post.id, data);
          edgeThumbnailLoading.delete(post.id);
          if (data) renderEdgeLinks();
        }).catch((error) => {
          edgeThumbnailLoading.delete(post.id);
          edgeInboxError = `Không mở được ảnh xem trước: ${errorText(error)}`;
          displayErrors();
        });
      }
    }
    thumb.disabled = !post.thumbnail && ["downloading", "preparing", "sending", "previewing", "manual"].includes(post.status);
    thumb.addEventListener("click", async () => {
      if (!post.thumbnail) {
        await perform("edge_preview", { id: post.id });
        return;
      }
      try {
        const data = edgeThumbnails.get(post.id) || await window.cliprelay.edgeThumbnail(post.id);
        if (!data) throw new Error("Ảnh xem trước không còn trên máy.");
        const image = document.createElement("img");
        image.src = data;
        image.alt = `Ảnh xem trước video từ ${post.source}`;
        $("edge-preview-image").replaceChildren(image);
        $("edge-preview-dialog").showModal();
      } catch (error) { showError(errorText(error)); }
    });
    const details = document.createElement("div");
    details.className = "edge-details";
    const source = document.createElement("strong");
    const url = document.createElement("span");
    const status = document.createElement("span");
    source.textContent = `${post.source} · ${labels[post.status] || post.status}`;
    url.textContent = post.url;
    url.title = post.url;
    const time = post.postedAt ? ` · ${new Date(post.postedAt).toLocaleString("vi-VN")}` : "";
    status.textContent = `${post.channel || ""}${time}${post.detail ? ` · ${post.detail}` : ""}`;
    details.append(source, url, status);
    const actions = document.createElement("div");
    actions.className = "edge-link-actions";
    if (post.video) {
      const openVideo = document.createElement("button");
      openVideo.className = "text-button";
      openVideo.textContent = "Xem video ↗";
      openVideo.addEventListener("click", async () => {
        try { await window.cliprelay.openEdgeVideo(post.id); }
        catch (error) { showError(errorText(error)); }
      });
      actions.append(openVideo);
    }
    const use = document.createElement("button");
    use.className = "text-button";
    use.textContent = "Dùng link";
    use.disabled = Boolean(state?.busy) || ["downloading", "preparing", "sending", "previewing", "manual"].includes(post.status);
    use.addEventListener("click", () => {
      if ($("url").value.trim()) {
        showError("Hãy xử lý hoặc xóa link hiện tại trước khi dùng link từ Edge.");
        $("url").focus();
        return;
      }
      $("url").value = post.url;
      selectedEdgeId = post.id;
      showError("");
      $("url").focus();
    });
    const remove = document.createElement("button");
    remove.className = "text-button";
    remove.textContent = "Bỏ";
    remove.disabled = ["downloading", "preparing", "sending", "previewing", "manual"].includes(post.status);
    remove.addEventListener("click", () => perform("edge_remove", { id: post.id }));
    actions.append(use, remove);
    item.append(thumb, details, actions);
    list.append(item);
  }
}

async function migrateBrowserLinks() {
  try {
    const saved = localStorage.getItem("veyra-edge-inbox");
    if (saved) {
      const parsed = JSON.parse(saved);
      if (!Array.isArray(parsed)) throw new Error("Invalid inbox.");
      for (const post of parsed) {
        const updated = await window.cliprelay.command("edge_add", {
          id: post.id, url: post.url, source: post.source, received_at: post.receivedAt,
        });
        render(updated);
      }
      localStorage.removeItem("veyra-edge-inbox");
    }
  } catch (error) {
    edgeInboxError = `Không chuyển được danh sách Edge cũ; dữ liệu vẫn được giữ lại: ${errorText(error)}`;
    displayErrors();
  }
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
  const errors = [state.channelError, state.modeError, state.folderError, state.tokenError, state.xTokenError, state.edgeError].filter(Boolean);
  storageError = errors.join(" ");
  renderEdgeLinks();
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
  const selected = state.edgeJobs?.find((job) => job.id === selectedEdgeId && job.url === $("url").value.trim());
  await perform("start", { url: $("url").value, channel: $("channel").value, download_only: downloadOnly,
    discard_retry: discard, edge_id: selected?.id || null });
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
$("edge-auto").addEventListener("click", async () => {
  if (!state?.edgeEnabled && !await window.cliprelay.confirm("enableEdgePosting")) return;
  await perform("edge_toggle", { enabled: !state.edgeEnabled, channel: $("channel").value });
});
$("edge-preview-close").addEventListener("click", () => $("edge-preview-dialog").close());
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
  else if (event === "backend_error" || event === "protocol_error") {
    backendFailed = true;
    showError(data);
    if (state) render(state);
  } else if (event === "notice") showError(data);
});
for (const id of ["post", "download", "retry", "mode", "channel", "choose-folder", "save-telegram",
  "delete-telegram", "save-x", "delete-x", "save-channel", "monitor"]) $(id).disabled = true;
perform("state").then((ok) => { if (ok) migrateBrowserLinks(); });
