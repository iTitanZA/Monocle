import { useEffect, useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import type { SiteCacheEntry } from "../monocleApi";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function truncateTitle(title: string): string {
  if (title.length <= 100) return title;
  return title.slice(0, 97) + "...";
}

// ---------------------------------------------------------------------------
// Placeholder art (same style as Library)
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
      <span style={{ wordBreak: "break-word", maxWidth: "90%" }}>{truncateTitle(title)}</span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export default function SiteListing({ siteId: siteIdProp }: { siteId?: string }) {
  const params = useParams<{ siteId: string }>();
  const siteId = siteIdProp ?? params.siteId ?? "";

  const [entries, setEntries] = useState<SiteCacheEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [page, setPage] = useState(1);
  const [searchQuery, setSearchQuery] = useState("");
  const [loadingAll, setLoadingAll] = useState(false);
  const [total, setTotal] = useState(0);

  const api = window.monocleApi;

  const fetchEntries = async (pageNum: number, append: boolean, pageSize?: number) => {
    if (!api) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const result = await api.getSiteCacheEntries(siteId, pageNum, pageSize);
      if (append) {
        setEntries(prev => [...prev, ...result.entries]);
      } else {
        setEntries(result.entries);
      }
      setHasMore(result.has_more);
      setTotal(result.total);
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "Failed to load games";
      setError(message);
    } finally {
      setLoading(false);
    }
  };

  // Fetch on mount and when siteId changes
  useEffect(() => {
    setEntries([]);
    setPage(1);
    setHasMore(false);
    setError(null);
    setSearchQuery("");
    fetchEntries(1, false);
  }, [siteId]);

  const handleLoadMore = () => {
    const nextPage = page + 1;
    setPage(nextPage);
    fetchEntries(nextPage, true);
  };

  const handleLoadAll = async () => {
    if (!api) return;
    setLoadingAll(true);
    setError(null);
    try {
      // Request all entries in one shot with a large page_size
      const result = await api.getSiteCacheEntries(siteId, 1, 10000);
      setEntries(result.entries);
      setHasMore(false);
      setTotal(result.total);
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "Failed to load all games";
      setError(message);
    } finally {
      setLoadingAll(false);
    }
  };

  const handleCardClick = (sourceUrl: string) => {
    if (!sourceUrl || !api?.openExternal) return;
    api.openExternal(sourceUrl).catch((err: unknown) => {
      const message = err instanceof Error ? err.message : "Could not open page in external browser";
      setError(message);
    });
  };

  // Sort by name and filter by search query
  const displayedEntries = useMemo(() => {
    let filtered = entries;
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      filtered = entries.filter(e => e.title.toLowerCase().includes(q));
    }
    return [...filtered].sort((a, b) => a.title.localeCompare(b.title));
  }, [entries, searchQuery]);

  const showEmpty = !loading && !loadingAll && entries.length === 0 && !error;

  return (
    <div>
      {/* Search bar */}
      <div style={{ marginBottom: "1rem", display: "flex", gap: "0.75rem", alignItems: "center" }}>
        <input
          type="text"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search games…"
          style={{
            flex: 1,
            maxWidth: 360,
            padding: "0.5rem 0.75rem",
            borderRadius: 6,
            border: "1px solid var(--border-subtle)",
            background: "var(--surface-steel)",
            color: "var(--text-cream)",
            fontSize: "0.9rem",
          }}
        />
        {total > 0 && (
          <span style={{ fontSize: "0.8rem", color: "rgba(255,255,255,0.5)" }}>
            {searchQuery ? `${displayedEntries.length} of ` : ""}{entries.length}{hasMore ? `+` : ""} games{hasMore ? ` (${total} total)` : ""}
          </span>
        )}
      </div>

      {/* Error message */}
      {error && (
        <div style={{
          color: "#e88",
          fontSize: "0.85rem",
          marginBottom: "1rem",
          background: "rgba(200,80,60,0.1)",
          padding: "0.5rem 0.75rem",
          borderRadius: 6,
          border: "1px solid rgba(200,80,60,0.3)",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}>
          <span>⚠ {error}</span>
          <button
            onClick={() => setError(null)}
            style={{
              background: "transparent",
              border: "none",
              color: "#e88",
              cursor: "pointer",
              fontSize: "0.85rem",
              padding: "0 0.25rem",
            }}
          >✕</button>
        </div>
      )}

      {/* Loading indicator (initial load) */}
      {(loading || loadingAll) && entries.length === 0 && (
        <p style={{ color: "rgba(255,255,255,0.5)" }}>Loading…</p>
      )}

      {/* Empty state */}
      {showEmpty && (
        <p style={{ color: "rgba(255,255,255,0.4)" }}>No games available</p>
      )}

      {/* No search results */}
      {!loading && entries.length > 0 && displayedEntries.length === 0 && searchQuery && (
        <p style={{ color: "rgba(255,255,255,0.4)" }}>No games matching "{searchQuery}"</p>
      )}

      {/* Game cards grid */}
      {displayedEntries.length > 0 && (
        <ul style={{
          listStyle: "none",
          padding: 0,
          margin: 0,
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))",
          gap: "1rem",
        }}>
          {displayedEntries.map(entry => (
            <li
              key={entry.id}
              className="card"
              style={{
                padding: 0,
                overflow: "hidden",
                display: "flex",
                flexDirection: "column",
                cursor: entry.source_url ? "pointer" : "default",
              }}
              onClick={() => handleCardClick(entry.source_url)}
            >
              {/* Thumbnail */}
              <div style={{ position: "relative", aspectRatio: "16/9", background: "#000" }}>
                {entry.thumbnail_url ? (
                  <img
                    src={entry.thumbnail_url}
                    alt={entry.title}
                    style={{ width: "100%", height: "100%", objectFit: "cover" }}
                    onError={e => (e.currentTarget.style.display = "none")}
                  />
                ) : (
                  <PlaceholderArt title={entry.title} />
                )}
              </div>

              {/* Card body */}
              <div style={{ padding: "0.75rem", flex: 1, display: "flex", flexDirection: "column" }}>
                <h3 style={{
                  margin: 0,
                  fontSize: "0.9rem",
                  color: "var(--text-cream)",
                  wordBreak: "break-word",
                }} title={entry.title}>
                  {truncateTitle(entry.title)}
                </h3>
              </div>
            </li>
          ))}
        </ul>
      )}

      {/* Load More / Load All buttons */}
      {hasMore && entries.length > 0 && (
        <div style={{ textAlign: "center", marginTop: "1.5rem", display: "flex", justifyContent: "center", gap: "1rem" }}>
          <button
            onClick={handleLoadMore}
            disabled={loading || loadingAll}
            style={{ padding: "0.6rem 1.5rem", fontSize: "0.9rem" }}
          >
            {loading ? "Loading…" : "Load More"}
          </button>
          <button
            onClick={handleLoadAll}
            disabled={loading || loadingAll}
            style={{ padding: "0.6rem 1.5rem", fontSize: "0.9rem" }}
          >
            {loadingAll ? "Loading All…" : "Load All"}
          </button>
        </div>
      )}

      {/* Loading indicator when loading more */}
      {(loading || loadingAll) && entries.length > 0 && (
        <p style={{ textAlign: "center", color: "rgba(255,255,255,0.5)", marginTop: "0.5rem" }}>
          {loadingAll ? "Loading all games…" : "Loading more…"}
        </p>
      )}
    </div>
  );
}
