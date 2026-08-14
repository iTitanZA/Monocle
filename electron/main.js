const { app, BrowserWindow, ipcMain, shell, dialog, protocol } = require("electron");
const path = require("path");
const fs = require("fs");

// In a packaged build __dirname points inside app.asar, where no .env exists, so
// the old single-path load silently produced an empty environment: STEAM_API_KEY
// was missing and the backend quietly skipped the owned-games API entirely.
// Look in the user's data directory first (secrets stay out of the installer),
// then next to the unpacked resources, then the repo root for `npm run dev`.
function loadEnvFile() {
  const candidates = [
    path.join(
      process.env.LOCALAPPDATA || process.env.APPDATA || require("os").homedir(),
      "Monocle",
      ".env"
    ),
    path.join(process.resourcesPath || "", ".env"),
    path.join(__dirname, "..", ".env"),
  ];
  for (const candidate of candidates) {
    if (candidate && fs.existsSync(candidate)) {
      require("dotenv").config({ path: candidate });
      console.log("Loaded environment from", candidate);
      return candidate;
    }
  }
  console.warn(
    "No .env found. Steam owned-games sync and IGDB metadata need one at " +
      candidates[0]
  );
  return null;
}
loadEnvFile();

const { spawn, execFileSync } = require("child_process");
const { createAuthServer } = require("./auth-server");
const {
  fetchApi,
  refreshAllowedRoots,
  isAllowed,
  markBackendStarting,
} = require("./installBridge");

const isDev = process.env.NODE_ENV !== "production" && !app.isPackaged;
const API_PORT = 38473;

let pythonProcess = null;
let authServer = null;

/**
 * Kill whatever is listening on our API port before starting.
 *
 * If the app is killed rather than closed cleanly (crash, Task Manager, a
 * machine that powered off), killPythonSidecar never runs and the old sidecar
 * keeps the port. The next launch's sidecar then fails to bind and exits, and
 * because the orphan still answers /health the app talks to it quite happily --
 * with whatever environment that older process was started with. That is how a
 * correctly configured app reports "STEAM_API_KEY is not set".
 *
 * The port is ours alone, so anything holding it is a leftover of ours.
 */
function reclaimApiPort(port) {
  if (process.platform !== "win32") return;
  try {
    const out = execFileSync("netstat", ["-ano"], { encoding: "utf8" });
    const pids = new Set();
    for (const line of out.split(/\r?\n/)) {
      const cols = line.trim().split(/\s+/);
      // TCP  <local>  <foreign>  LISTENING  <pid>
      if (cols.length < 5 || cols[0] !== "TCP") continue;
      if (cols[3] !== "LISTENING") continue;
      if (!cols[1].endsWith(`:${port}`)) continue;
      const pid = cols[4];
      if (pid && pid !== "0" && Number(pid) !== process.pid) pids.add(pid);
    }
    for (const pid of pids) {
      try {
        execFileSync("taskkill", ["/PID", pid, "/T", "/F"], { stdio: "ignore" });
        console.warn(`Reclaimed port ${port} from orphaned process ${pid}`);
      } catch {
        // Not ours to kill, or already gone -- the bind below will report it.
      }
    }
  } catch {
    // netstat unavailable; fall through and let the bind attempt decide.
  }
}

function spawnPythonSidecar() {
  const isPackaged = app.isPackaged;
  const backendPath = isPackaged
    ? path.join(process.resourcesPath, "backend")
    : path.join(__dirname, "..", "backend");
  const pythonCmd = process.platform === "win32" ? "python" : "python3";
  // Take the port back first, otherwise this spawn loses the race to an orphan
  // and the app silently runs against the older process.
  reclaimApiPort(API_PORT);
  pythonProcess = spawn(pythonCmd, ["-m", "monocle.main", "serve", "--port", String(API_PORT)], {
    cwd: backendPath,
    env: { ...process.env },
  });
  pythonProcess.stdout?.on("data", (d) => process.stdout.write(d));
  pythonProcess.stderr?.on("data", (d) => process.stderr.write(d));
  pythonProcess.on("error", (err) => console.error("Python sidecar error:", err));
  pythonProcess.on("exit", (code, signal) => {
    pythonProcess = null;
    if (code) {
      console.error(
        `Python sidecar exited with code ${code}. If the log above mentions ` +
          `binding on port ${API_PORT}, an orphaned backend from a previous ` +
          `run still owns it and will answer requests with a stale ` +
          `environment. Stop it, then restart: ` +
          `netstat -ano | findstr ${API_PORT}  ->  taskkill /PID <pid> /T /F`
      );
      // A packaged app has no console, so this message was invisible to users
      // exactly when it mattered most. Say it where it can be seen.
      if (!app.isQuitting) {
        dialog.showErrorBox(
          "Monocle backend failed to start",
          `The backend exited with code ${code}.\n\n` +
            `Another process may still be using port ${API_PORT}. If the ` +
            `problem persists, sign out and back in, or restart your PC, then ` +
            `launch Monocle again.`
        );
      }
    } else {
      console.log("Python sidecar exited:", code ?? signal);
    }
  });
}

