import { useEffect, useRef, useState } from "react";
import type { InstallFolder, FetchReport, ArtworkProgress, Category, MarketplaceSite, CrawlProgress } from "../monocleApi";

// ---------------------------------------------------------------------------
// Marketplace Sites Section
// ---------------------------------------------------------------------------

function MarketplaceSitesSection() {
  const [sites, setSites] = useState<MarketplaceSite[]>([]);
  const [crawlingStatus, setCrawlingStatus] = useState<Record<string, CrawlProgress | null>>({});
  const [errors, setErrors] = useState<Record<string, string | null>>({});
  const pollIntervals = useRef<Record<string, ReturnType<typeof setInterval>>>({});

  const loadSites = async () => {
    try {
      const result = await window.monocleApi?.getMarketplaceSites();
      if (result) setSites(result);
    } catch {
      // silently fail on load
    }
  };

  useEffect(() => {
    loadSites();
    return () => {
      for (const id of Object.keys(pollIntervals.current)) {
        clearInterval(pollIntervals.current[id]);
      }
    };
  }, []);

  const stopPolling = (siteId: string) => {
    if (pollIntervals.current[siteId]) {
      clearInterval(pollIntervals.current[siteId]);
      delete pollIntervals.current[siteId];
    }
  };

  const handleCrawl = async (siteId: string, displayName: string, full: boolean) => {
    setErrors((prev) => ({ ...prev, [siteId]: null }));
    setCrawlingStatus((prev) => ({
      ...prev,
      [siteId]: { running: true, site_id: siteId, pages_fetched: 0, entries_added: 0, current_page: 0 },
    }));

    try {
      // Fire the crawl — backend starts a thread and returns immediately
      if (full) {
        await window.monocleApi?.clearAndCrawlSite(siteId);
      } else {
        await window.monocleApi?.crawlSite(siteId);
      }

      // Small delay to let the background thread start and acquire the lock
      await new Promise(r => setTimeout(r, 500));

      // Poll until the crawl finishes
      let finalProgress: CrawlProgress | null = null as CrawlProgress | null;
      await new Promise<void>((resolve) => {
        const interval = setInterval(async () => {
          try {
            const progress = await window.monocleApi?.getCrawlProgress(siteId);
            if (progress) {
              setCrawlingStatus((prev) => ({ ...prev, [siteId]: progress }));
              if (!progress.running) {
                finalProgress = progress;
                clearInterval(interval);
                delete pollIntervals.current[siteId];
                resolve();
              }
            }
          } catch {
            // ignore polling errors, keep trying
          }
        }, 2000);
        pollIntervals.current[siteId] = interval;
      });

      // Crawl finished — reload sites to get updated last_synced_at
      setCrawlingStatus((prev) => ({ ...prev, [siteId]: null }));
      const oldSyncedAt = sites.find(s => s.site_id === siteId)?.last_synced_at;
      await loadSites();

      // If no entries were added and last_synced_at didn't change, report an issue
      if (finalProgress && finalProgress.entries_added === 0 && finalProgress.pages_fetched === 0) {
        const updatedSites = await window.monocleApi?.getMarketplaceSites();
        const updatedSite = updatedSites?.find(s => s.site_id === siteId);
        if (!updatedSite?.last_synced_at || updatedSite.last_synced_at === oldSyncedAt) {
          setErrors((prev) => ({
            ...prev,
            [siteId]: `${displayName}: Crawl failed — could not fetch pages from site`,
          }));
        }
      }
    } catch (e: unknown) {
      stopPolling(siteId);
      setCrawlingStatus((prev) => ({ ...prev, [siteId]: null }));
      setErrors((prev) => ({
        ...prev,
        [siteId]: `${displayName}: ${e instanceof Error ? e.message : String(e)}`,
      }));
    }
  };

  const isCrawling = (siteId: string) => {
    return crawlingStatus[siteId]?.running === true;
  };

  return (
    <>
      <h2>Marketplace Sites</h2>
      {sites.length === 0 ? (
        <p>No marketplace sites configured</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0 }}>
          {sites.map((site) => (
            <li
              key={site.site_id}
              style={{
                display: "flex",
                flexDirection: "column",
                marginBottom: "0.75rem",
                padding: "0.75rem",
                background: "var(--surface-steel)",
                borderRadius: 4,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div>
                  <strong>{site.display_name}</strong>
                  <span style={{ marginLeft: "1rem", fontSize: "0.85rem", color: "rgba(255,255,255,0.6)" }}>
                    Last Fetched:{" "}
                    {site.last_synced_at
                      ? new Date(site.last_synced_at).toLocaleString()
                      : "Never"}
                  </span>
                </div>
                <div style={{ display: "flex", gap: "0.5rem" }}>
                  <button
                    onClick={() => handleCrawl(site.site_id, site.display_name, false)}
                    disabled={isCrawling(site.site_id)}
                  >
                    Fetch New Games
                  </button>
                  <button
                    onClick={() => handleCrawl(site.site_id, site.display_name, true)}
                    disabled={isCrawling(site.site_id)}
                  >
                    Clear Cache &amp; Re-fetch
                  </button>
                </div>
              </div>
              {isCrawling(site.site_id) && crawlingStatus[site.site_id] && (
                <p style={{ fontSize: "0.85rem", color: "rgba(255,255,255,0.6)", marginTop: "0.5rem" }}>
                  Pages processed: {crawlingStatus[site.site_id]!.pages_fetched}
                </p>
              )}
              {errors[site.site_id] && (
                <p style={{ color: "#e74c3c", marginTop: "0.5rem" }}>
                  {errors[site.site_id]}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Category Manager Section
// ---------------------------------------------------------------------------

function CategoryManagerSection() {
  const [categories, setCategories] = useState<Category[]>([]);
  const [newName, setNewName] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [createSuccess, setCreateSuccess] = useState<string | null>(null);
  const [renamingId, setRenamingId] = useState<number | null>(null);
  const [renameInputs, setRenameInputs] = useState<Record<number, string>>({});
  const [renameErrors, setRenameErrors] = useState<Record<number, string>>({});
  const [deletePrompt, setDeletePrompt] = useState<{ id: number; name: string; count: number } | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [orphanCount, setOrphanCount] = useState<number>(0);
  const [purging, setPurging] = useState(false);
  const [showPurgeConfirm, setShowPurgeConfirm] = useState(false);
  const [purgeError, setPurgeError] = useState<string | null>(null);

  const loadCategories = async () => {
    try {
      const result = await window.monocleApi?.listCategories();
      if (result) setCategories(result);
    } catch {
      // silently fail on load
    }
  };

  const computeOrphanCount = async () => {
    try {
      const [memberships, library, offlineGames, installEntries] = await Promise.all([
        window.monocleApi?.listMemberships(),
        window.monocleApi?.getLibrary(),
        window.monocleApi?.getOfflineGames(),
        window.monocleApi?.getInstallEntries(),
      ]);
      if (!memberships) { setOrphanCount(0); return; }
      const activeRefs = new Set<string>();
      if (library) {
        for (const g of library) {
          activeRefs.add(`launcher:${g.platform_id}:${g.platform_game_id}`);
        }
      }
      if (offlineGames) {
        for (const g of offlineGames) {
          activeRefs.add(`offline:${g.path.toLowerCase()}`);
        }
      }
      if (installEntries) {
        for (const e of installEntries) {
          activeRefs.add(`install:${e.path_key}`);
        }
      }
      let orphans = 0;
      for (const m of memberships) {
        const key =
          m.game_source === "launcher"
            ? `launcher:${m.source_key}`
            : `${m.game_source}:${m.source_key.toLowerCase()}`;
        if (!activeRefs.has(key)) orphans++;
      }
      setOrphanCount(orphans);
    } catch {
      // leave orphan count unchanged
    }
  };

  useEffect(() => {
    loadCategories();
    computeOrphanCount();
  }, []);

  const handleCreate = async () => {
    setCreateError(null);
    setCreateSuccess(null);
    try {
      const created = await window.monocleApi?.createCategory(newName);
      if (created) {
        setCategories((prev) => [...prev, created]);
        setRenameInputs((prev) => ({ ...prev, [created.id]: created.name }));
        setNewName("");
        setCreateSuccess(`Category "${created.name}" created`);
      }
    } catch (e: unknown) {
      setCreateError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleRename = async (id: number) => {
    const text = renameInputs[id] ?? "";
    setRenameErrors((prev) => ({ ...prev, [id]: "" }));
    try {
      const updated = await window.monocleApi?.renameCategory(id, text);
      if (updated) {
        setCategories((prev) =>
          prev.map((c) => (c.id === id ? { ...c, name: updated.name } : c))
        );
        setRenameInputs((prev) => ({ ...prev, [id]: updated.name }));
        setRenamingId(null);
      }
    } catch (e: unknown) {
      setRenameErrors((prev) => ({
        ...prev,
        [id]: e instanceof Error ? e.message : String(e),
      }));
    }
  };

  const handleDeleteConfirm = async () => {
    if (!deletePrompt) return;
    setDeleteError(null);
    try {
      await window.monocleApi?.deleteCategory(deletePrompt.id);
      setCategories((prev) => prev.filter((c) => c.id !== deletePrompt.id));
      setDeletePrompt(null);
    } catch (e: unknown) {
      setDeleteError(e instanceof Error ? e.message : String(e));
    }
  };

  const handlePurge = async () => {
    setShowPurgeConfirm(false);
    setPurging(true);
    setPurgeError(null);
    try {
      await window.monocleApi?.purgeOrphans();
      await computeOrphanCount();
    } catch (e: unknown) {
      setPurgeError(e instanceof Error ? e.message : String(e));
    } finally {
      setPurging(false);
    }
  };

  return (
    <>
      <h2>Category Manager</h2>
      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}>
        <input
          type="text"
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
          maxLength={64}
          placeholder="New category name"
          aria-label="Category name"
          style={{ flex: 1, padding: "0.4rem" }}
        />
        <button onClick={handleCreate}>Create</button>
      </div>
      {createError && <p style={{ color: "#e74c3c" }}>{createError}</p>}
      {createSuccess && <p style={{ color: "#2ecc71" }}>{createSuccess}</p>}

      {categories.length === 0 ? (
        <p>No categories</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0 }}>
          {categories.map((cat) => (
            <li
              key={cat.id}
              style={{
                display: "flex",
                flexDirection: "column",
                marginBottom: "0.5rem",
                padding: "0.5rem",
                background: "var(--surface-steel)",
                borderRadius: 4,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                {renamingId === cat.id ? (
                  <div style={{ display: "flex", gap: "0.5rem", flex: 1 }}>
                    <input
                      type="text"
                      value={renameInputs[cat.id] ?? cat.name}
                      onChange={(e) =>
                        setRenameInputs((prev) => ({ ...prev, [cat.id]: e.target.value }))
                      }
                      maxLength={64}
                      aria-label={`Rename ${cat.name}`}
                      style={{ flex: 1, padding: "0.3rem" }}
                    />
                    <button onClick={() => handleRename(cat.id)}>Save</button>
                    <button
                      onClick={() => {
                        setRenamingId(null);
                        setRenameInputs((prev) => ({ ...prev, [cat.id]: cat.name }));
                        setRenameErrors((prev) => ({ ...prev, [cat.id]: "" }));
                      }}
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <>
                    <span>
                      {cat.name} — {cat.membership_count} game
                      {cat.membership_count !== 1 ? "s" : ""}
                    </span>
                    <div style={{ display: "flex", gap: "0.5rem" }}>
                      <button
                        onClick={() => {
                          setRenamingId(cat.id);
                          setRenameInputs((prev) => ({ ...prev, [cat.id]: cat.name }));
                        }}
                        style={{ fontSize: "0.8rem", padding: "0.25rem 0.75rem" }}
                      >
                        Rename
                      </button>
                      <button
                        onClick={() =>
                          setDeletePrompt({
                            id: cat.id,
                            name: cat.name,
                            count: cat.membership_count,
                          })
                        }
                        style={{
                          background: "#a94442",
                          fontSize: "0.8rem",
                          padding: "0.25rem 0.75rem",
                        }}
                        aria-label={`Delete ${cat.name}`}
                      >
                        Delete
                      </button>
                    </div>
                  </>
                )}
              </div>
              {renameErrors[cat.id] && (
                <p style={{ color: "#e74c3c", margin: "0.25rem 0 0" }}>
                  {renameErrors[cat.id]}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}

      {/* Delete confirmation dialog */}
      {deletePrompt && (
        <div
          role="dialog"
          aria-label="Delete category confirmation"
          style={{
            position: "fixed",
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            background: "rgba(0,0,0,0.5)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 1000,
          }}
        >
          <div
            style={{
              background: "var(--surface-steel, #2a2a2a)",
              padding: "1.5rem",
              borderRadius: 8,
              maxWidth: 400,
              width: "90%",
            }}
          >
            <p>
              Delete category <strong>{deletePrompt.name}</strong>?
            </p>
            <p>
              This will remove {deletePrompt.count}{" "}
              {deletePrompt.count === 1 ? "membership" : "memberships"}.
            </p>
            {deleteError && <p style={{ color: "#e74c3c" }}>{deleteError}</p>}
            <div
              style={{
                display: "flex",
                gap: "0.5rem",
                justifyContent: "flex-end",
                marginTop: "1rem",
              }}
            >
              <button
                onClick={() => {
                  setDeletePrompt(null);
                  setDeleteError(null);
                }}
                aria-label="Dismiss"
              >
                Dismiss
              </button>
              <button
                onClick={handleDeleteConfirm}
                style={{ background: "#a94442" }}
                aria-label="Confirm"
              >
                Confirm
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Orphaned memberships */}
      <div
        style={{
          marginTop: "1.5rem",
          borderTop: "1px solid var(--surface-steel)",
          paddingTop: "1rem",
        }}
      >
        <h3>Orphaned Memberships</h3>
        <p>
          Orphaned memberships: <strong>{orphanCount}</strong>
        </p>
        {purgeError && <p style={{ color: "#e74c3c" }}>{purgeError}</p>}
        <button
          onClick={() => setShowPurgeConfirm(true)}
          disabled={orphanCount === 0 || purging}
        >
          {purging ? "Purging..." : "Purge Orphans"}
        </button>
        {showPurgeConfirm && (
          <div
            role="dialog"
            aria-label="Purge orphans confirmation"
            style={{
              marginTop: "0.75rem",
              padding: "0.75rem",
              background: "var(--surface-steel)",
              borderRadius: 4,
            }}
          >
            <p>
              This will permanently delete {orphanCount} orphaned{" "}
              {orphanCount === 1 ? "membership" : "memberships"}. Continue?
            </p>
            <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.5rem" }}>
              <button onClick={handlePurge}>Confirm</button>
              <button onClick={() => setShowPurgeConfirm(false)}>Dismiss</button>
            </div>
          </div>
        )}
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------
// Install Folders Section
// ---------------------------------------------------------------------------

function InstallFoldersSection() {
  const [folders, setFolders] = useState<InstallFolder[]>([]);
  const [addError, setAddError] = useState<string | null>(null);
  const [scanResult, setScanResult] = useState<{ scanned: number; skipped_folders: string[]; skipped_entries: string[]; unreadable_ignore_files: string[]; artwork_failures: string[]; error: string | null } | null>(null);
  const [scanning, setScanning] = useState(false);
  const [adding, setAdding] = useState(false);

  // Artwork fetch state
  const [overwrite, setOverwrite] = useState(false);
  const [fetchReport, setFetchReport] = useState<FetchReport | null>(null);
  const [fetching, setFetching] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [artworkProgress, setArtworkProgress] = useState<ArtworkProgress | null>(null);
  const progressInterval = useRef<ReturnType<typeof setInterval> | null>(null);

  const loadFolders = async () => {
    try {
      const result = await window.monocleApi?.getInstallFolders();
      if (result) setFolders(result);
    } catch {
      // silent
    }
  };

  useEffect(() => {
    loadFolders();
    return () => {
      if (progressInterval.current) clearInterval(progressInterval.current);
    };
  }, []);

  const handleAdd = async () => {
    setAdding(true);
    setAddError(null);
    try {
      const folder = await window.monocleApi?.addInstallFolder();
      if (folder) {
        setFolders((prev) => [...prev, folder]);
        // Trigger a scan after adding
        const result = await window.monocleApi?.scanInstallFolders();
        if (result) setScanResult(result);
      }
    } catch (e: unknown) {
      setAddError(e instanceof Error ? e.message : String(e));
    } finally {
      setAdding(false);
    }
  };

  const handleRemove = async (id: number) => {
    try {
      await window.monocleApi?.removeInstallFolder(id);
      setFolders((prev) => prev.filter((f) => f.id !== id));
    } catch (e: unknown) {
      setAddError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleScan = async () => {
    setScanning(true);
    setScanResult(null);
    try {
      const result = await window.monocleApi?.scanInstallFolders();
      if (result) setScanResult(result);
    } catch (e: unknown) {
      setAddError(e instanceof Error ? e.message : String(e));
    } finally {
      setScanning(false);
    }
  };

  const handleFetchArtwork = async () => {
    setFetching(true);
    setFetchError(null);
    setFetchReport(null);

    // Poll progress while fetching
    progressInterval.current = setInterval(async () => {
      try {
        const p = await window.monocleApi?.getInstallArtworkProgress();
        if (p) setArtworkProgress(p);
      } catch {
        // ignore polling errors
      }
    }, 1000);

    try {
      const report = await window.monocleApi?.fetchInstallArtwork(overwrite);
      if (report) setFetchReport(report);
    } catch (e: unknown) {
      setFetchError(e instanceof Error ? e.message : String(e));
    } finally {
      if (progressInterval.current) {
        clearInterval(progressInterval.current);
        progressInterval.current = null;
      }
      setFetching(false);
      setArtworkProgress(null);
    }
  };

  return (
    <>
      <h2>Install Folders</h2>
      {addError && <p style={{ color: "#e74c3c" }}>{addError}</p>}

      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}>
        <button onClick={handleAdd} disabled={adding} aria-label="Add install folder">
          {adding ? "Selecting…" : "Add Install Folder"}
        </button>
        <button onClick={handleScan} disabled={scanning}>
          {scanning ? "Scanning…" : "Rescan Folders"}
        </button>
      </div>

      {folders.length === 0 ? (
        <p>No install folders configured</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0 }}>
          {folders.map((f) => (
            <li
              key={f.id}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                marginBottom: "0.4rem",
                padding: "0.4rem 0.75rem",
                background: "var(--surface-steel)",
                borderRadius: 4,
              }}
            >
              <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {f.path}
              </span>
              <button
                onClick={() => handleRemove(f.id)}
                style={{ marginLeft: "0.5rem", fontSize: "0.8rem", padding: "0.2rem 0.6rem" }}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}

      {scanResult && (
        <p style={{ fontSize: "0.85rem", color: "rgba(255,255,255,0.6)" }}>
          Scan complete: {scanResult.scanned} entries found.
          {scanResult.error && <span style={{ color: "#e74c3c" }}> Error: {scanResult.error}</span>}
        </p>
      )}

      <h3 style={{ marginTop: "1.5rem" }}>Artwork</h3>
      <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", marginBottom: "0.75rem" }}>
        <input
          type="checkbox"
          checked={overwrite}
          onChange={(e) => setOverwrite(e.target.checked)}
          aria-label="Overwrite existing artwork"
        />
        Overwrite existing artwork
      </label>

      <button
        onClick={handleFetchArtwork}
        disabled={fetching}
        aria-label="Fetch missing artwork"
      >
        {fetching ? "Fetching…" : "Fetch Missing Artwork"}
      </button>

      {fetching && artworkProgress && (
        <p style={{ fontSize: "0.85rem", color: "rgba(255,255,255,0.6)", marginTop: "0.5rem" }}>
          Progress: {artworkProgress.completed} / {artworkProgress.total}
        </p>
      )}

      {fetchError && <p style={{ color: "#e74c3c", marginTop: "0.5rem" }}>{fetchError}</p>}

      {fetchReport && (
        <div style={{ marginTop: "1rem", fontSize: "0.9rem" }}>
          {fetchReport.total === 0 ? (
            <p>No entry required artwork</p>
          ) : (
            <>
              <p>Updated: {fetchReport.updated}</p>
              <p>Overwritten: {fetchReport.overwritten}</p>
              <p>Skipped: {fetchReport.skipped}</p>
              <p>Failed: {fetchReport.failed}</p>
              {fetchReport.entries
                .filter((e) => e.status === "failed")
                .map((e) => (
                  <p key={e.id} style={{ color: "#e88", margin: "0.2rem 0" }}>
                    {e.title}: {e.reason}
                  </p>
                ))}
            </>
          )}
        </div>
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Main Settings component
// ---------------------------------------------------------------------------

export default function Settings() {
  const [plugins, setPlugins] = useState<Array<{ platform: string; name: string }>>([]);
  const [linked, setLinked] = useState<Array<{ platform_id: string; username: string }>>([]);
  const [loading, setLoading] = useState(true);
  const [linking, setLinking] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncStatus, setSyncStatus] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [syncWarnings, setSyncWarnings] = useState<string[]>([]);

  const refresh = () => {
    const api = window.monocleApi;
    if (api?.discoverPlugins) {
      api.discoverPlugins().then((p) => setPlugins(p as { platform: string; name: string }[]));
    }
    if (api?.getLinkedAccounts) {
      api.getLinkedAccounts().then((a) =>
        setLinked((a as { platform_id: string; username: string }[]) || [])
      );
    }
    if (api?.getSyncStatus) {
      api.getSyncStatus().then(setSyncStatus);
    }
    setLoading(false);
    setError(null);
  };

  useEffect(() => {
    refresh();
  }, []);

  const handleLinkSteam = () => {
    const api = window.monocleApi;
    if (!api?.linkSteam) return;
    setLinking(true);
    setError(null);
    api
      .linkSteam()
      .then(() => {
        refresh();
        setLinking(false);
      })
      .catch((e: Error) => {
        setLinking(false);
        setError(e?.message || "Link failed");
      });
  };

  return (
    <div>
      <h1>Settings</h1>

      {/* Linked Accounts */}
      <h2>Linked Accounts</h2>
      {error && <p style={{ color: "#e74c3c" }}>{error}</p>}
      <ul style={{ listStyle: "none", padding: 0 }}>
        {linked.map((a) => (
          <li
            key={a.platform_id}
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: "0.5rem",
              padding: "0.5rem",
              background: "var(--surface-steel)",
              borderRadius: 4,
            }}
          >
            <span>
              {a.platform_id}: <strong>{a.username || a.platform_id}</strong>
            </span>
            <button
              onClick={() => {
                if (
                  !confirm(
                    `Unlink ${a.platform_id}? This will remove local credentials and library data.`
                  )
                )
                  return;
                window.monocleApi?.unlinkAccount(a.platform_id).then(refresh).catch(console.error);
              }}
              style={{ background: "#a94442", fontSize: "0.8rem", padding: "0.25rem 0.75rem" }}
            >
              Unlink
            </button>
          </li>
        ))}
      </ul>

      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "1rem" }}>
        {!linked.some((a) => a.platform_id === "steam") && (
          <button onClick={handleLinkSteam} disabled={linking}>
            {linking ? "Linking..." : "Link Steam"}
          </button>
        )}
        {!linked.some((a) => a.platform_id === "epic") && (
          <button
            onClick={() => {
              setError(null);
              window.monocleApi
                ?.linkEpic()
                .then(() => refresh())
                .catch((e: Error) => setError(e?.message || "Epic link failed"));
            }}
          >
            Link Epic
          </button>
        )}
        {!linked.some((a) => a.platform_id === "gog") && (
          <button
            onClick={() => {
              setError(null);
              window.monocleApi
                ?.linkGog()
                .then(() => refresh())
                .catch((e: Error) => setError(e?.message || "GOG link failed"));
            }}
          >
            Link GOG
          </button>
        )}
      </div>

      {linked.some((a) => a.platform_id === "steam") && (
        <>
          <button
            onClick={() => {
              setSyncing(true);
              setError(null);
              setSyncWarnings([]);
              window.monocleApi
                ?.syncPlatform("steam")
                .then((result) => {
                  // A sync can succeed at the HTTP level and still be partial --
                  // e.g. only the local install scan ran. Say so instead of
                  // looking like a clean sync that found nothing new.
                  setSyncWarnings(result?.warnings ?? []);
                  refresh();
                })
                .catch((e: Error) => setError(e?.message || "Sync failed"))
                .finally(() => setSyncing(false));
            }}
            disabled={syncing}
          >
            {syncing ? "Syncing..." : "Sync Steam Library"}
          </button>
          {syncStatus.steam && (
            <span style={{ marginLeft: "0.5rem", fontSize: "0.9em", color: "var(--text-cream)" }}>
              Last: {syncStatus.steam}
            </span>
          )}
          {syncWarnings.map((w, i) => (
            <div
              key={i}
              role="alert"
              style={{ marginTop: "0.5rem", color: "var(--warning, #E8A33D)", fontSize: "0.9em" }}
            >
              ⚠ {w}
            </div>
          ))}
        </>
      )}

      {/* Install Folders */}
      <hr style={{ margin: "2rem 0", borderColor: "rgba(255,255,255,0.1)" }} />
      <InstallFoldersSection />

      {/* Category Manager */}
      <hr style={{ margin: "2rem 0", borderColor: "rgba(255,255,255,0.1)" }} />
      <CategoryManagerSection />

      {/* Marketplace Sites */}
      <hr style={{ margin: "2rem 0", borderColor: "rgba(255,255,255,0.1)" }} />
      <MarketplaceSitesSection />

      {/* Plugins */}
      <hr style={{ margin: "2rem 0", borderColor: "rgba(255,255,255,0.1)" }} />
      <h2>Discovered Plugins</h2>
      {loading ? (
        <p>Loading...</p>
      ) : (
        <ul>
          {plugins.length === 0 ? (
            <li>No plugins found</li>
          ) : (
            plugins.map((p) => (
              <li key={p.platform}>
                {p.name} ({p.platform})
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
