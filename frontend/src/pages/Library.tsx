import { useEffect, useRef, useState } from "react";
import type { Category, CategoryMembership, InstallEntry } from "../monocleApi";
import { iconUrl } from "./installEntries";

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
type UnifiedEntry =
  | { key: string; title: string; kind: "launcher"; launcher: LibraryGame }
  | { key: string; title: string; kind: "offline"; offline: OfflineGame }
  | { key: string; title: string; kind: "install"; install: InstallEntry };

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
  getInstallEntries: () => Promise<InstallEntry[]>;
  listCategories: () => Promise<Category[]>;
  listMemberships: () => Promise<CategoryMembership[]>;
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
// Source key helpers (must match backend derivation)
// ---------------------------------------------------------------------------

/** Source order for tie-breaking: launcher=0, offline=1, install=2 */
const SOURCE_ORDER: Record<string, number> = { launcher: 0, offline: 1, install: 2 };

function sourceKeyForEntry(entry: UnifiedEntry): string {
  switch (entry.kind) {
    case "launcher":
      return `${entry.launcher.platform_id}:${entry.launcher.platform_game_id}`;
    case "offline":
      // Backend uses os.path.normcase(str(Path(path).resolve()))
      // The path stored in offline_games is already resolved.
      // os.path.normcase on Windows = lowercase (keeps native backslashes).
      return entry.offline.path.toLowerCase();
    case "install":
      // install entries have a path_key field already case-folded by the backend
      // via os.path.normcase(resolved_path)
      return entry.install.path_key;
  }
}

function gameSourceForEntry(entry: UnifiedEntry): "launcher" | "offline" | "install" {
  return entry.kind;
}

// ---------------------------------------------------------------------------
// Section grouping helpers
// ---------------------------------------------------------------------------

interface CategorySection {
  id: number | null; // null for Uncategorized
  name: string;
  entries: UnifiedEntry[];
}

/**
 * Sorts entries within a section by:
 * 1. title (case-insensitive)
 * 2. source order (launcher < offline < install)
 * 3. source_key (case-insensitive)
 */
function sortSectionEntries(entries: UnifiedEntry[]): UnifiedEntry[] {
  return [...entries].sort((a, b) => {
    const titleCmp = a.title.localeCompare(b.title, undefined, { sensitivity: "base" });
    if (titleCmp !== 0) return titleCmp;
    const sourceA = SOURCE_ORDER[a.kind] ?? 99;
    const sourceB = SOURCE_ORDER[b.kind] ?? 99;
    if (sourceA !== sourceB) return sourceA - sourceB;
    const keyA = sourceKeyForEntry(a).toLowerCase();
    const keyB = sourceKeyForEntry(b).toLowerCase();
    return keyA.localeCompare(keyB);
  });
}

/**
 * Groups entries into category sections + Uncategorized.
 * Sections ordered by name (case-insensitive), Uncategorized last.
 */
function buildSections(
  allEntries: UnifiedEntry[],
  categories: Category[],
  memberships: CategoryMembership[]
): CategorySection[] {
  // Build a lookup: source_key -> set of category IDs
  const membershipMap = new Map<string, Set<number>>();
  for (const m of memberships) {
    const key = `${m.game_source}:${m.source_key}`;
    if (!membershipMap.has(key)) membershipMap.set(key, new Set());
    membershipMap.get(key)!.add(m.category_id);
  }

  // Initialize sections per category
  const categoryMap = new Map<number, CategorySection>();
  for (const cat of categories) {
    categoryMap.set(cat.id, { id: cat.id, name: cat.name, entries: [] });
  }
  const uncategorized: CategorySection = { id: null, name: "Uncategorized", entries: [] };

  // Distribute entries into sections
  for (const entry of allEntries) {
    const gameSource = gameSourceForEntry(entry);
    const sourceKey = sourceKeyForEntry(entry);
    const lookupKey = `${gameSource}:${sourceKey}`;
    const catIds = membershipMap.get(lookupKey);

    if (catIds && catIds.size > 0) {
      for (const catId of catIds) {
        const section = categoryMap.get(catId);
        if (section) section.entries.push(entry);
      }
    } else {
      uncategorized.entries.push(entry);
    }
  }

  // Sort sections by category name (case-insensitive), Uncategorized last
  const categorySections = Array.from(categoryMap.values())
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));

  // Sort entries within each section
  for (const section of categorySections) {
    section.entries = sortSectionEntries(section.entries);
  }
  uncategorized.entries = sortSectionEntries(uncategorized.entries);

  return [...categorySections, uncategorized];
}

