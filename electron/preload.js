const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("monocleApi", {
  discoverPlugins: () => ipcRenderer.invoke("monocle:discoverPlugins"),
  runPlugin: (platform) => ipcRenderer.invoke("monocle:runPlugin", platform),
  getLibrary: () => ipcRenderer.invoke("monocle:getLibrary"),
  launchGame: (platform, gameId) => ipcRenderer.invoke("monocle:launchGame", platform, gameId),
  installGame: (platform, gameId) => ipcRenderer.invoke("monocle:installGame", platform, gameId),
  linkSteam: () => ipcRenderer.invoke("monocle:linkSteam"),
  linkEpic: () => ipcRenderer.invoke("monocle:linkEpic"),
  linkGog: () => ipcRenderer.invoke("monocle:linkGog"),
  getLinkedAccounts: () => ipcRenderer.invoke("monocle:getLinkedAccounts"),
  getSyncStatus: () => ipcRenderer.invoke("monocle:getSyncStatus"),
  syncPlatform: (platform) => ipcRenderer.invoke("monocle:syncPlatform", platform),
  getDeals: (storeIds, filters) => ipcRenderer.invoke("monocle:getDeals", storeIds, filters),
  unlinkAccount: (platform) => ipcRenderer.invoke("monocle:unlinkAccount", platform),
  getStores: () => ipcRenderer.invoke("monocle:getStores"),
  openExternal: (url) => ipcRenderer.invoke("monocle:openExternal", url),
  // Offline games
  getOfflineFolders: () => ipcRenderer.invoke("monocle:getOfflineFolders"),
  addOfflineFolder: () => ipcRenderer.invoke("monocle:addOfflineFolder"),
  removeOfflineFolder: (id) => ipcRenderer.invoke("monocle:removeOfflineFolder", id),
  scanOfflineGames: () => ipcRenderer.invoke("monocle:scanOfflineGames"),
  getOfflineGames: () => ipcRenderer.invoke("monocle:getOfflineGames"),
  openFolderInExplorer: (path) => ipcRenderer.invoke("monocle:openFolderInExplorer", path),
});
