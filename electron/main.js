const { app, BrowserWindow, ipcMain, shell, dialog, protocol } = require("electron");
const path = require("path");
require("dotenv").config({ path: path.join(__dirname, "..", ".env") });
const { spawn } = require("child_process");
const { createAuthServer } = require("./auth-server");

const isDev = process.env.NODE_ENV !== "production" && !app.isPackaged;
const API_PORT = 38473;
const API_BASE = `http://127.0.0.1:${API_PORT}`;

let pythonProcess = null;
let authServer = null;

function spawnPythonSidecar() {
  const isPackaged = app.isPackaged;
  const backendPath = isPackaged
    ? path.join(process.resourcesPath, "backend")
    : path.join(__dirname, "..", "backend");
  const pythonCmd = process.platform === "win32" ? "python" : "python3";
  pythonProcess = spawn(pythonCmd, ["-m", "monocle.main", "serve", "--port", String(API_PORT)], {
    cwd: backendPath,
    env: { ...process.env },
  });
  pythonProcess.stdout?.on("data", (d) => process.stdout.write(d));
  pythonProcess.stderr?.on("data", (d) => process.stderr.write(d));
  pythonProcess.on("error", (err) => console.error("Python sidecar error:", err));
  pythonProcess.on("exit", (code) => console.log("Python sidecar exited:", code));
}

function killPythonSidecar() {
  if (pythonProcess) {
    pythonProcess.kill();
    pythonProcess = null;
  }
}

async function fetchApi(method, path, body) {
  const opts = { method };
  if (body) {
    opts.body = JSON.stringify(body);
    opts.headers = { "Content-Type": "application/json" };
  }
  const res = await fetch(`${API_BASE}${path}`, opts);
  if (!res.ok) {
    const err = await res.text();
    throw new Error(err || res.statusText);
  }
  return res.json();
}

function createWindow() {
  const win = new BrowserWindow({
    width: 1200,
    height: 800,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
    backgroundColor: "#3D2B1F",
  });

  if (isDev) {
    win.loadURL("http://localhost:5173");
    win.webContents.openDevTools();
  } else {
    win.loadFile(path.join(__dirname, "../frontend/dist/index.html"));
  }
}

app.whenReady().then(() => {
  // Register a custom protocol so the renderer can load local images
  // (e.g. capsule.png) without hitting CSP/file:// restrictions.
  protocol.registerFileProtocol("local-file", (request, callback) => {
    const filePath = decodeURIComponent(
      request.url.replace(/^local-file:\/\//, "")
    );
    callback({ path: filePath });
  });

  spawnPythonSidecar();
  setTimeout(createWindow, 1200);
});

app.on("window-all-closed", () => {
  killPythonSidecar();
  if (process.platform !== "darwin") app.quit();
});

app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    spawnPythonSidecar();
    createWindow();
  }
});

app.on("before-quit", killPythonSidecar);

ipcMain.handle("monocle:discoverPlugins", async () => {
  return fetchApi("GET", "/plugins");
});

ipcMain.handle("monocle:runPlugin", async (_, platform) => {
  return fetchApi("POST", `/plugins/${encodeURIComponent(platform)}/run`);
});

ipcMain.handle("monocle:getLibrary", async () => {
  return fetchApi("GET", "/library");
});

async function linkWithExternalBrowser(platform, getUrl, onLinked) {
  return new Promise((resolve, reject) => {
    const onCallback = async (err, account) => {
      if (authServer) {
        authServer.close();
        authServer = null;
      }
      if (err) {
        reject(err);
        return;
      }
      try {
        await fetchApi("POST", "/accounts/link", account);
        if (onLinked) await onLinked(account);
        resolve(account);
      } catch (e) {
        reject(e);
      }
    };
    createAuthServer(onCallback)
      .then((server) => {
        authServer = server;
        shell.openExternal(getUrl());
      })
      .catch(reject);
  });
}

