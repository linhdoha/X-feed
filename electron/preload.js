const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("cliprelay", {
  command: (method, params) => ipcRenderer.invoke("command", method, params),
  paste: () => ipcRenderer.invoke("paste"),
  chooseFolder: () => ipcRenderer.invoke("choose-folder"),
  openFolder: () => ipcRenderer.invoke("open-folder"),
  revealFile: () => ipcRenderer.invoke("reveal-file"),
  confirm: (key) => ipcRenderer.invoke("confirm", key),
  edgePairingToken: () => ipcRenderer.invoke("edge-pairing-token"),
  rotateEdgePairing: () => ipcRenderer.invoke("edge-pairing-rotate"),
  edgeBridgeStatus: () => ipcRenderer.invoke("edge-bridge-status"),
  edgeThumbnail: (id) => ipcRenderer.invoke("edge-thumbnail", id),
  openEdgeVideo: (id) => ipcRenderer.invoke("edge-open-video", id),
  onEvent: (callback) => {
    ipcRenderer.on("backend-event", (_event, message) => callback(message));
  },
});
