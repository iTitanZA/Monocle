const { app, BrowserWindow, ipcMain, shell } = require("electron");
const path = require("path");
const { spawn } = require("child_process");
const { createAuthServer } = require("./auth-server");
const { openOAuthWindow } = require("./oauth-window");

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

ipcMain.handle("monocle:launchGame", async (_, platform, gameId) => {
  return fetchApi("POST", `/launch/${encodeURIComponent(platform)}/${encodeURIComponent(gameId)}`);
});

ipcMain.handle("monocle:installGame", async (_, platform, gameId) => {
  return fetchApi("POST", `/install/${encodeURIComponent(platform)}/${encodeURIComponent(gameId)}`);
});

ipcMain.handle("monocle:linkSteam", async () => {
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
        resolve(account);
      } catch (e) {
        reject(e);
      }
    };
    createAuthServer(onCallback)
      .then((server) => {
        authServer = server;
        shell.openExternal("http://127.0.0.1:38475/auth/steam");
      })
      .catch(reject);
  });
});

ipcMain.handle("monocle:getLinkedAccounts", async () => {
  return fetchApi("GET", "/accounts/linked");
});

ipcMain.handle("monocle:getSyncStatus", async () => {
  return fetchApi("GET", "/sync/status");
});

ipcMain.handle("monocle:linkEpic", async () => {
  const clientId = process.env.EPIC_CLIENT_ID || "xyza7891muomRmynIIHaJB9COBKkwj6n";
  const redirectUri = "http://localhost:38475/auth/epic/callback";
  const url = `https://www.epicgames.com/id/login?redirectUri=${encodeURIComponent(redirectUri)}&client_id=${clientId}&response_type=code`;
  const regex = /^http:\/\/localhost:38475\/auth\/epic\/callback/;
  try {
    const { code } = await openOAuthWindow({
      url,
      redirectRegex: regex,
      title: "Epic Games Sign In",
    });
    await fetchApi("POST", "/accounts/link", {
      platform_id: "epic",
      user_id: "epic_" + (code || "").slice(0, 20),
      username: "Epic User",
      credentials: JSON.stringify({ code }),
    });
    return { ok: true };
  } catch (e) {
    throw new Error(e.message || "Epic login failed");
  }
});

ipcMain.handle("monocle:linkGog", async () => {
  const clientId = process.env.GOG_CLIENT_ID || "";
  const redirectUri = "http://localhost:38475/auth/gog/callback";
  const url = `https://login.gog.com/oauth/authorize?client_id=${clientId}&redirect_uri=${encodeURIComponent(redirectUri)}&response_type=code&layout=client2`;
  const regex = /^http:\/\/localhost:38475\/auth\/gog\/callback/;
  if (!clientId) {
    throw new Error("GOG_CLIENT_ID not configured");
  }
  const { code } = await openOAuthWindow({
    url,
    redirectRegex: regex,
    title: "GOG Sign In",
  });
  await fetchApi("POST", "/accounts/link", {
    platform_id: "gog",
    user_id: "gog_" + (code || "").slice(0, 20),
    username: "GOG User",
    credentials: JSON.stringify({ code }),
  });
  return { ok: true };
});

ipcMain.handle("monocle:syncPlatform", async (_, platform) => {
  return fetchApi("POST", `/sync/${encodeURIComponent(platform)}`);
});

ipcMain.handle("monocle:getDeals", async (_, storeIds) => {
  const qs = storeIds && storeIds.length ? `?store_ids=${encodeURIComponent(storeIds.join(","))}` : "";
  return fetchApi("GET", `/marketplace/deals${qs}`);
});

ipcMain.handle("monocle:getStores", async () => {
  return fetchApi("GET", "/marketplace/stores");
});

ipcMain.handle("monocle:openExternal", async (_, url) => {
  shell.openExternal(url);
});