function killPythonSidecar() {
  // We force-kill below, which surfaces as a non-zero exit. Mark the shutdown so
  // the exit handler does not mistake our own teardown for a startup failure.
  app.isQuitting = true;
  if (!pythonProcess) return;
  const proc = pythonProcess;
  pythonProcess = null;
  // On Windows, `python -m` spawns a child process; kill() only reaches the
  // parent and leaves the uvicorn listener holding API_PORT. Kill the tree.
  if (process.platform === "win32" && proc.pid) {
    try {
      execFileSync("taskkill", ["/PID", String(proc.pid), "/T", "/F"], {
        stdio: "ignore",
      });
      return;
    } catch {
      // fall through to the portable kill below
    }
  }
  proc.kill();
}

async function createWindow(ready) {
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

  // Show the themed frame straight away, but hold the renderer until the
  // sidecar is healthy. Library.tsx races its own 15s deadline on
  // getInstallEntries/listCategories; starting that clock against a
  // still-booting backend is what produced the errors on a cold start.
  if (ready) await ready;
  if (win.isDestroyed()) return;

  if (isDev) {
    win.loadURL("http://localhost:5173");
    win.webContents.openDevTools();
  } else {
    win.loadFile(path.join(__dirname, "../frontend/dist/index.html"));
  }
}

// Two copies of Monocle would fight over API_PORT: the second one's sidecar
// loses the bind, and the second window then drives the first one's backend.
// Focus the existing window instead.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    const [win] = BrowserWindow.getAllWindows();
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });
}

app.whenReady().then(() => {
  // Register a custom protocol so the renderer can load local images
  // (e.g. capsule.png) without hitting CSP/file:// restrictions.
  // Only files under configured install/offline folders are served (AC 8.6, 8.8).
  protocol.registerFileProtocol("local-file", (request, callback) => {
    const filePath = decodeURIComponent(
      request.url.replace(/^local-file:\/\//, "")
    );
    if (isAllowed(filePath)) {
      callback({ path: filePath });
    } else {
      callback({ error: -10 }); // ACCESS_DENIED
    }
  });

  // The sidecar may still be starting up. Without at least one successful
  // refresh, allowedRoots stays empty and every local-file:// image request is
  // denied for the rest of the session. Retry in the background so a slow
  // backend doesn't hold up the window.
  const primeAllowedRoots = async () => {
    for (let attempt = 0; attempt < 10; attempt++) {
      if (await refreshAllowedRoots()) return;
      await new Promise((r) => setTimeout(r, 500));
    }
  };

  spawnPythonSidecar();
  // Gate on the sidecar answering /health rather than guessing a fixed delay.
  // A cold boot can take far longer than the old 1200ms allowance, which is why
  // the first launch after a restart failed and the second always worked.
  const ready = markBackendStarting();
  createWindow(ready);
  primeAllowedRoots();
});

app.on("window-all-closed", () => {
  killPythonSidecar();
  if (process.platform !== "darwin") app.quit();
});

app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    spawnPythonSidecar();
    createWindow(markBackendStarting());
  }
});

app.on("before-quit", killPythonSidecar);

// Also kill on SIGINT/SIGTERM so Ctrl+C in the dev terminal cleans up properly
process.on("SIGINT", () => {
  killPythonSidecar();
  app.quit();
});
process.on("SIGTERM", () => {
  killPythonSidecar();
  app.quit();
});

// Renderer can request a clean exit
ipcMain.handle("monocle:quitApp", () => {
  killPythonSidecar();
  app.quit();
});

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
  const folder = await fetchApi("POST", "/offline/folders", { path: folderPath });
  await refreshAllowedRoots();
  return folder;
});

ipcMain.handle("monocle:removeOfflineFolder", async (_, folderId) => {
  const result = await fetchApi("DELETE", `/offline/folders/${encodeURIComponent(folderId)}`);
  await refreshAllowedRoots();
  return result;
});

