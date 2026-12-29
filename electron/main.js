const { app, BrowserWindow, clipboard, dialog, ipcMain, Notification, safeStorage, shell, Tray, Menu } = require("electron");
const { randomBytes } = require("node:crypto");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");
const { pathToFileURL } = require("node:url");
const { readLink } = require("./clipboard");
const { createEdgeBridge } = require("./edge-bridge");

app.setPath("userData", path.join(app.getPath("appData"), "ClipRelay"));
const edgeTokenPath = path.join(app.getPath("userData"), "edge-extension-token.dat");
const root = path.resolve(__dirname, "..");
const icon = app.isPackaged
  ? path.join(process.resourcesPath, "app.ico")
  : path.join(root, "assets", "app.ico");
const allowedMethods = new Set([
  "state", "set_mode", "set_folder", "set_channels", "save_token", "delete_token",
  "start", "retry", "toggle_monitor",
  "edge_add", "edge_toggle", "edge_remove", "edge_preview",
]);
const rendererMethods = new Set([...allowedMethods].filter((method) => method !== "set_folder"));
let mainWindow;
let tray;
let backend;
let currentState;
let nextId = 0;
let isQuitting = false;
let requestingQuit = false;
let edgeBridge;
let edgeBridgeStatus = "Đang khởi động cầu nối Edge…";
const pending = new Map();

function sendToWindow(event, data) {
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("backend-event", { event, data });
}

function startBackend() {
  const executable = app.isPackaged
    ? path.join(process.resourcesPath, "ClipRelayBackend", "ClipRelayBackend.exe")
    : path.join(root, ".venv", "Scripts", "python.exe");
  const args = app.isPackaged ? [] : ["-u", path.join(root, "electron_backend.py")];
  backend = spawn(executable, args, {
    windowsHide: true,
    stdio: ["pipe", "pipe", "pipe"],
    env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  backend.stderr.on("data", (chunk) => console.error("Veyra backend:", chunk.toString()));
  const lines = readline.createInterface({ input: backend.stdout });
  lines.on("line", (line) => {
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      sendToWindow("backend_error", "Phản hồi từ bộ xử lý không hợp lệ.");
      return;
    }
    if (message.event) {
      if (message.event === "state") currentState = message.data;
      if (message.event === "background_error" && mainWindow && !mainWindow.isVisible() && Notification.isSupported()) {
        new Notification({ title: "Veyra", body: "Đã dừng xử lý tự động. Mở ứng dụng để kiểm tra." }).show();
      }
      sendToWindow(message.event, message.data);
      return;
    }
    const request = pending.get(message.id);
    if (!request) return;
    pending.delete(message.id);
    clearTimeout(request.timer);
    if (message.error) request.reject(new Error(message.error));
    else {
      currentState = message.result;
      request.resolve(message.result);
    }
  });
  const fail = () => {
    for (const request of pending.values()) {
      clearTimeout(request.timer);
      request.reject(new Error("Bộ xử lý đã dừng. Hãy mở lại ứng dụng."));
    }
    pending.clear();
    if (!isQuitting) sendToWindow("backend_error", "Bộ xử lý đã dừng. Hãy mở lại ứng dụng.");
  };
  backend.stdin.on("error", fail);
  backend.on("error", fail);
  backend.on("exit", fail);
}

function command(method, params = {}) {
  if (!allowedMethods.has(method)) return Promise.reject(new Error("Yêu cầu không được hỗ trợ."));
  if (!backend || backend.exitCode !== null || backend.stdin.destroyed) {
    return Promise.reject(new Error("Bộ xử lý chưa sẵn sàng."));
  }
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error("Bộ xử lý không phản hồi. Hãy mở lại ứng dụng."));
    }, 30000);
    pending.set(id, { resolve, reject, timer });
    backend.stdin.write(JSON.stringify({ id, method, params }) + "\n", "utf8", (error) => {
      if (error && pending.has(id)) {
        clearTimeout(timer);
        pending.delete(id);
        reject(new Error("Không kết nối được bộ xử lý."));
      }
    });
  });
}

function loadEdgeToken() {
  if (!fs.existsSync(edgeTokenPath)) return null;
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error("Windows Credential Manager chưa sẵn sàng để mở mã ghép đôi Edge.");
  }
  return safeStorage.decryptString(fs.readFileSync(edgeTokenPath));
}

