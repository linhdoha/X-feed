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
let edgeRenderKey = "";
let activityRenderKey = "";
const edgeThumbnails = new Map();
const edgeThumbnailLoading = new Set();

function renderEdgeLinks() {
  const list = $("edge-link-list");
  const jobs = state?.edgeJobs || [];
  $("edge-empty").hidden = jobs.length > 0;
  $("edge-count").textContent = `${jobs.length} ${jobs.length === 1 ? "item" : "items"} · ${state?.edgeRunning || 0} of 3 slots in use`;
  $("edge-auto").setAttribute("aria-checked", String(Boolean(state?.edgeEnabled)));
  $("edge-auto").disabled = backendFailed || !state;
  $("edge-auto-status").textContent = state?.edgeEnabled
    ? `On · ${state.edgeChannel}`
    : "Off";
  renderActivity(jobs);
  const key = JSON.stringify([jobs, state?.busy, backendFailed, edgeThumbnails.size]);
  if (key === edgeRenderKey) return;
  edgeRenderKey = key;
  const scrollTop = list.scrollTop;
  const focused = list.contains(document.activeElement) ? document.activeElement : null;
  const focusId = focused?.closest("li")?.dataset.edgeId;
  const focusAction = focused?.dataset.action;
  list.replaceChildren();
  const labels = { waiting: "Waiting", downloading: "Downloading", preparing: "Preparing content",
    sending: "Sending", previewing: "Previewing", manual: "Manual task",
    posted: "Posted", failed: "Failed", interrupted: "Interrupted" };
  for (const post of [...jobs].reverse()) {
    const item = document.createElement("li");
    item.dataset.edgeId = post.id;
    item.dataset.status = post.status;
    const thumb = document.createElement("button");
    thumb.className = "edge-thumb";
    thumb.type = "button";
    thumb.dataset.action = "preview";
    thumb.setAttribute("aria-label", post.thumbnail ? `Enlarge preview from ${post.source}` : `Download preview from ${post.source}`);
    const imageData = edgeThumbnails.get(post.id);
    if (imageData) {
      const image = document.createElement("img");
      image.src = imageData;
      image.alt = "";
      thumb.append(image);
    } else {
      thumb.textContent = post.thumbnail ? "Loading…" : "Preview";
      if (post.thumbnail && !edgeThumbnailLoading.has(post.id)) {
        edgeThumbnailLoading.add(post.id);
        window.cliprelay.edgeThumbnail(post.id).then((data) => {
          if (data) edgeThumbnails.set(post.id, data);
          edgeThumbnailLoading.delete(post.id);
          if (data) renderEdgeLinks();
        }).catch((error) => {
          edgeThumbnailLoading.delete(post.id);
          edgeInboxError = `Could not open preview: ${errorText(error)}`;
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
        if (!data) throw new Error("The preview is no longer available.");
        const image = document.createElement("img");
        image.src = data;
        image.alt = `Video preview from ${post.source}`;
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
    const time = post.postedAt ? ` · ${new Date(post.postedAt).toLocaleString("en")}` : "";
    status.textContent = `${post.channel || ""}${time}${post.detail ? ` · ${edgeDetail(post)}` : ""}`;
    details.append(source, url, status);
    if (post.status === "downloading" && Number.isFinite(post.downloadProgress)) {
      const progress = document.createElement("progress");
      progress.max = 100;
      progress.value = Math.max(0, Math.min(100, post.downloadProgress));
      progress.setAttribute("aria-label", `Video download ${Math.round(progress.value)}%`);
      details.append(progress);
    }
    const actions = document.createElement("div");
    actions.className = "edge-link-actions";
    if (post.video) {
      const openVideo = document.createElement("button");
      openVideo.className = "text-button";
      openVideo.dataset.action = "video";
      openVideo.textContent = "Video ↗";
      openVideo.addEventListener("click", async () => {
        try { await window.cliprelay.openEdgeVideo(post.id); }
        catch (error) { showError(errorText(error)); }
      });
      actions.append(openVideo);
    }
    const use = document.createElement("button");
    use.className = "text-button";
    use.dataset.action = "use";
    use.textContent = "Use link";
    use.disabled = Boolean(state?.busy) || ["downloading", "preparing", "sending", "previewing", "manual"].includes(post.status);
    use.addEventListener("click", () => {
      if ($("url").value.trim()) {
        showError("Process or clear the current link before using an Edge link.");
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
    remove.dataset.action = "remove";
    remove.textContent = "Remove";
    remove.disabled = ["downloading", "preparing", "sending", "previewing", "manual"].includes(post.status);
    remove.addEventListener("click", () => perform("edge_remove", { id: post.id }));
    actions.append(use, remove);
    item.append(thumb, details, actions);
    list.append(item);
  }
  list.scrollTop = scrollTop;
  if (focusId && focusAction) {
    const restored = Array.from(list.children).find((item) => item.dataset.edgeId === focusId);
    restored?.querySelector(`[data-action="${focusAction}"]`)?.focus({ preventScroll: true });
  }
}

function edgeDetail(post) {
  const known = {
    "Đang tải video.": "Downloading video.",
    "Đang tải video xem trước.": "Downloading preview.",
    "Đang hoàn tất video.": "Finishing video.",
    "Đang chuẩn bị nội dung.": "Preparing content.",
    "Đang chờ Telegram xác nhận.": "Awaiting Telegram confirmation.",
    "Đã đăng lên Telegram.": "Posted to Telegram.",
    "Đã đăng thủ công lên Telegram.": "Posted manually to Telegram.",
    "Đã tạo xem trước.": "Preview created.",
    "Đang xử lý thủ công.": "Processing manually.",
    "Đã tải thủ công.": "Downloaded manually.",
  };
  if (post.status === "downloading" && Number.isFinite(post.downloadProgress)) return `Video download ${Math.round(post.downloadProgress)}%`;
  return known[post.detail] || post.detail;
}

function renderActivity(jobs) {
  const key = JSON.stringify([jobs.map((job) => job.postedAt), new Date().toDateString()]);
  if (key === activityRenderKey) return;
  activityRenderKey = key;
  const activity = window.VeyraTelemetry.postingActivity(jobs);
  $("activity-total").textContent = activity.total;
  const grid = $("activity-grid");
  grid.replaceChildren();
  for (const day of activity.days) {
    const cell = document.createElement("div");
    cell.className = "activity-day";
    cell.dataset.level = day.count === 0 ? "0" : day.count === 1 ? "1" : day.count < 4 ? "2" : "3";
    const date = day.date.toLocaleDateString("en", { month: "short", day: "numeric" });
    cell.title = `${date}: ${day.count} ${day.count === 1 ? "post" : "posts"}`;
    cell.setAttribute("role", "listitem");
    cell.setAttribute("aria-label", cell.title);
    const label = document.createElement("span");
    label.textContent = date;
    const count = document.createElement("strong");
    count.textContent = day.count;
    cell.append(label, count);
    grid.append(cell);
  }
}

function renderSpeed(samples) {
  const series = window.VeyraTelemetry.speedPoints(samples || []);
  $("speed-value").textContent = series.latest === null ? "No samples" : `${(series.latest / 1e6).toFixed(2)} MB/s`;
  $("speed-note").textContent = series.latest === null ? "Speed appears when the downloader reports it." : `Last ${series.count} measured samples · scale 0–${(series.max / 1e6).toFixed(2)} MB/s`;
  const chart = $("speed-chart");
  chart.replaceChildren();
  if (!series.points) {
    chart.setAttribute("aria-label", "Download speed: no samples");
    return;
  }
  chart.setAttribute("aria-label", `Download speed: ${series.count} measured samples, latest ${(series.latest / 1e6).toFixed(2)} megabytes per second`);
  if (series.count === 1) {
    const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    const [x, y] = series.points.split(",");
    dot.setAttribute("cx", x);
    dot.setAttribute("cy", y);
    dot.setAttribute("r", "2");
    chart.append(dot);
    return;
  }
  const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  line.setAttribute("points", series.points);
  chart.append(line);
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
    edgeInboxError = `Could not migrate the old Edge inbox; the data was retained: ${errorText(error)}`;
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
    placeholder.textContent = "No channels — add one in Settings";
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
    edit.textContent = "Edit";
    edit.addEventListener("click", () => {
      editingChannel = index;
      $("channel-name").value = channel.name;
      $("channel-id").value = channel.id;
      $("save-channel").textContent = "Save changes";
      $("cancel-channel").hidden = false;
      $("channel-name").focus();
    });
    const remove = document.createElement("button");
    remove.className = "text-button";
    remove.textContent = "Delete";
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

function translateStatus(value) {
  const statuses = {
    "Sẵn sàng đăng video.": "Ready",
    "Đã lưu chế độ nội dung.": "Content mode saved",
    "Đã lưu thư mục tải.": "Download folder saved",
    "Đã lưu danh sách kênh.": "Channels saved",
    "Đã lưu token.": "Token saved",
    "Đã xóa token.": "Token deleted",
    "Đang lấy video…": "Fetching video…",
    "Đang tải video…": "Downloading video…",
    "Đang hoàn tất…": "Finishing download…",
    "Đang chuẩn bị nội dung…": "Preparing content…",
    "Đang gửi lên Telegram…": "Sending to Telegram…",
    "Đang thử đăng lại lên Telegram…": "Retrying Telegram post…",
    "Đã tải và đăng Telegram!": "Downloaded and posted",
    "Tải xong!": "Download complete",
    "Đã đăng; theo dõi X đã dừng.": "Posted; X monitoring stopped",
    "Đã đăng; có lưu ý.": "Posted with a notice",
    "Đã tải; có lưu ý.": "Downloaded with a notice",
    "Đã tải, nhưng chưa đăng hết lên Telegram.": "Downloaded; posting incomplete",
    "Không tải được video.": "Video download failed",
    "Đã dừng theo dõi lượt thích.": "Likes monitoring stopped",
    "Đang kết nối API X…": "Connecting to X API…",
    "Đang xử lý bài X đã thích…": "Processing liked X post…",
    "Đang theo dõi lượt thích X.": "Monitoring X likes",
    "Không thể theo dõi lượt thích X.": "Could not monitor X likes",
    "Đã dừng theo dõi; chưa thể xử lý bài đang chờ.": "Monitoring stopped; queued post not processed",
  };
  return statuses[value] || value;
}

function translateDetail(value) {
  const details = {
    "Dán link bài viết hoặc video để bắt đầu.": "Paste a post or video link to get started.",
    "Vui lòng đợi. Tốc độ phụ thuộc vào kết nối và nguồn video.": "Please wait. Speed depends on the connection and video source.",
    "Đang tải, chưa xác định được tổng dung lượng.": "Downloading; total size is unknown.",
    "Đang lưu tệp vào thư mục đã chọn.": "Saving files to the selected folder.",
    "Đang chờ Telegram xác nhận. Không thử lại khi tác vụ còn chạy.": "Waiting for Telegram confirmation. Do not retry while the task is running.",
    "Kiểm tra mỗi 60 giây; chỉ xử lý lượt thích mới sau khi bắt đầu.": "Checks every 60 seconds; only likes made after monitoring starts are processed.",
    "Các bài đang chờ chỉ được giữ khi ứng dụng còn mở.": "Queued posts are only retained while the app is open.",
    "Token được lưu trong Windows Credential Manager.": "The token is stored in Windows Credential Manager.",
  };
  if (details[value]) return details[value];
  return String(value || "")
    .replace(/^Đã tải (\d+)%\.$/, "Downloaded $1%.")
    .replace(/^Đã tải (\d+) video\. Lần dịch đầu có thể cần tải mô hình\.$/, "Downloaded $1 videos. The first translation may require a model download.")
    .replace(/^Đã lưu (\d+) video\. Tệp cuối: /, "Saved $1 videos. Last file: ")
    .replace(/^Đã xác nhận (\d+)\/(\d+) video\.$/, "Confirmed $1/$2 videos.")
    .replace(/^Bài mới có video sẽ được đăng tới /, "New video posts will be sent to ")
    .replace(/^Đang tải (.+) và đăng tới (.+)\.$/, "Downloading $1 and posting to $2.");
}

function render(updated) {
  if (!updated) return;
  state = updated;
  renderChannels(state.channels);
  $("mode").value = state.mode;
  $("folder").textContent = state.folder;
  $("status").textContent = translateStatus(state.status);
  const isFailure = ["Không tải được video.", "Không thể theo dõi lượt thích X.", "Đã tải, nhưng chưa đăng hết lên Telegram.", "Đã dừng theo dõi; chưa thể xử lý bài đang chờ."].includes(state.status);
  $("task-status-dot").dataset.state = isFailure ? "error" : state.busy ? "active" : "idle";
  $("detail").textContent = translateDetail(state.detail);
  if (state.progressKnown) $("progress").value = state.progress;
  else if (state.busy) $("progress").removeAttribute("value");
  else $("progress").value = 0;
  $("progress-value").textContent = state.progressKnown ? `${Math.round(state.progress)}%` : "—";
  renderSpeed(state.downloadSpeedSamples);
  $("retry").hidden = !state.canRetry;
  $("monitor-status").textContent = ({
    "Đang tắt": "Off", "Đang kết nối": "Connecting", "Đang theo dõi": "Monitoring",
    "Đã dừng do lỗi": "Stopped due to error",
  })[state.monitorStatus] || state.monitorStatus;
  $("monitor").setAttribute("aria-checked", String(state.monitorRunning));
  $("telegram-saved").textContent = state.hasTelegramToken ? "· Saved" : "· Not saved";
  $("x-saved").textContent = state.hasXToken ? "· Saved" : "· Not saved";
  $("reveal").disabled = !state.lastFile;
  for (const id of ["post", "download", "retry", "mode", "channel", "choose-folder", "save-telegram",
    "delete-telegram", "save-x", "delete-x", "save-channel"]) $(id).disabled = state.busy || backendFailed;
  $("monitor").disabled = backendFailed || (state.busy && !state.monitorRunning);
  $("save-x").disabled ||= state.monitorRunning;
  $("delete-x").disabled ||= state.monitorRunning;
  $("post").textContent = state.busy ? "Processing…" : "Post to Telegram ↗";
  const errors = [state.channelError, state.modeError, state.folderError, state.tokenError, state.xTokenError, state.edgeError].filter(Boolean);
  storageError = errors.join(" ");
  renderEdgeLinks();
  displayErrors();
}

function resetChannelForm() {
  editingChannel = null;
  $("channel-name").value = "";
  $("channel-id").value = "";
  $("save-channel").textContent = "Add channel";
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
    if (!text) throw new Error("No link found in the clipboard.");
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
