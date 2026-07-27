import { useEffect, useState } from "react";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface LibraryGame {
  id: number;
  title: string;
  platform_id: string;
  platform_game_id: string;
  installed_path?: string | null;
  metadata_json?: string | null;
}

interface OfflineGame {
  id: number;
  title: string;
  path: string;
  has_capsule: number;
}

interface OfflineFolder {
  id: number;
  path: string;
  added_at: string;
}

// Unified shape for the combined grid
interface UnifiedEntry {
  key: string;
  title: string;
  kind: "launcher" | "offline";
  launcher?: LibraryGame;
  offline?: OfflineGame;
}

interface MonocleApi {
  getLibrary: () => Promise<LibraryGame[]>;
  launchGame: (p: string, id: string) => Promise<void>;
  installGame: (p: string, id: string) => Promise<void>;
  syncPlatform: (p: string) => Promise<void>;
  getLinkedAccounts: () => Promise<{ platform_id: string }[]>;
  getOfflineFolders: () => Promise<OfflineFolder[]>;
  addOfflineFolder: () => Promise<OfflineFolder | null>;
  removeOfflineFolder: (id: number) => Promise<void>;
  scanOfflineGames: () => Promise<{ scanned: number }>;
  getOfflineGames: () => Promise<OfflineGame[]>;
  openFolderInExplorer: (path: string) => Promise<void>;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function capsuleUrl(gamePath: string): string {
  return `local-file://${gamePath.replace(/\\/g, "/")}/capsule.png`;
}

function platformLabel(platform_id: string): string {
  const labels: Record<string, string> = {
    steam: "Steam",
    epic: "Epic",
    gog: "GOG",
    origin: "Origin",
    uplay: "Ubisoft",
  };
  return labels[platform_id] ?? platform_id.toUpperCase();
}

// ---------------------------------------------------------------------------
// Placeholder art
// ---------------------------------------------------------------------------

function PlaceholderArt({ title }: { title: string }) {
  return (
    <div style={{
      width: "100%", height: "100%",
      display: "flex", flexDirection: "column",
      alignItems: "center", justifyContent: "center", gap: "0.4rem",
      background: "linear-gradient(135deg, #1a1a2e 0%, #16213e 100%)",
      color: "rgba(255,255,255,0.25)", fontSize: "0.75rem",
      padding: "0.5rem", boxSizing: "border-box", textAlign: "center",
    }}>
      <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
        <rect x="3" y="3" width="18" height="18" rx="2" />
        <circle cx="8.5" cy="8.5" r="1.5" />
        <polyline points="21 15 16 10 5 21" />
      </svg>
      <span style={{ wordBreak: "break-word", maxWidth: "90%" }}>{title}</span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Offline folder manager
// ---------------------------------------------------------------------------

function OfflineFolderManager({ api, onScanComplete }: { api: MonocleApi; onScanComplete: () => void }) {
  const [open, setOpen] = useState(false);
  const [folders, setFolders] = useState<OfflineFolder[]>([]);
  const [scanning, setScanning] = useState(false);
  const [adding, setAdding] = useState(false);

  const loadFolders = () => api.getOfflineFolders().then(setFolders).catch(() => { });

  useEffect(() => { if (open) loadFolders(); }, [open]);

  const handleAdd = async () => {
    setAdding(true);
    try {
      const folder = await api.addOfflineFolder();
      if (folder) { await api.scanOfflineGames(); loadFolders(); onScanComplete(); }
    } catch (e) { console.error("Add folder failed:", e); }
    setAdding(false);
  };

  const handleRemove = async (id: number) => {
    try { await api.removeOfflineFolder(id); loadFolders(); onScanComplete(); }
    catch (e) { console.error("Remove folder failed:", e); }
  };

  const handleScan = async () => {
    setScanning(true);
    try { await api.scanOfflineGames(); onScanComplete(); }
    catch (e) { console.error("Scan failed:", e); }
    setScanning(false);
  };

  return (
    <div style={{
      marginBottom: "1.25rem", borderRadius: 8,
      border: "1px solid rgba(255,255,255,0.08)",
      background: "rgba(255,255,255,0.03)", overflow: "hidden",
    }}>
      <button
        onClick={() => setOpen(o => !o)}
        style={{
          width: "100%", display: "flex", alignItems: "center",
          justifyContent: "space-between", padding: "0.65rem 1rem",
          background: "transparent", border: "none", cursor: "pointer",
          color: "var(--text-cream, #f5f0e8)", fontSize: "0.85rem", fontWeight: 600,
        }}
      >
        <span>📁 Manage Offline Folders</span>
        <span style={{ transition: "transform 0.2s", transform: open ? "rotate(90deg)" : "rotate(0deg)" }}>▶</span>
      </button>

      {open && (
        <div style={{ padding: "0 1rem 1rem" }}>
          <p style={{ margin: "0 0 0.5rem", fontSize: "0.78rem", color: "rgba(255,255,255,0.4)", lineHeight: 1.4 }}>
            Each sub-folder of a scan root becomes a game. Drop a <code>.monocle-ignore</code> file
            in a root folder to skip specific sub-folders — one name or glob pattern per line
            (e.g. <code>_CommonRedist</code>, <code>__*</code>).
          </p>
          <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem" }}>
            <button onClick={handleAdd} disabled={adding} className="primary">
              {adding ? "Selecting…" : "+ Add Folder"}
            </button>
            <button onClick={handleScan} disabled={scanning}>
              {scanning ? "Scanning…" : "Rescan All"}
            </button>
          </div>

          {folders.length === 0 ? (
            <p style={{ color: "rgba(255,255,255,0.35)", margin: 0, fontSize: "0.85rem" }}>
              No folders configured yet.
            </p>
          ) : (
            <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: "0.4rem" }}>
              {folders.map(f => (
                <li key={f.id} style={{
                  display: "flex", alignItems: "center", justifyContent: "space-between",
                  padding: "0.4rem 0.75rem", borderRadius: 6,
                  background: "rgba(255,255,255,0.05)", fontSize: "0.85rem", gap: "0.5rem",
                }}>
                  <span style={{
                    flex: 1, overflow: "hidden", textOverflow: "ellipsis",
                    whiteSpace: "nowrap", color: "var(--text-cream, #f5f0e8)", opacity: 0.8,
                  }} title={f.path}>{f.path}</span>
                  <button onClick={() => handleRemove(f.id)} style={{
                    padding: "0.2rem 0.6rem", fontSize: "0.8rem", flexShrink: 0,
                    background: "rgba(200,80,60,0.2)", border: "1px solid rgba(200,80,60,0.4)",
                    color: "#e88", borderRadius: 4, cursor: "pointer",
                  }}>Remove</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export default function Library() {
  const [games, setGames] = useState<LibraryGame[]>([]);
  const [offlineGames, setOfflineGames] = useState<OfflineGame[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [syncing, setSyncing] = useState(false);

  const api = (window as Window & { monocleApi?: MonocleApi }).monocleApi;

  const loadLibrary = () => {
    if (!api) { setLoading(false); return; }
    setLoading(true);
    Promise.all([
      api.getLibrary().catch(() => [] as LibraryGame[]),
      api.getOfflineGames().catch(() => [] as OfflineGame[]),
    ]).then(([lib, offline]) => {
      setGames(lib);
      setOfflineGames(offline);
      setLoading(false);
    });
  };

  useEffect(() => { loadLibrary(); }, []);

  const refreshLibrary = async () => {
    if (!api?.syncPlatform || !api?.getLinkedAccounts) return;
    setSyncing(true);
    try {
      const accounts = await api.getLinkedAccounts();
      await Promise.all(
        accounts.map(a =>
          api.syncPlatform(a.platform_id).catch(err =>
            console.error(`Sync failed for ${a.platform_id}:`, err)
          )
        )
      );
      loadLibrary();
    } catch (e) { console.error(e); }
    setSyncing(false);
  };

  // Build unified sorted list
  const allEntries: UnifiedEntry[] = [
    ...games.map(g => ({ key: `launcher-${g.id}`, title: g.title, kind: "launcher" as const, launcher: g })),
    ...offlineGames.map(g => ({ key: `offline-${g.id}`, title: g.title, kind: "offline" as const, offline: g })),
  ]
    .filter(e => e.title.toLowerCase().includes(search.toLowerCase()))
    .sort((a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base" }));

  return (
    <div>
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "1rem" }}>
        <h1>Library</h1>
        <div style={{ display: "flex", gap: "1rem" }}>
          <input
            type="text"
            placeholder="Search library…"
            value={search}
            onChange={e => setSearch(e.target.value)}
            style={{ padding: "0.5rem", borderRadius: 4, width: 200 }}
          />
          <button onClick={refreshLibrary} disabled={syncing}>
            {syncing ? "Syncing…" : "Refresh Library"}
          </button>
        </div>
      </div>

      {/* Offline folder manager — always visible */}
      {api && <OfflineFolderManager api={api} onScanComplete={loadLibrary} />}

      {loading ? <p>Loading…</p> : (
        allEntries.length === 0 ? (
          <p style={{ color: "rgba(255,255,255,0.4)" }}>
            {(games.length + offlineGames.length) === 0
              ? "Your game library will appear here."
              : "No games match your search."}
          </p>
        ) : (
          <ul style={{
            listStyle: "none", padding: 0, margin: 0,
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))",
            gap: "1rem",
          }}>
            {allEntries.map(entry => (
              <li key={entry.key} className="card" style={{ padding: 0, overflow: "hidden", display: "flex", flexDirection: "column" }}>
                {entry.kind === "launcher"
                  ? <LauncherCard game={entry.launcher!} api={api} />
                  : <OfflineCard game={entry.offline!} api={api} />}
              </li>
            ))}
          </ul>
        )
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Card sub-components
// ---------------------------------------------------------------------------

function Badge({ label, color }: { label: string; color: string }) {
  return (
    <span style={{
      position: "absolute", top: 8, right: 8,
      background: color, padding: "2px 8px",
      borderRadius: 4, fontSize: "0.72rem", fontWeight: "bold",
      backdropFilter: "blur(4px)", letterSpacing: "0.03em",
    }}>{label}</span>
  );
}

function CardBody({ children }: { children: React.ReactNode }) {
  return (
    <div style={{ padding: "1rem", flex: 1, display: "flex", flexDirection: "column", gap: "0.5rem" }}>
      {children}
    </div>
  );
}

function LauncherCard({ game: g, api }: { game: LibraryGame; api: MonocleApi | undefined }) {
  const metadata = g.metadata_json ? JSON.parse(g.metadata_json) : {};
  const thumbUrl = metadata.thumbnail_url || (
    g.platform_id === "steam"
      ? `https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/${g.platform_game_id}/header.jpg`
      : null
  );

  return (
    <>
      <div style={{ position: "relative", aspectRatio: "16/9", background: "#000" }}>
        {thumbUrl
          ? <img src={thumbUrl} alt={g.title} style={{ width: "100%", height: "100%", objectFit: "cover" }}
            onError={e => (e.currentTarget.style.display = "none")} />
          : <PlaceholderArt title={g.title} />}
        {g.installed_path
          ? <Badge label="INSTALLED" color="var(--accent-brass, #c9a84c)" />
          : <Badge label={platformLabel(g.platform_id)} color="rgba(60,60,80,0.85)" />}
      </div>
      <CardBody>
        <h3 style={{ margin: 0, fontSize: "1rem", color: "var(--text-cream)" }}>{g.title}</h3>
        <div style={{ marginTop: "auto", display: "flex", gap: "0.5rem" }}>
          {api?.launchGame && g.installed_path && (
            <button className="primary" style={{ flex: 1 }}
              onClick={() => api.launchGame(g.platform_id, g.platform_game_id)}>Play</button>
          )}
          {api?.installGame && !g.installed_path && (
            <button style={{ flex: 1 }}
              onClick={() => api.installGame(g.platform_id, g.platform_game_id)}>Install</button>
          )}
        </div>
      </CardBody>
    </>
  );
}

function OfflineCard({ game: g, api }: { game: OfflineGame; api: MonocleApi | undefined }) {
  const [imgFailed, setImgFailed] = useState(false);
  const showImage = g.has_capsule && !imgFailed;

  return (
    <>
      <div style={{ position: "relative", aspectRatio: "16/9", background: "#000" }}>
        {showImage
          ? <img src={capsuleUrl(g.path)} alt={g.title}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
            onError={() => setImgFailed(true)} />
          : <PlaceholderArt title={g.title} />}
        <Badge label="OFFLINE" color="rgba(60,70,60,0.85)" />
      </div>
      <CardBody>
        <h3 style={{ margin: 0, fontSize: "1rem", color: "var(--text-cream)" }} title={g.path}>{g.title}</h3>
        <div style={{ marginTop: "auto" }}>
          <button className="primary" style={{ width: "100%" }}
            onClick={() => api?.openFolderInExplorer(g.path)}>
            📂 Open Folder
          </button>
        </div>
      </CardBody>
    </>
  );
}