function getEdgeToken() {
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error("Không thể mã hóa mã ghép đôi trên thiết bị này.");
  }
  const saved = loadEdgeToken();
  if (saved) return saved;
  const token = randomBytes(32).toString("hex");
  fs.mkdirSync(path.dirname(edgeTokenPath), { recursive: true });
  fs.writeFileSync(edgeTokenPath, safeStorage.encryptString(token));
  return token;
}

function rotateEdgeToken() {
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error("Không thể mã hóa mã ghép đôi trên thiết bị này.");
  }
  const token = randomBytes(32).toString("hex");
  fs.mkdirSync(path.dirname(edgeTokenPath), { recursive: true });
  fs.writeFileSync(edgeTokenPath, safeStorage.encryptString(token));
  return token;
}

async function receiveEdgeLike(post) {
  const updated = await command("edge_add", {
    id: post.id, url: post.url, source: post.source, received_at: Date.now(),
  });
  sendToWindow("state", updated);
  if (mainWindow && !mainWindow.isVisible() && Notification.isSupported()) {
    new Notification({ title: "Veyra", body: `Đã nhận link Like từ ${post.source}. Mở Veyra để xử lý.` }).show();
  }
}

async function startEdgeBridge() {
  edgeBridge = createEdgeBridge({ tokenProvider: loadEdgeToken, onLike: receiveEdgeLike });
  try {
    await edgeBridge.listen();
    edgeBridgeStatus = "Cầu nối Edge đang chạy trên máy này.";
  } catch (error) {
    edgeBridgeStatus = `Không khởi động được cầu nối Edge: ${error.message}`;
    console.error(edgeBridgeStatus);
  }
}

function trusted(event) {
  return mainWindow && event.sender === mainWindow.webContents &&
    event.senderFrame === mainWindow.webContents.mainFrame &&
    event.senderFrame.url === pathToFileURL(path.join(__dirname, "index.html")).href;
}

async function requestQuit() {
  if (requestingQuit) return;
  requestingQuit = true;
  try {
    if (currentState && (currentState.busy || currentState.monitorRunning || currentState.canRetry || currentState.queued || currentState.edgeRunning)) {
      const { response } = await dialog.showMessageBox(mainWindow, {
        type: "warning", title: "Thoát Veyra?", buttons: ["Ở lại", "Thoát"], defaultId: 0, cancelId: 0,
        message: "Theo dõi sẽ dừng; tiến trình và hàng chờ X chỉ được giữ khi ứng dụng còn chạy. Bài Edge đang gửi có thể đã được Telegram nhận; hãy kiểm tra kênh trước khi đăng lại.",
      });
      if (response !== 1) return;
    }
    isQuitting = true;
    if (edgeBridge) await edgeBridge.close();
    if (backend && !backend.stdin.destroyed) backend.stdin.end();
    app.quit();
  } finally {
    requestingQuit = false;
  }
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1120, height: 800, minWidth: 720, minHeight: 610,
    backgroundColor: "#14212c", title: "Veyra", icon, autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  mainWindow.webContents.on("will-navigate", (event) => event.preventDefault());
  mainWindow.on("close", (event) => {
    if (!isQuitting) {
      event.preventDefault();
      if (tray) mainWindow.hide();
      else requestQuit();
    }
  });
  mainWindow.loadFile(path.join(__dirname, "index.html"));
}

function createTray() {
  tray = new Tray(icon);
  tray.setToolTip("Veyra");
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "Mở ứng dụng", click: () => { mainWindow.show(); mainWindow.focus(); } },
    { label: "Thoát", click: requestQuit },
  ]));
  tray.on("click", () => { mainWindow.show(); mainWindow.focus(); });
}