ipcMain.handle("monocle:scanOfflineGames", async () => {
  return fetchApi("POST", "/offline/scan");
});

ipcMain.handle("monocle:getOfflineGames", async () => {
  return fetchApi("GET", "/offline/games");
});

ipcMain.handle("monocle:openFolderInExplorer", async (_, folderPath) => {
  const result = await shell.openPath(folderPath);
  if (result) throw new Error(result);
});

// ---------------------------------------------------------------------------
// Install Folders
// ---------------------------------------------------------------------------

ipcMain.handle("monocle:getInstallFolders", async () => {
  return fetchApi("GET", "/install/folders");
});

ipcMain.handle("monocle:addInstallFolder", async () => {
  const result = await dialog.showOpenDialog({ properties: ["openDirectory"] });
  if (result.canceled || !result.filePaths.length) return null;
  const folder = await fetchApi("POST", "/install/folders", { path: result.filePaths[0] });
  await refreshAllowedRoots();
  return folder;
});

ipcMain.handle("monocle:removeInstallFolder", async (_, id) => {
  const result = await fetchApi("DELETE", `/install/folders/${id}`);
  await refreshAllowedRoots();
  return result;
});

ipcMain.handle("monocle:scanInstallFolders", async () => {
  const result = await fetchApi("POST", "/install/scan", undefined, 600000);
  await refreshAllowedRoots();
  return result;
});

ipcMain.handle("monocle:getInstallEntries", async () => {
  return fetchApi("GET", "/install/entries");
});

ipcMain.handle("monocle:fetchInstallArtwork", async (_, overwrite) => {
  return fetchApi("POST", "/install/artwork/fetch", { overwrite }, 600000);
});

ipcMain.handle("monocle:getInstallArtworkProgress", async () => {
  return fetchApi("GET", "/install/artwork/progress");
});

// ---------------------------------------------------------------------------
// Categories
// ---------------------------------------------------------------------------

ipcMain.handle("monocle:listCategories", async () => {
  return fetchApi("GET", "/categories");
});

ipcMain.handle("monocle:createCategory", async (_, name) => {
  return fetchApi("POST", "/categories", { name });
});

ipcMain.handle("monocle:renameCategory", async (_, id, name) => {
  return fetchApi("PUT", `/categories/${encodeURIComponent(id)}`, { name });
});

ipcMain.handle("monocle:deleteCategory", async (_, id) => {
  return fetchApi("DELETE", `/categories/${encodeURIComponent(id)}`);
});

ipcMain.handle("monocle:listMemberships", async () => {
  return fetchApi("GET", "/categories/memberships");
});

ipcMain.handle("monocle:assignGame", async (_, id, source, key) => {
  return fetchApi("POST", `/categories/${encodeURIComponent(id)}/games`, { game_source: source, source_key: key });
});

ipcMain.handle("monocle:unassignGame", async (_, id, source, key) => {
  return fetchApi("DELETE", `/categories/${encodeURIComponent(id)}/games`, { game_source: source, source_key: key });
});

ipcMain.handle("monocle:purgeOrphans", async () => {
  return fetchApi("POST", "/categories/purge");
});

// ---------------------------------------------------------------------------
// Marketplace Sites
// ---------------------------------------------------------------------------

ipcMain.handle("monocle:getMarketplaceSites", async () => {
  return fetchApi("GET", "/marketplace/sites");
});

ipcMain.handle("monocle:getSiteCacheEntries", async (_, siteId, page, pageSize) => {
  let qs = `page=${page || 1}`;
  if (pageSize) qs += `&page_size=${pageSize}`;
  return fetchApi("GET", `/marketplace/sites/${encodeURIComponent(siteId)}/entries?${qs}`);
});

ipcMain.handle("monocle:crawlSite", async (_, siteId) => {
  return fetchApi("POST", `/marketplace/sites/${encodeURIComponent(siteId)}/crawl`, undefined, 600000);
});

ipcMain.handle("monocle:clearAndCrawlSite", async (_, siteId) => {
  return fetchApi("POST", `/marketplace/sites/${encodeURIComponent(siteId)}/crawl/full`, undefined, 600000);
});

ipcMain.handle("monocle:getCrawlProgress", async (_, siteId) => {
  return fetchApi("GET", `/marketplace/sites/${encodeURIComponent(siteId)}/crawl/progress`);
});