ipcMain.handle("monocle:launchGame", async (_, platform, gameId) => {
  return fetchApi("POST", `/launch/${encodeURIComponent(platform)}/${encodeURIComponent(gameId)}`);
});

ipcMain.handle("monocle:installGame", async (_, platform, gameId) => {
  return fetchApi("POST", `/install/${encodeURIComponent(platform)}/${encodeURIComponent(gameId)}`);
});

ipcMain.handle("monocle:linkSteam", async () => {
  return linkWithExternalBrowser(
    "steam",
    () => `http://127.0.0.1:38475/auth/steam`,
    async (account) => {
      try {
        await fetchApi("POST", "/sync/steam");
      } catch (syncErr) {
        console.warn("Auto-sync after link failed:", syncErr.message);
      }
    }
  );
});

ipcMain.handle("monocle:getLinkedAccounts", async () => {
  return fetchApi("GET", "/accounts/linked");
});

ipcMain.handle("monocle:getSyncStatus", async () => {
  return fetchApi("GET", "/sync/status");
});

async function openEpicLoginWindow() {
  return new Promise((resolve, reject) => {
    // This is the official Epic Games Launcher Client ID
    const eglClientId = "34a02cf8f4414e29b15921876da36f9a";
    const redirectTarget = "https://www.epicgames.com/id/api/redirect";
    const url = `https://www.epicgames.com/id/login?redirectUrl=${encodeURIComponent(
      `${redirectTarget}?clientId=${eglClientId}&responseType=code`
    )}`;

    // Use a clean partitioned session
    const partition = "persist:epic-login";
    const loginWin = new BrowserWindow({
      width: 500,
      height: 700,
      title: "Epic Games Sign In",
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
        partition: partition,
      },
    });

    let codeCaptured = false;

    const handleUrl = (targetUrl) => {
      if (codeCaptured) return;
      if (targetUrl.includes("code=")) {
        try {
          // Use regex as it's more robust than URL parser for fragments/weird formats
          const match = targetUrl.match(/[?&]code=([^&]+)/);
          const code = match ? match[1] : null;

          if (code) {
            console.log("Captured Epic Authorize Code from URL:", code);
            codeCaptured = true;
            resolve(code);
            // Wait a tiny bit before destroying to avoid race conditions
            setTimeout(() => {
              if (!loginWin.isDestroyed()) loginWin.destroy();
            }, 100);
          }
        } catch (e) {
          console.error("Failed to parse Epic callback URL:", e);
        }
      }
    };

    // More aggressive interception via webRequest
    const winSession = loginWin.webContents.session;
    winSession.webRequest.onBeforeRequest(
      { urls: ["*://*/*code=*"] },
      (details, callback) => {
        handleUrl(details.url);
        callback({});
      }
    );

    loginWin.webContents.on("will-navigate", (e, url) => handleUrl(url));
    loginWin.webContents.on("did-navigate", (e, url) => handleUrl(url));
    loginWin.webContents.on("did-get-redirect-request", (e, old, url) => handleUrl(url));

    // Fallback: Check page content if redirect happened silently or rendered as JSON
    loginWin.webContents.on("did-stop-loading", async () => {
      if (codeCaptured) return;
      const currentUrl = loginWin.webContents.getURL();
      handleUrl(currentUrl);

      if (!codeCaptured) {
        try {
          const bodyText = await loginWin.webContents.executeJavaScript("document.body.innerText");
          if (bodyText.includes('"authorizationCode"')) {
            const match = bodyText.match(/"authorizationCode"\s*:\s*"([^"]+)"/);
            if (match && match[1]) {
              console.log("Captured Epic Authorize Code from page body text!");
              codeCaptured = true;
              resolve(match[1]);
              setTimeout(() => {
                if (!loginWin.isDestroyed()) loginWin.destroy();
              }, 100);
            }
          }
        } catch (e) {
          // Ignore errors during JS execution
        }
      }
    });

    loginWin.on("closed", () => {
      if (!codeCaptured) {
        reject(new Error("Login window closed without completion"));
      }
    });

    loginWin.loadURL(url);
  });
}