// ---------------------------------------------------------------------------
// Assignment Control
// ---------------------------------------------------------------------------

interface AssignmentControlProps {
  entry: UnifiedEntry;
  categories: Category[];
  memberships: CategoryMembership[];
  selectedCards: Set<string>;
  onMembershipsChange: (updated: CategoryMembership[]) => void;
  onError: (message: string) => void;
}

function AssignmentControl({ entry, categories, memberships, selectedCards, onMembershipsChange, onError }: AssignmentControlProps) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState<number | null>(null);
  const api = (window as Window & { monocleApi?: MonocleApi }).monocleApi;

  const gameSource = gameSourceForEntry(entry);
  const sourceKey = sourceKeyForEntry(entry);

  // Determine which categories this game belongs to
  const memberCategoryIds = new Set(
    memberships
      .filter(m => m.game_source === gameSource && m.source_key === sourceKey)
      .map(m => m.category_id)
  );

  // Sort categories by name case-insensitive
  const sortedCategories = [...categories].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { sensitivity: "base" })
  );

  const handleToggle = async (categoryId: number, isCurrentlyMember: boolean) => {
    if (!api) return;
    setLoading(categoryId);

    // Determine which entries to operate on (bulk or single)
    const targetKeys: Array<{ gameSource: string; sourceKey: string; entryKey: string }> = [];

    if (selectedCards.size >= 2 && selectedCards.has(entry.key)) {
      // Bulk mode: we don't have direct access to all entries here,
      // but the parent passes selectedCards. For bulk, we handle in the parent.
      // For now, handle single card assignment.
      targetKeys.push({ gameSource, sourceKey, entryKey: entry.key });
    } else {
      targetKeys.push({ gameSource, sourceKey, entryKey: entry.key });
    }

    // Save previous memberships for revert
    const previousMemberships = [...memberships];

    try {
      if (isCurrentlyMember) {
        // Unassign
        const result = await api.unassignGame(categoryId, gameSource, sourceKey);
        if (result.ok !== false) {
          // Remove membership from local state
          const updated = memberships.filter(
            m => !(m.category_id === categoryId && m.game_source === gameSource && m.source_key === sourceKey)
          );
          onMembershipsChange(updated);
        }
      } else {
        // Assign
        const result = await api.assignGame(categoryId, gameSource, sourceKey);
        if (result.ok !== false) {
          // Add membership to local state
          const newMembership: CategoryMembership = {
            category_id: categoryId,
            game_source: gameSource as "launcher" | "offline" | "install",
            source_key: sourceKey,
          };
          onMembershipsChange([...memberships, newMembership]);
        }
      }
    } catch (err: unknown) {
      // On error: show error message, revert card placement
      const message = err instanceof Error ? err.message : typeof err === "string" ? err : `Assignment failed (status unknown)`;
      onError(message);
      onMembershipsChange(previousMemberships);
    } finally {
      setLoading(null);
    }
  };

  return (
    <div style={{ position: "relative" }}>
      <button
        onClick={(e) => { e.stopPropagation(); setOpen(o => !o); }}
        style={{
          background: "rgba(255,255,255,0.08)",
          border: "1px solid rgba(255,255,255,0.15)",
          borderRadius: 4,
          padding: "0.25rem 0.5rem",
          fontSize: "0.75rem",
          color: "var(--text-cream, #f5f0e8)",
          cursor: "pointer",
          display: "flex",
          alignItems: "center",
          gap: "0.3rem",
        }}
        title="Assign to category"
      >
        <span>🏷️</span>
        <span>Categories</span>
      </button>

      {open && (
        <div
          style={{
            position: "absolute",
            top: "100%",
            left: 0,
            zIndex: 100,
            marginTop: 4,
            background: "#1e1e2e",
            border: "1px solid rgba(255,255,255,0.15)",
            borderRadius: 6,
            padding: "0.5rem",
            minWidth: 180,
            maxHeight: 240,
            overflowY: "auto",
            boxShadow: "0 4px 12px rgba(0,0,0,0.4)",
          }}
          onClick={e => e.stopPropagation()}
        >
          {categories.length === 0 ? (
            <p style={{ margin: 0, fontSize: "0.8rem", color: "rgba(255,255,255,0.5)", padding: "0.25rem" }}>
              No categories exist
            </p>
          ) : (
            sortedCategories.map(cat => {
              const isMember = memberCategoryIds.has(cat.id);
              const isLoading = loading === cat.id;
              return (
                <label
                  key={cat.id}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: "0.4rem",
                    padding: "0.3rem 0.25rem",
                    borderRadius: 4,
                    cursor: isLoading ? "wait" : "pointer",
                    fontSize: "0.8rem",
                    color: "var(--text-cream, #f5f0e8)",
                    opacity: isLoading ? 0.6 : 1,
                  }}
                  onMouseEnter={e => (e.currentTarget.style.background = "rgba(255,255,255,0.06)")}
                  onMouseLeave={e => (e.currentTarget.style.background = "transparent")}
                >
                  <input
                    type="checkbox"
                    checked={isMember}
                    disabled={isLoading}
                    onChange={() => handleToggle(cat.id, isMember)}
                    style={{ margin: 0, accentColor: "var(--accent-brass, #c9a84c)" }}
                  />
                  <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {cat.name}
                  </span>
                  {isLoading && <span style={{ fontSize: "0.7rem" }}>⏳</span>}
                </label>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Bulk Assignment Control
// ---------------------------------------------------------------------------

interface BulkAssignmentControlProps {
  allEntries: UnifiedEntry[];
  selectedCards: Set<string>;
  categories: Category[];
  memberships: CategoryMembership[];
  onMembershipsChange: (updated: CategoryMembership[]) => void;
  onError: (message: string) => void;
}

function BulkAssignmentControl({ allEntries, selectedCards, categories, memberships, onMembershipsChange, onError }: BulkAssignmentControlProps) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState<number | null>(null);
  const api = (window as Window & { monocleApi?: MonocleApi }).monocleApi;

  const selectedEntries = allEntries.filter(e => selectedCards.has(e.key));

  const sortedCategories = [...categories].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { sensitivity: "base" })
  );

  const handleBulkToggle = async (categoryId: number, assign: boolean) => {
    if (!api) return;
    setLoading(categoryId);

    let updatedMemberships = [...memberships];
    let failCount = 0;

    for (const entry of selectedEntries) {
      const gs = gameSourceForEntry(entry);
      const sk = sourceKeyForEntry(entry);
      const hasMembership = memberships.some(
        m => m.category_id === categoryId && m.game_source === gs && m.source_key === sk
      );

      if (assign && !hasMembership) {
        try {
          await api.assignGame(categoryId, gs, sk);
          updatedMemberships = [
            ...updatedMemberships,
            { category_id: categoryId, game_source: gs as "launcher" | "offline" | "install", source_key: sk },
          ];
        } catch {
          failCount++;
          // On failure for this card, revert its assignment (don't add)
        }
      } else if (!assign && hasMembership) {
        try {
          await api.unassignGame(categoryId, gs, sk);
          updatedMemberships = updatedMemberships.filter(
            m => !(m.category_id === categoryId && m.game_source === gs && m.source_key === sk)
          );
        } catch {
          failCount++;
          // On failure, keep the membership (don't remove)
        }
      }
    }

    if (failCount > 0) {
      onError(`Assignment failed for ${failCount} of ${selectedEntries.length} selected games`);
    }

    onMembershipsChange(updatedMemberships);
    setLoading(null);
  };

  if (selectedCards.size < 2) return null;

  return (
    <div style={{
      marginBottom: "1rem",
      padding: "0.75rem 1rem",
      borderRadius: 8,
      background: "rgba(201, 168, 76, 0.1)",
      border: "1px solid rgba(201, 168, 76, 0.3)",
      display: "flex",
      alignItems: "center",
      gap: "1rem",
    }}>
      <span style={{ fontSize: "0.85rem", color: "var(--text-cream, #f5f0e8)" }}>
        {selectedCards.size} games selected
      </span>
      <div style={{ position: "relative" }}>
        <button
          onClick={() => setOpen(o => !o)}
          style={{
            background: "rgba(255,255,255,0.1)",
            border: "1px solid rgba(255,255,255,0.2)",
            borderRadius: 4,
            padding: "0.3rem 0.6rem",
            fontSize: "0.8rem",
            color: "var(--text-cream, #f5f0e8)",
            cursor: "pointer",
          }}
        >
          🏷️ Assign to Category
        </button>

        {open && (
          <div
            style={{
              position: "absolute",
              top: "100%",
              left: 0,
              zIndex: 100,
              marginTop: 4,
              background: "#1e1e2e",
              border: "1px solid rgba(255,255,255,0.15)",
              borderRadius: 6,
              padding: "0.5rem",
              minWidth: 200,
              maxHeight: 240,
              overflowY: "auto",
              boxShadow: "0 4px 12px rgba(0,0,0,0.4)",
            }}
            onClick={e => e.stopPropagation()}
          >
            {categories.length === 0 ? (
              <p style={{ margin: 0, fontSize: "0.8rem", color: "rgba(255,255,255,0.5)" }}>
                No categories exist
              </p>
            ) : (
              sortedCategories.map(cat => {
                const isLoading = loading === cat.id;
                return (
                  <div key={cat.id} style={{
                    display: "flex", alignItems: "center", gap: "0.4rem",
                    padding: "0.3rem 0.25rem", borderRadius: 4, fontSize: "0.8rem",
                    color: "var(--text-cream, #f5f0e8)",
                    opacity: isLoading ? 0.6 : 1,
                  }}>
                    <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {cat.name}
                    </span>
                    <button
                      disabled={isLoading}
                      onClick={() => handleBulkToggle(cat.id, true)}
                      style={{
                        fontSize: "0.7rem", padding: "0.15rem 0.4rem",
                        background: "rgba(100,200,100,0.2)", border: "1px solid rgba(100,200,100,0.4)",
                        borderRadius: 3, color: "#8d8", cursor: isLoading ? "wait" : "pointer",
                      }}
                    >+</button>
                    <button
                      disabled={isLoading}
                      onClick={() => handleBulkToggle(cat.id, false)}
                      style={{
                        fontSize: "0.7rem", padding: "0.15rem 0.4rem",
                        background: "rgba(200,100,100,0.2)", border: "1px solid rgba(200,100,100,0.4)",
                        borderRadius: 3, color: "#e88", cursor: isLoading ? "wait" : "pointer",
                      }}
                    >−</button>
                    {isLoading && <span style={{ fontSize: "0.7rem" }}>⏳</span>}
                  </div>
                );
              })
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Category Filter Control
// ---------------------------------------------------------------------------

interface CategoryFilterProps {
  categories: Category[];
  selectedFilters: Set<number | "uncategorized">;
  onFilterChange: (next: Set<number | "uncategorized">) => void;
}

function CategoryFilter({ categories, selectedFilters, onFilterChange }: CategoryFilterProps) {
  // Sort categories by name case-insensitive, then append "Uncategorized" last
  const sortedCategories = [...categories].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { sensitivity: "base" })
  );

  const toggleFilter = (id: number | "uncategorized") => {
    const next = new Set(selectedFilters);
    if (next.has(id)) {
      next.delete(id);
    } else {
      next.add(id);
    }
    onFilterChange(next);
  };

  return (
    <div style={{
      marginBottom: "1rem",
      display: "flex",
      flexWrap: "wrap",
      gap: "0.4rem",
      alignItems: "center",
    }}>
      <span style={{
        fontSize: "0.8rem",
        color: "rgba(255,255,255,0.5)",
        marginRight: "0.25rem",
      }}>
        Filter:
      </span>
      {sortedCategories.map(cat => {
        const isActive = selectedFilters.has(cat.id);
        return (
          <button
            key={cat.id}
            onClick={() => toggleFilter(cat.id)}
            style={{
              padding: "0.25rem 0.6rem",
              fontSize: "0.78rem",
              borderRadius: 12,
              border: isActive
                ? "1px solid var(--accent-brass, #c9a84c)"
                : "1px solid rgba(255,255,255,0.15)",
              background: isActive
                ? "rgba(201, 168, 76, 0.2)"
                : "rgba(255,255,255,0.05)",
              color: isActive
                ? "var(--accent-brass, #c9a84c)"
                : "var(--text-cream, #f5f0e8)",
              cursor: "pointer",
              transition: "all 0.15s ease",
            }}
          >
            {cat.name}
          </button>
        );
      })}
      <button
        onClick={() => toggleFilter("uncategorized")}
        style={{
          padding: "0.25rem 0.6rem",
          fontSize: "0.78rem",
          borderRadius: 12,
          border: selectedFilters.has("uncategorized")
            ? "1px solid var(--accent-brass, #c9a84c)"
            : "1px solid rgba(255,255,255,0.15)",
          background: selectedFilters.has("uncategorized")
            ? "rgba(201, 168, 76, 0.2)"
            : "rgba(255,255,255,0.05)",
          color: selectedFilters.has("uncategorized")
            ? "var(--accent-brass, #c9a84c)"
            : "var(--text-cream, #f5f0e8)",
          cursor: "pointer",
          transition: "all 0.15s ease",
        }}
      >
        Uncategorized
      </button>
    </div>
  );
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
// Collapse state helpers
// ---------------------------------------------------------------------------

const COLLAPSE_STATE_KEY = "monocle:collapseState";

function collapseKeyForSection(section: CategorySection): string {
  return section.id != null ? `cat:${section.id}` : "uncategorized";
}

function loadCollapseState(): Record<string, boolean> {
  try {
    const raw = localStorage.getItem(COLLAPSE_STATE_KEY);
    if (raw) return JSON.parse(raw) as Record<string, boolean>;
  } catch { /* ignore malformed data */ }
  return {};
}

function saveCollapseState(state: Record<string, boolean>): void {
  try {
    localStorage.setItem(COLLAPSE_STATE_KEY, JSON.stringify(state));
  } catch { /* ignore write errors */ }
}

function isSectionCollapsed(state: Record<string, boolean>, section: CategorySection): boolean {
  const key = collapseKeyForSection(section);
  // If the key is absent or false, the section is expanded (expanded by default)
  return state[key] === true;
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export default function Library() {
  const [games, setGames] = useState<LibraryGame[]>([]);
  const [offlineGames, setOfflineGames] = useState<OfflineGame[]>([]);
  const [installEntries, setInstallEntries] = useState<InstallEntry[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [memberships, setMemberships] = useState<CategoryMembership[]>([]);
  const [installError, setInstallError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [selectedCards, setSelectedCards] = useState<Set<string>>(new Set());
  const [assignmentError, setAssignmentError] = useState<string | null>(null);
  const [collapseState, setCollapseState] = useState<Record<string, boolean>>(loadCollapseState);
  const [selectedFilters, setSelectedFilters] = useState<Set<number | "uncategorized">>(new Set());
  const [categoryError, setCategoryError] = useState<string | null>(null);

  // Cache refs: store the last successfully loaded categories/memberships
  const categoryCacheRef = useRef<Category[] | null>(null);
  const membershipCacheRef = useRef<CategoryMembership[] | null>(null);

  const api = (window as Window & { monocleApi?: MonocleApi }).monocleApi;

  const toggleCollapse = (section: CategorySection) => {
    setCollapseState(prev => {
      const key = collapseKeyForSection(section);
      const next = { ...prev, [key]: !isSectionCollapsed(prev, section) };
      saveCollapseState(next);
      return next;
    });
  };

  const loadLibrary = () => {
    if (!api) { setLoading(false); return; }
    setLoading(true);

    const installRace = api.getInstallEntries
      ? Promise.race([
          api.getInstallEntries(),
          new Promise<InstallEntry[]>((_, reject) =>
            setTimeout(() => reject(new Error("Install entries timed out")), 15_000)
          ),
        ]).catch((err) => {
          setInstallError(err instanceof Error ? err.message : String(err));
          return [] as InstallEntry[];
        })
      : Promise.resolve([] as InstallEntry[]);

    // Category API with 15-second timeout (Requirement 5.11, 5.12)
    const CATEGORY_TIMEOUT = 15_000;
    let categoryFailed = false;

    const categoriesPromise = api.listCategories
      ? Promise.race([
          api.listCategories(),
          new Promise<Category[]>((_, reject) =>
            setTimeout(() => reject(new Error("Categories request timed out")), CATEGORY_TIMEOUT)
          ),
        ]).catch(() => {
          categoryFailed = true;
          return null; // signal failure
        })
      : Promise.resolve([] as Category[] | null);

    const membershipsPromise = api.listMemberships
      ? Promise.race([
          api.listMemberships(),
          new Promise<CategoryMembership[]>((_, reject) =>
            setTimeout(() => reject(new Error("Memberships request timed out")), CATEGORY_TIMEOUT)
          ),
        ]).catch(() => {
          categoryFailed = true;
          return null; // signal failure
        })
      : Promise.resolve([] as CategoryMembership[] | null);

    Promise.all([
      api.getLibrary().catch(() => [] as LibraryGame[]),
      api.getOfflineGames().catch(() => [] as OfflineGame[]),
      installRace,
      categoriesPromise,
      membershipsPromise,
    ]).then(([lib, offline, install, cats, membs]) => {
      setGames(lib);
      setOfflineGames(offline);
      setInstallEntries(install);

      // Determine if category API failed (either returned null)
      const catApiFailed = categoryFailed || cats === null || membs === null;

      if (!catApiFailed) {
        // Success: update state and cache
        const resolvedCats = cats as Category[];
        const resolvedMembs = membs as CategoryMembership[];
        setCategories(resolvedCats);
        setMemberships(resolvedMembs);
        categoryCacheRef.current = resolvedCats;
        membershipCacheRef.current = resolvedMembs;
        setCategoryError(null);
      } else {
        // Failure: check cache
        if (categoryCacheRef.current !== null && membershipCacheRef.current !== null) {
          // Stale cache available: use it with warning (Requirement 5.11)
          setCategories(categoryCacheRef.current);
          setMemberships(membershipCacheRef.current);
          setCategoryError("stale");
        } else {
          // No cache: flat grid fallback (Requirement 5.12)
          setCategories([]);
          setMemberships([]);
          setCategoryError("no-cache");
        }
      }

      if (install.length > 0 || !installError) {
        // Clear any previous install error on successful load
      }
      setLoading(false);
    });
  };

  useEffect(() => { loadLibrary(); }, []);

  // Clean up selectedFilters when categories change (e.g. deletion)
  useEffect(() => {
    setSelectedFilters(prev => {
      const validIds = new Set<number>(categories.map(c => c.id));
      let changed = false;
      const next = new Set<number | "uncategorized">();
      for (const entry of prev) {
        if (entry === "uncategorized" || validIds.has(entry)) {
          next.add(entry);
        } else {
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [categories]);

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

  // Derive the effective search query: trim and limit to first 256 chars
  const effectiveSearch = search.trim().slice(0, 256);
  const isSearchActive = effectiveSearch.length > 0;
  const isFilterActive = selectedFilters.size > 0;

  // Build unified list of ALL entries (no search filter here — applied per-section below)
  const allEntries: UnifiedEntry[] = [
    ...games
      .map(g => ({ key: `launcher-${g.id}`, title: g.title, kind: "launcher" as const, launcher: g })),
    ...offlineGames
      .map(g => ({ key: `offline-${g.id}`, title: g.title, kind: "offline" as const, offline: g })),
    ...installEntries
      .map(e => ({ key: `install-${e.id}`, title: e.title, kind: "install" as const, install: e })),
  ];

  // Build category sections from all entries
  const sections = buildSections(allEntries, categories, memberships);

  // Apply category filter: show all when no filter selected, otherwise show only selected
  const categoryFilteredSections = selectedFilters.size === 0
    ? sections
    : sections.filter(section => {
        if (section.id === null) return selectedFilters.has("uncategorized");
        return selectedFilters.has(section.id);
      });

  // Apply search filter within each section, then remove empty sections when search is active
  const visibleSections = categoryFilteredSections.map(section => {
    if (!isSearchActive) return section;
    const filtered = section.entries.filter(entry =>
      entry.title.toLowerCase().includes(effectiveSearch.toLowerCase())
    );
    return { ...section, entries: filtered };
  }).filter(section => {
    // When search is active, hide sections with zero matching cards
    if (isSearchActive) return section.entries.length > 0;
    return true;
  });

  // Count total visible cards (for zero-result detection)
  const totalVisibleCards = visibleSections.reduce((sum, s) => sum + s.entries.length, 0);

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

      {installError && (
        <p style={{ color: "#e88", fontSize: "0.85rem", marginBottom: "1rem" }}>
          ⚠ Install entries unavailable: {installError}
        </p>
      )}

      {assignmentError && (
        <p style={{ color: "#e88", fontSize: "0.85rem", marginBottom: "1rem", background: "rgba(200,80,60,0.1)", padding: "0.5rem 0.75rem", borderRadius: 6, border: "1px solid rgba(200,80,60,0.3)" }}>
          ⚠ {assignmentError}
          <button onClick={() => setAssignmentError(null)} style={{ marginLeft: "0.75rem", background: "transparent", border: "none", color: "#e88", cursor: "pointer", fontSize: "0.85rem" }}>✕</button>
        </p>
      )}

      {/* Category error banners */}
      {categoryError === "no-cache" && (
        <div style={{ color: "#e88", fontSize: "0.85rem", marginBottom: "1rem", background: "rgba(200,80,60,0.1)", padding: "0.5rem 0.75rem", borderRadius: 6, border: "1px solid rgba(200,80,60,0.3)", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <span>⚠ Categories could not be loaded</span>
          <button onClick={() => setCategoryError(null)} style={{ background: "transparent", border: "none", color: "#e88", cursor: "pointer", fontSize: "0.85rem" }}>✕</button>
        </div>
      )}
      {categoryError === "stale" && (
        <div style={{ color: "#ca8", fontSize: "0.85rem", marginBottom: "1rem", background: "rgba(200,168,60,0.1)", padding: "0.5rem 0.75rem", borderRadius: 6, border: "1px solid rgba(200,168,60,0.3)", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <span>⚠ The displayed categories may be out of date</span>
          <button onClick={() => setCategoryError(null)} style={{ background: "transparent", border: "none", color: "#ca8", cursor: "pointer", fontSize: "0.85rem" }}>✕</button>
        </div>
      )}

      {selectedCards.size >= 2 && (
        <BulkAssignmentControl
          allEntries={allEntries}
          selectedCards={selectedCards}
          categories={categories}
          memberships={memberships}
          onMembershipsChange={setMemberships}
          onError={setAssignmentError}
        />
      )}

      {/* Category filter control */}
      {!loading && categoryError !== "no-cache" && (categories.length > 0 || (games.length + offlineGames.length + installEntries.length) > 0) && (
        <CategoryFilter
          categories={categories}
          selectedFilters={selectedFilters}
          onFilterChange={setSelectedFilters}
        />
      )}

      {loading ? <p>Loading…</p> : (
        (games.length + offlineGames.length + installEntries.length) === 0 ? (
          <p style={{ color: "rgba(255,255,255,0.4)" }}>
            The library holds no games.
          </p>
        ) : categoryError === "no-cache" ? (
          /* Flat grid fallback: no sections, no headers (Requirement 5.12) */
          <ul style={{
            listStyle: "none", padding: 0, margin: 0,
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))",
            gap: "1rem",
          }}>
            {sortSectionEntries(allEntries).map(entry => {
              const isSelected = selectedCards.has(entry.key);
              return (
                <li
                  key={entry.key}
                  className="card"
                  style={{
                    padding: 0, overflow: "hidden", display: "flex", flexDirection: "column",
                    outline: isSelected ? "2px solid var(--accent-brass, #c9a84c)" : "none",
                    outlineOffset: -2,
                  }}
                  onClick={(e) => {
                    if (e.ctrlKey || e.metaKey) {
                      setSelectedCards(prev => {
                        const next = new Set(prev);
                        if (next.has(entry.key)) next.delete(entry.key);
                        else if (next.size < 500) next.add(entry.key);
                        return next;
                      });
                    }
                  }}
                >
                  {entry.kind === "launcher"
                    ? <LauncherCard game={entry.launcher} api={api} entry={entry} categories={categories} memberships={memberships} selectedCards={selectedCards} onMembershipsChange={setMemberships} onError={setAssignmentError} />
                    : entry.kind === "offline"
                    ? <OfflineCard game={entry.offline} api={api} entry={entry} categories={categories} memberships={memberships} selectedCards={selectedCards} onMembershipsChange={setMemberships} onError={setAssignmentError} />
                    : <InstallCard entry={entry.install} api={api} unifiedEntry={entry} categories={categories} memberships={memberships} selectedCards={selectedCards} onMembershipsChange={setMemberships} onError={setAssignmentError} />}
                </li>
              );
            })}
          </ul>
        ) : (isSearchActive || isFilterActive) && totalVisibleCards === 0 ? (
          <p style={{ color: "rgba(255,255,255,0.4)" }}>
            No games match the current search and filter.
          </p>
        ) : (
          visibleSections.map(section => {
            const collapsed = isSectionCollapsed(collapseState, section);
            return (
              <div key={section.id != null ? `cat-${section.id}` : "uncategorized"} style={{ marginBottom: "1.5rem" }}>
                <h2 style={{
                  fontSize: "1.1rem", fontWeight: 600,
                  color: "var(--text-cream, #f5f0e8)",
                  marginBottom: "0.75rem",
                  borderBottom: "1px solid rgba(255,255,255,0.08)",
                  paddingBottom: "0.4rem",
                  display: "flex", alignItems: "center", gap: "0.5rem",
                  cursor: "pointer", userSelect: "none",
                }} onClick={() => toggleCollapse(section)}>
                  <span style={{
                    display: "inline-block", transition: "transform 0.2s",
                    transform: collapsed ? "rotate(0deg)" : "rotate(90deg)",
                    fontSize: "0.85rem",
                  }}>▶</span>
                  {section.name} <span style={{ color: "rgba(255,255,255,0.4)", fontWeight: 400, fontSize: "0.9rem" }}>({section.entries.length})</span>
                </h2>
                {!collapsed && (
                  section.entries.length === 0 && !isSearchActive ? (
                    <p style={{ color: "rgba(255,255,255,0.35)", margin: "0 0 0 1.2rem", fontSize: "0.85rem" }}>
                      No games in this category.
                    </p>
                  ) : section.entries.length > 0 ? (
                    <ul style={{
                      listStyle: "none", padding: 0, margin: 0,
                      display: "grid",
                      gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))",
                      gap: "1rem",
                    }}>
                      {section.entries.map(entry => {
                        const isSelected = selectedCards.has(entry.key);
                        return (
                          <li
                            key={entry.key}
                            className="card"
                            style={{
                              padding: 0, overflow: "hidden", display: "flex", flexDirection: "column",
                              outline: isSelected ? "2px solid var(--accent-brass, #c9a84c)" : "none",
                              outlineOffset: -2,
                            }}
                            onClick={(e) => {
                              if (e.ctrlKey || e.metaKey) {
                                setSelectedCards(prev => {
                                  const next = new Set(prev);
                                  if (next.has(entry.key)) next.delete(entry.key);
                                  else if (next.size < 500) next.add(entry.key);
                                  return next;
                                });
                              }
                            }}
                          >
                            {entry.kind === "launcher"
                              ? <LauncherCard game={entry.launcher} api={api} entry={entry} categories={categories} memberships={memberships} selectedCards={selectedCards} onMembershipsChange={setMemberships} onError={setAssignmentError} />
                              : entry.kind === "offline"
                              ? <OfflineCard game={entry.offline} api={api} entry={entry} categories={categories} memberships={memberships} selectedCards={selectedCards} onMembershipsChange={setMemberships} onError={setAssignmentError} />
                              : <InstallCard entry={entry.install} api={api} unifiedEntry={entry} categories={categories} memberships={memberships} selectedCards={selectedCards} onMembershipsChange={setMemberships} onError={setAssignmentError} />}
                          </li>
                        );
                      })}
                    </ul>
                  ) : null
                )}
              </div>
            );
          })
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

function LauncherCard({ game: g, api, entry, categories, memberships, selectedCards, onMembershipsChange, onError }: { game: LibraryGame; api: MonocleApi | undefined; entry: UnifiedEntry; categories: Category[]; memberships: CategoryMembership[]; selectedCards: Set<string>; onMembershipsChange: (updated: CategoryMembership[]) => void; onError: (message: string) => void }) {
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
        <AssignmentControl entry={entry} categories={categories} memberships={memberships} selectedCards={selectedCards} onMembershipsChange={onMembershipsChange} onError={onError} />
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

function OfflineCard({ game: g, api, entry, categories, memberships, selectedCards, onMembershipsChange, onError }: { game: OfflineGame; api: MonocleApi | undefined; entry: UnifiedEntry; categories: Category[]; memberships: CategoryMembership[]; selectedCards: Set<string>; onMembershipsChange: (updated: CategoryMembership[]) => void; onError: (message: string) => void }) {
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
        <AssignmentControl entry={entry} categories={categories} memberships={memberships} selectedCards={selectedCards} onMembershipsChange={onMembershipsChange} onError={onError} />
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

function InstallCard({ entry, api, unifiedEntry, categories, memberships, selectedCards, onMembershipsChange, onError }: { entry: InstallEntry; api: MonocleApi | undefined; unifiedEntry: UnifiedEntry; categories: Category[]; memberships: CategoryMembership[]; selectedCards: Set<string>; onMembershipsChange: (updated: CategoryMembership[]) => void; onError: (message: string) => void }) {
  const [imgFailed, setImgFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const showImage = entry.icon_file !== null && !imgFailed;

  const handleOpenFolder = () => {
    setError(null);
    api?.openFolderInExplorer(entry.path).catch((err) => {
      setError(err instanceof Error ? err.message : String(err));
    });
  };

  return (
    <>
      <div style={{ position: "relative", aspectRatio: "16/9", background: "#000" }}>
        {showImage
          ? <img src={iconUrl(entry.path, entry.icon_file!)} alt={entry.title}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
            onError={() => setImgFailed(true)} />
          : <PlaceholderArt title={entry.title} />}
        <Badge label="INSTALL" color="rgba(70,60,80,0.85)" />
      </div>
      <CardBody>
        <h3 style={{ margin: 0, fontSize: "1rem", color: "var(--text-cream)" }} title={entry.path}>{entry.title}</h3>
        <AssignmentControl entry={unifiedEntry} categories={categories} memberships={memberships} selectedCards={selectedCards} onMembershipsChange={onMembershipsChange} onError={onError} />
        {error && (
          <p style={{ margin: 0, fontSize: "0.75rem", color: "#e88" }}>{error}</p>
        )}
        <div style={{ marginTop: "auto" }}>
          <button className="primary" style={{ width: "100%" }} onClick={handleOpenFolder}>
            📂 Open Folder
          </button>
        </div>
      </CardBody>
    </>
  );
}