ipcMain.handle("command", async (event, method, params) => {
  if (!trusted(event) || !rendererMethods.has(method)) throw new Error("Yêu cầu không được phép.");
  return command(method, params);
});
ipcMain.handle("edge-pairing-token", (event) => {
  if (!trusted(event)) throw new Error("Yêu cầu không được phép.");
  return getEdgeToken();
});
ipcMain.handle("edge-pairing-rotate", (event) => {
  if (!trusted(event)) throw new Error("Yêu cầu không được phép.");
  return rotateEdgeToken();
});
ipcMain.handle("edge-bridge-status", (event) => {
  if (!trusted(event)) throw new Error("Yêu cầu không được phép.");
  return edgeBridgeStatus;
});
ipcMain.handle("edge-thumbnail", (event, id) => {
  if (!trusted(event) || typeof id !== "string") throw new Error("Yêu cầu không được phép.");
  const job = currentState?.edgeJobs?.find((item) => item.id === id);
  if (!job?.thumbnail) return null;
  const file = fs.statSync(job.thumbnail);
  if (!file.isFile() || file.size > 2 * 1024 * 1024) throw new Error("Ảnh xem trước không hợp lệ.");
  return `data:image/jpeg;base64,${fs.readFileSync(job.thumbnail).toString("base64")}`;
});
ipcMain.handle("edge-open-video", async (event, id) => {
  if (!trusted(event) || typeof id !== "string") throw new Error("Yêu cầu không được phép.");
  const job = currentState?.edgeJobs?.find((item) => item.id === id);
  if (!job?.video || !fs.existsSync(job.video)) throw new Error("Không tìm thấy video đã tải. Hãy xem trước lại.");
  const error = await shell.openPath(job.video);
  if (error) throw new Error(error);
});
ipcMain.handle("paste", (event) => {
  if (!trusted(event)) throw new Error("Yêu cầu không được phép.");
  return readLink(clipboard);
});
ipcMain.handle("choose-folder", async (event) => {
  if (!trusted(event)) throw new Error("Yêu cầu không được phép.");
  const result = await dialog.showOpenDialog(mainWindow, {
    title: "Chọn thư mục lưu video", properties: ["openDirectory"],
    defaultPath: currentState?.folder,
  });
  return result.canceled ? null : command("set_folder", { folder: result.filePaths[0] });
});
ipcMain.handle("open-folder", async (event) => {
  if (!trusted(event)) throw new Error("Yêu cầu không được phép.");
  if (!currentState?.folder) throw new Error("Chưa chọn thư mục lưu video.");
  const error = await shell.openPath(currentState.folder);
  if (error) throw new Error(error);
});
ipcMain.handle("reveal-file", async (event) => {
  if (!trusted(event)) throw new Error("Yêu cầu không được phép.");
  if (!currentState?.lastFile || !fs.existsSync(currentState.lastFile)) {
    throw new Error("Không tìm thấy tệp đã tải. Tệp có thể đã bị di chuyển hoặc xóa.");
  }
  shell.showItemInFolder(currentState.lastFile);
});
const confirmations = {
  discard: ["Bỏ lần đăng chưa hoàn tất?", "Tải bài mới sẽ bỏ khả năng thử đăng lại các video trước."],
  retry: ["Thử đăng lại?", "Hãy kiểm tra kênh trước: nội dung chưa được xác nhận có thể đã đăng khi kết nối gián đoạn."],
  deleteToken: ["Xóa token?", "Token đã lưu sẽ bị xóa khỏi Windows Credential Manager."],
  deleteChannel: ["Xóa kênh?", "Kênh sẽ bị xóa khỏi danh sách trên máy."],
  clearEdgeInbox: ["Xóa link đã nhận từ Edge?", "Các link đang chờ trong danh sách Veyra sẽ bị xóa."],
  rotateEdgePairing: ["Đổi mã ghép đôi Edge?", "Extension đang dùng mã cũ sẽ không thể gửi link cho đến khi bạn cập nhật mã mới."],
  enableEdgePosting: ["Bật tự đăng bài Like?", "Các bài Edge đang chờ và lượt Like mới sẽ được đăng tới kênh đang chọn, tối đa 3 bài song song. Hãy đảm bảo bạn có quyền sử dụng nội dung."],
};
ipcMain.handle("confirm", async (event, key) => {
  if (!trusted(event) || !Object.hasOwn(confirmations, key)) throw new Error("Yêu cầu không được phép.");
  const [title, message] = confirmations[key];
  const { response } = await dialog.showMessageBox(mainWindow, {
    type: "warning", title, message, buttons: ["Hủy", "Tiếp tục"], defaultId: 0, cancelId: 0,
  });
  return response === 1;
});

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => { if (mainWindow) mainWindow.show(); });
  app.whenReady().then(async () => {
    app.setAppUserModelId("XVideoDownloader.Desktop");
    Menu.setApplicationMenu(Menu.buildFromTemplate([{ role: "editMenu" }]));
    startBackend();
    await startEdgeBridge();
    createWindow();
    try {
      createTray();
    } catch (error) {
      tray = null;
      mainWindow.webContents.once("did-finish-load", () => {
        sendToWindow("notice", `Không khởi động được khay hệ thống: ${error.message}. Đóng cửa sổ sẽ thoát ứng dụng.`);
      });
    }
  });
  app.on("before-quit", (event) => {
    if (!isQuitting) {
      event.preventDefault();
      requestQuit();
    }
  });
  app.on("window-all-closed", () => { if (!tray) requestQuit(); });
}