ipcMain.handle("monocle:linkEpic", async () => {
  try {
    const code = await openEpicLoginWindow();

    const account = {
      platform_id: "epic",
      user_id: "epic_" + code.slice(0, 10),
      username: "Epic User",
      credentials: code
    };

    await fetchApi("POST", "/accounts/link", account);

    // Trigger sync immediately
    try {
      await fetchApi("POST", "/sync/epic");
    } catch (syncErr) {
      console.warn("Auto-sync after Epic link failed:", syncErr.message);
    }

    return account;
  } catch (e) {
    throw new Error(e.message || "Epic link failed");
  }
});

ipcMain.handle("monocle:linkGog", async () => {
  const clientId = process.env.GOG_CLIENT_ID || "";
  if (!clientId) {
    throw new Error("GOG_CLIENT_ID not configured");
  }
  const redirectUri = "http://127.0.0.1:38475/auth/gog/callback";
  const url = `https://login.gog.com/oauth/authorize?client_id=${clientId}&redirect_uri=${encodeURIComponent(redirectUri)}&response_type=code&layout=client2`;

  return linkWithExternalBrowser("gog", () => url);
});

ipcMain.handle("monocle:unlinkAccount", async (_, platform) => {
  return fetchApi("DELETE", `/accounts/link/${encodeURIComponent(platform)}`);
});

ipcMain.handle("monocle:syncPlatform", async (_, platform) => {
  return fetchApi("POST", `/sync/${encodeURIComponent(platform)}`);
});

ipcMain.handle("monocle:getDeals", async (_, storeIds, filters) => {
  const qs = new URLSearchParams();
  if (storeIds && storeIds.length) qs.append("store_ids", storeIds.join(","));
  if (filters) {
    if (filters.upperPrice !== undefined) qs.append("upperPrice", filters.upperPrice);
    if (filters.lowerPrice !== undefined) qs.append("lowerPrice", filters.lowerPrice);
    if (filters.savings !== undefined) qs.append("savings", filters.savings);
    if (filters.onSale !== undefined) qs.append("onSale", filters.onSale);
    if (filters.pageNumber !== undefined) qs.append("pageNumber", filters.pageNumber);
    if (filters.title !== undefined) qs.append("title", filters.title);
  }
  return fetchApi("GET", `/marketplace/deals?${qs.toString()}`);
});

ipcMain.handle("monocle:getStores", async () => {
  return fetchApi("GET", "/marketplace/stores");
});

ipcMain.handle("monocle:openExternal", async (_, url) => {
  shell.openExternal(url);
});

// ---------------------------------------------------------------------------
// Offline Games
// ---------------------------------------------------------------------------

ipcMain.handle("monocle:getOfflineFolders", async () => {
  return fetchApi("GET", "/offline/folders");
});

ipcMain.handle("monocle:addOfflineFolder", async () => {
  const result = await dialog.showOpenDialog({
    title: "Select Game Folder to Scan",
    properties: ["openDirectory"],
  });
  if (result.canceled || !result.filePaths.length) return null;
  const folderPath = result.filePaths[0];
  return fetchApi("POST", "/offline/folders", { path: folderPath });
});

ipcMain.handle("monocle:removeOfflineFolder", async (_, folderId) => {
  return fetchApi("DELETE", `/offline/folders/${encodeURIComponent(folderId)}`);
});

ipcMain.handle("monocle:scanOfflineGames", async () => {
  return fetchApi("POST", "/offline/scan");
});

ipcMain.handle("monocle:getOfflineGames", async () => {
  return fetchApi("GET", "/offline/games");
});

ipcMain.handle("monocle:openFolderInExplorer", async (_, folderPath) => {
  shell.openPath(folderPath);
});
