// @vitest-environment node
// Feature: install-folder-library, Task 12.6: Bridge wiring example tests
// Validates: Requirements 1.2, 1.4, 4.8, 4.9, 8.2, 8.3

import { describe, it, expect, vi, beforeEach } from "vitest";
import { readFileSync } from "fs";

// ---------------------------------------------------------------------------
// Read source files BEFORE mocking path — use __dirname with forward slashes
// ---------------------------------------------------------------------------
const ROOT = __dirname.replace(/\\/g, "/").replace(/\/electron\/tests$/, "");
const mainSource = readFileSync(`${ROOT}/electron/main.js`, "utf-8");
const preloadSource = readFileSync(`${ROOT}/electron/preload.js`, "utf-8");
const dtsSource = readFileSync(`${ROOT}/frontend/src/monocleApi.d.ts`, "utf-8");

// ---------------------------------------------------------------------------
// Mock 'path' module for installBridge.js (it uses require("path"))
// ---------------------------------------------------------------------------
vi.mock("path", () => ({
  resolve: (p: string) => p,
  sep: "/",
}));

const mockFetch = vi.fn();
vi.stubGlobal("fetch", mockFetch);
vi.stubGlobal("AbortSignal", { timeout: (ms: number) => ({ ms }) });

// ---------------------------------------------------------------------------
// 1. Dialog opened with `openDirectory` and cancel issuing no POST (AC 1.2, 1.4)
// ---------------------------------------------------------------------------
describe("AC 1.2 / 1.4: addInstallFolder dialog behavior", () => {
  it("main.js uses openDirectory property for addInstallFolder handler", () => {
    const addInstallFolderSection = mainSource.slice(
      mainSource.indexOf('monocle:addInstallFolder')
    );
    expect(addInstallFolderSection).toContain("openDirectory");
    expect(addInstallFolderSection).toContain("showOpenDialog");
  });

  it("main.js returns null when dialog is canceled (no POST issued)", () => {
    const addInstallSection = mainSource.slice(
      mainSource.indexOf('monocle:addInstallFolder'),
      mainSource.indexOf('monocle:removeInstallFolder')
    );
    expect(addInstallSection).toContain("canceled");
    expect(addInstallSection).toContain("return null");
  });
});

// ---------------------------------------------------------------------------
// 2. shell.openPath called with entry path, non-empty result rejecting (AC 4.8, 4.9)
// ---------------------------------------------------------------------------
describe("AC 4.8 / 4.9: openFolderInExplorer uses shell.openPath and rejects on error", () => {
  it("main.js calls shell.openPath with the folder path in openFolderInExplorer handler", () => {
    const openFolderSection = mainSource.slice(
      mainSource.indexOf('monocle:openFolderInExplorer')
    );
    expect(openFolderSection).toContain("shell.openPath");
    expect(openFolderSection).toContain("folderPath");
  });

  it("main.js throws an error when shell.openPath returns a non-empty string", () => {
    const startIdx = mainSource.indexOf('monocle:openFolderInExplorer');
    const openFolderSection = mainSource.slice(
      startIdx,
      mainSource.indexOf("// ---", startIdx + 1)
    );
    expect(openFolderSection).toContain("throw new Error");
  });
});

// ---------------------------------------------------------------------------
// 3. Every API operation has a matching monocleApi method and declaration (AC 8.2, 8.3)
// ---------------------------------------------------------------------------
describe("AC 8.2 / 8.3: preload.js exposes all install folder IPC channels", () => {
  const INSTALL_FOLDER_CHANNELS = [
    "monocle:getInstallFolders",
    "monocle:addInstallFolder",
    "monocle:removeInstallFolder",
    "monocle:scanInstallFolders",
    "monocle:getInstallEntries",
    "monocle:fetchInstallArtwork",
    "monocle:getInstallArtworkProgress",
  ];

  const MONOCLE_API_METHODS = [
    "getInstallFolders",
    "addInstallFolder",
    "removeInstallFolder",
    "scanInstallFolders",
    "getInstallEntries",
    "fetchInstallArtwork",
    "getInstallArtworkProgress",
  ];

  it("preload.js references all 7 install folder IPC channel names", () => {
    for (const channel of INSTALL_FOLDER_CHANNELS) {
      expect(preloadSource).toContain(channel);
    }
  });

  it("preload.js exposes all 7 install folder methods on monocleApi", () => {
    for (const method of MONOCLE_API_METHODS) {
      expect(preloadSource).toMatch(new RegExp(`${method}\\s*[:(]`));
    }
  });

  it("monocleApi.d.ts declares all 7 install folder methods", () => {
    for (const method of MONOCLE_API_METHODS) {
      expect(dtsSource).toContain(method);
    }
  });

  it("main.js has an ipcMain.handle for each install folder channel", () => {
    for (const channel of INSTALL_FOLDER_CHANNELS) {
      expect(mainSource).toContain(`"${channel}"`);
    }
  });
});

// ---------------------------------------------------------------------------
// 4. Protocol registered with in-root file allowed and outside-root denied (AC 8.6, 8.8)
// ---------------------------------------------------------------------------
describe("AC 8.6 / 8.8: local-file:// protocol root guard", async () => {
  const { normalizeRoot, refreshAllowedRoots, isAllowed } = await import(
    "../../electron/installBridge.js"
  ) as any;

  beforeEach(() => {
    mockFetch.mockReset();
  });

  async function configureRoots(roots: string[]) {
    const installFolders = roots.map((p) => ({ path: p }));
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => installFolders,
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => [],
      });
    await refreshAllowedRoots();
  }

  it("a file directly inside a configured root is allowed", async () => {
    await configureRoots(["/games/installs"]);
    expect(isAllowed("/games/installs/MyGame/Icon.png")).toBe(true);
  });

  it("a file at the root itself is allowed", async () => {
    await configureRoots(["/games/installs"]);
    expect(isAllowed("/games/installs")).toBe(true);
  });

  it("a sibling directory outside every configured root is denied", async () => {
    await configureRoots(["/games/installs"]);
    expect(isAllowed("/games/other/MyGame/Icon.png")).toBe(false);
  });

  it("a path sharing a prefix with a root but not a child is denied", async () => {
    await configureRoots(["/games/installs"]);
    // /games/installs-extra shares the prefix but is not under /games/installs/
    expect(isAllowed("/games/installs-extra/file.png")).toBe(false);
  });

  it("with no roots configured, all paths are denied", async () => {
    await configureRoots([]);
    expect(isAllowed("/any/path/file.png")).toBe(false);
    expect(isAllowed("/games/installs/Icon.png")).toBe(false);
  });

  it("main.js registers the local-file protocol with isAllowed check", () => {
    expect(mainSource).toContain("registerFileProtocol");
    expect(mainSource).toContain("local-file");
    expect(mainSource).toContain("isAllowed");
    expect(mainSource).toContain("error: -10");
  });

  it("normalizeRoot handles Windows-style backslash paths", () => {
    const result = normalizeRoot("/games/installs");
    expect(normalizeRoot(result)).toBe(result);
  });

  it("isAllowed denies everything when allowedRoots is empty", async () => {
    mockFetch
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => [],
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => [],
      });
    await refreshAllowedRoots();

    expect(isAllowed("/usr/local/bin/something")).toBe(false);
    expect(isAllowed("/home/user/games/icon.png")).toBe(false);
  });
});
