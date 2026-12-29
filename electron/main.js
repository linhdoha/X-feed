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
let edgeBridgeStatus = "Starting the Edge bridge…";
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
      sendToWindow("backend_error", "Invalid response from the backend.");
      return;
    }
    if (message.event) {
      if (message.event === "state") currentState = message.data;
      if (message.event === "background_error" && mainWindow && !mainWindow.isVisible() && Notification.isSupported()) {
        new Notification({ title: "Veyra", body: "Automatic processing stopped. Open the app to check." }).show();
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
      request.reject(new Error("The backend stopped. Restart the app."));
    }
    pending.clear();
    if (!isQuitting) sendToWindow("backend_error", "The backend stopped. Restart the app.");
  };
  backend.stdin.on("error", fail);
  backend.on("error", fail);
  backend.on("exit", fail);
}

function command(method, params = {}) {
  if (!allowedMethods.has(method)) return Promise.reject(new Error("Unsupported request."));
  if (!backend || backend.exitCode !== null || backend.stdin.destroyed) {
    return Promise.reject(new Error("The backend is not ready."));
  }
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error("The backend is not responding. Restart the app."));
    }, 30000);
    pending.set(id, { resolve, reject, timer });
    backend.stdin.write(JSON.stringify({ id, method, params }) + "\n", "utf8", (error) => {
      if (error && pending.has(id)) {
        clearTimeout(timer);
        pending.delete(id);
        reject(new Error("Could not connect to the backend."));
      }
    });
  });
}

function loadEdgeToken() {
  if (!fs.existsSync(edgeTokenPath)) return null;
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error("Windows Credential Manager is not ready to open the Edge pairing code.");
  }
  return safeStorage.decryptString(fs.readFileSync(edgeTokenPath));
}

function getEdgeToken() {
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error("Cannot encrypt the pairing code on this device.");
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
    throw new Error("Cannot encrypt the pairing code on this device.");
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
    new Notification({ title: "Veyra", body: `Received a liked link from ${post.source}. Open Veyra to process it.` }).show();
  }
}

async function startEdgeBridge() {
  edgeBridge = createEdgeBridge({ tokenProvider: loadEdgeToken, onLike: receiveEdgeLike });
  try {
    await edgeBridge.listen();
    edgeBridgeStatus = "The Edge bridge is running on this device.";
  } catch (error) {
    edgeBridgeStatus = `Could not start the Edge bridge: ${error.message}`;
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
        type: "warning", title: "Quit Veyra?", buttons: ["Stay", "Quit"], defaultId: 0, cancelId: 0,
        message: "Monitoring will stop; X progress and queued posts are only retained while the app runs. Telegram may already have received an Edge post in progress; check the channel before reposting.",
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
    { label: "Open Veyra", click: () => { mainWindow.show(); mainWindow.focus(); } },
    { label: "Quit", click: requestQuit },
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
  if (!file.isFile() || file.size > 2 * 1024 * 1024) throw new Error("Invalid preview image.");
  return `data:image/jpeg;base64,${fs.readFileSync(job.thumbnail).toString("base64")}`;
});
ipcMain.handle("edge-open-video", async (event, id) => {
  if (!trusted(event) || typeof id !== "string") throw new Error("Yêu cầu không được phép.");
  const job = currentState?.edgeJobs?.find((item) => item.id === id);
  if (!job?.video || !fs.existsSync(job.video)) throw new Error("Downloaded video not found. Generate the preview again.");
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
    title: "Choose a download folder", properties: ["openDirectory"],
    defaultPath: currentState?.folder,
  });
  return result.canceled ? null : command("set_folder", { folder: result.filePaths[0] });
});
ipcMain.handle("open-folder", async (event) => {
  if (!trusted(event)) throw new Error("Yêu cầu không được phép.");
  if (!currentState?.folder) throw new Error("No download folder selected.");
  const error = await shell.openPath(currentState.folder);
  if (error) throw new Error(error);
});
ipcMain.handle("reveal-file", async (event) => {
  if (!trusted(event)) throw new Error("Yêu cầu không được phép.");
  if (!currentState?.lastFile || !fs.existsSync(currentState.lastFile)) {
    throw new Error("The downloaded file was not found. It may have been moved or deleted.");
  }
  shell.showItemInFolder(currentState.lastFile);
});
const confirmations = {
  discard: ["Discard the incomplete post?", "Starting a new download removes the ability to retry the previous videos."],
  retry: ["Retry posting?", "Check the channel first: unconfirmed content may have been posted before the connection was interrupted."],
  deleteToken: ["Delete token?", "The saved token will be removed from Windows Credential Manager."],
  deleteChannel: ["Delete channel?", "The channel will be removed from the local list."],
  clearEdgeInbox: ["Clear Edge links?", "Waiting links will be removed from the Veyra list."],
  rotateEdgePairing: ["Rotate the Edge pairing code?", "Extensions using the old code cannot send links until updated."],
  enableEdgePosting: ["Enable automatic posting?", "Waiting and new Edge likes will be posted to the selected channel, up to three at a time. Make sure you have permission to use the content."],
};
ipcMain.handle("confirm", async (event, key) => {
  if (!trusted(event) || !Object.hasOwn(confirmations, key)) throw new Error("Yêu cầu không được phép.");
  const [title, message] = confirmations[key];
  const { response } = await dialog.showMessageBox(mainWindow, {
    type: "warning", title, message, buttons: ["Cancel", "Continue"], defaultId: 0, cancelId: 0,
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
        sendToWindow("notice", `Could not start the system tray: ${error.message}. Closing the window will quit the app.`);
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
