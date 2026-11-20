"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("aeroguardDesktop", {
  isDesktop: true,
  connectAccount: () => ipcRenderer.invoke("aeroguard:connect-account"),
  disconnectAccount: () => ipcRenderer.invoke("aeroguard:disconnect-account"),
  getLicenseStatus: () => ipcRenderer.invoke("aeroguard:license-status"),
  syncLicense: () => ipcRenderer.invoke("aeroguard:sync-license"),
  getUpdateStatus: () => ipcRenderer.invoke("aeroguard:update-status"),
  checkForUpdate: () => ipcRenderer.invoke("aeroguard:update-check"),
  downloadUpdate: () => ipcRenderer.invoke("aeroguard:update-download"),
  installUpdate: () => ipcRenderer.invoke("aeroguard:update-install"),
  onUpdateProgress: (callback) => {
    const listener = (_event, progress) => callback(progress);
    ipcRenderer.on("aeroguard:update-progress", listener);
    return () => ipcRenderer.removeListener("aeroguard:update-progress", listener);
  },
  onUpdateStatus: (callback) => {
    const listener = (_event, status) => callback(status);
    ipcRenderer.on("aeroguard:update-status", listener);
    return () => ipcRenderer.removeListener("aeroguard:update-status", listener);
  },
});