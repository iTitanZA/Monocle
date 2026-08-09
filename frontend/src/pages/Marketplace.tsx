import { useEffect, useState } from "react";

interface Deal {
  dealID: string;
  title: string;
  storeID: string;
  salePrice: string;
  normalPrice: string;
  savings: string;
  dealRating?: string;
  metacriticLink?: string;
  thumb?: string;
}

const STORE_IDS: Record<string, string> = { steam: "1", gog: "7", epic: "25" };

export default function Marketplace() {
  const [deals, setDeals] = useState<Deal[]>([]);
  const [linkedStoreIds, setLinkedStoreIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const api = (window as Window & {
      monocleApi?: {
        getDeals: (ids?: string[]) => Promise<Deal[]>;
        getLinkedAccounts: () => Promise<{ platform_id: string }[]>;
        openExternal: (url: string) => void;
      };
    }).monocleApi;

    const load = async () => {
      if (!api) {
        setLoading(false);
        return;
      }
      try {
        const accounts = await api.getLinkedAccounts();
        const ids = accounts
          .map((a) => STORE_IDS[a.platform_id])
          .filter(Boolean);
        setLinkedStoreIds(ids);
        const data = await api.getDeals(ids.length > 0 ? ids : undefined);
        setDeals(Array.isArray(data) ? data : []);
        setError(null);
      } catch (e) {
        console.error(e);
        setError(e instanceof Error ? e.message : String(e));
      }
      setLoading(false);
    };
    load();
  }, []);

  const [filters, setFilters] = useState({
    upperPrice: undefined as number | undefined,
    lowerPrice: undefined as number | undefined,
    savings: undefined as number | undefined,
    onSale: 1,
    pageNumber: 0,
    showAdult: false,
    title: ""
  });

  const api = (window as Window & { monocleApi?: { openExternal: (url: string) => void; getDeals: (ids?: string[], filters?: any) => Promise<Deal[]> } }).monocleApi;

  const loadDeals = async (append = false) => {
    if (!api) return;
    setLoading(true);
    try {
      // Re-fetch linked accounts to get store IDs
      const accounts = (window as Window & { monocleApi?: { getLinkedAccounts: () => Promise<{ platform_id: string }[]> } }).monocleApi?.getLinkedAccounts;
      let ids: string[] = [];
      if (accounts) {
        const accs = await accounts();
        ids = accs.map((a) => STORE_IDS[a.platform_id]).filter(Boolean);
        setLinkedStoreIds(ids);
      }

      const apiFilters = { ...filters };
      // If looking for free games, don't restrict to "on sale" only
      if (apiFilters.upperPrice === 0) {
        apiFilters.onSale = 0;
      }

      const data = await api.getDeals(ids.length > 0 ? ids : undefined, apiFilters);

      let newDeals = Array.isArray(data) ? data : [];

      // Client-side filtering for Adult content
      const adultKeywords = ["hentai", "sex", "adult", "nude", "uncensored", "18+"];
      if (filters.showAdult) {
        // Show ONLY matching adult keywords
        newDeals = newDeals.filter(d => adultKeywords.some(k => d.title.toLowerCase().includes(k)));
      } else {
        // Show ONLY non-adult content
        newDeals = newDeals.filter(d => !adultKeywords.some(k => d.title.toLowerCase().includes(k)));
      }

      if (append) {
        setDeals(prev => [...prev, ...newDeals]);
      } else {
        setDeals(newDeals);
      }
      setError(null);
    } catch (e) {
      // Without this the page renders an empty list and looks like "no deals
      // match", which is indistinguishable from the upstream API refusing us.
      console.error(e);
      setError(e instanceof Error ? e.message : String(e));
    }
    setLoading(false);
  };

  // Reload when filters change (except pageNumber)
  useEffect(() => {
    setFilters(prev => ({ ...prev, pageNumber: 0 }));
  }, [filters.upperPrice, filters.lowerPrice, filters.savings, filters.onSale, filters.showAdult, filters.title]);

  // Trigger load when pageNumber changes or reset happens
  useEffect(() => {
    const timer = setTimeout(() => {
      loadDeals(filters.pageNumber > 0);
    }, 300); // Debounce for typing
    return () => clearTimeout(timer);
  }, [filters.pageNumber, filters.upperPrice, filters.lowerPrice, filters.savings, filters.onSale, filters.showAdult, filters.title]);

  const updateFilter = (key: string, val: any) => {
    setFilters(prev => ({ ...prev, [key]: val }));
  };

  const loadMore = () => {
    updateFilter("pageNumber", filters.pageNumber + 1);
  };

  return (
    <div>
      <h1>Marketplace</h1>
      <div style={{ marginBottom: "1rem", padding: "1rem", background: "var(--surface-walnut)", borderRadius: 8 }}>
        <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap", alignItems: "center" }}>
          <input
            type="text"
            placeholder="Search deals..."
            style={{ padding: "0.5rem", borderRadius: 4, width: 200 }}
            value={filters.title}
            onChange={(e) => updateFilter("title", e.target.value)}
          />

          <button
            className={filters.upperPrice === 0 ? "primary" : ""}
            onClick={() => updateFilter("upperPrice", filters.upperPrice === 0 ? undefined : 0)}
          >
            Free
          </button>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span>Min Savings:</span>
            {[90, 75, 50].map(pct => (
              <button
                key={pct}
                className={filters.savings === pct ? "primary" : ""}
                onClick={() => updateFilter("savings", filters.savings === pct ? undefined : pct)}
              >
                {pct}%+
              </button>
            ))}
          </div>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span>Price:</span>
            <input
              type="number" placeholder="Min" style={{ width: 60, padding: "0.25rem" }}
              onChange={(e) => updateFilter("lowerPrice", e.target.value ? Number(e.target.value) : undefined)}
            />
            -
            <input
              type="number" placeholder="Max" style={{ width: 60, padding: "0.25rem" }}
              value={filters.upperPrice === 0 ? "" : filters.upperPrice || ""}
              onChange={(e) => updateFilter("upperPrice", e.target.value ? Number(e.target.value) : undefined)}
              disabled={filters.upperPrice === 0}
            />
          </div>

          <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", cursor: "pointer", marginLeft: "auto" }}>
            <input
              type="checkbox"
              checked={filters.showAdult}
              onChange={(e) => updateFilter("showAdult", e.target.checked)}
            />
            Adult Only
          </label>
        </div>
      </div>

      <p>Deals from your linked stores (Steam, GOG, Epic).</p>
      {error && (
        <div
          role="alert"
          style={{
            marginBottom: "1rem",
            padding: "0.75rem 1rem",
            borderRadius: 6,
            border: "1px solid rgba(232,163,61,0.5)",
            color: "var(--warning, #E8A33D)",
          }}
        >
          ⚠ Deals could not be loaded: {error}
        </div>
      )}
      {loading && deals.length === 0 ? (
        <p>Loading...</p>
      ) : (
        <>
          {!error && deals.length === 0 && (
            <p style={{ color: "rgba(255,255,255,0.4)" }}>
              No deals match the current filters.
            </p>
          )}
          <ul style={{ listStyle: "none", padding: 0 }}>
            {deals.map((d) => (
              <li key={d.dealID} className="card" style={{ marginBottom: "0.5rem", display: "flex", alignItems: "center", gap: "1rem", flexWrap: "wrap" }}>
                {d.thumb && (
                  <img
                    src={d.thumb}
                    alt={d.title}
                    style={{ width: 120, height: 45, objectFit: "cover", borderRadius: 4, flexShrink: 0 }}
                  />
                )}
                <span style={{ flex: "1 1 200px" }}>{d.title}</span>
                <span>${d.salePrice} <s>${d.normalPrice}</s> ({Math.round(parseFloat(d.savings))}% off)</span>
                {api?.openExternal && (
                  <button
                    onClick={() => {
                      const url = `https://www.cheapshark.com/redirect?dealID=${d.dealID}`;
                      api.openExternal(url);
                    }}
                  >
                    View on Store
                  </button>
                )}
              </li>
            ))}
          </ul>
          {deals.length > 0 && (
            <div style={{ textAlign: "center", marginTop: "1rem" }}>
              <button onClick={loadMore} disabled={loading}>
                {loading ? "Loading..." : "Load More"}
              </button>
            </div>
          )}
        </>
      )}
      {!loading && linkedStoreIds.length === 0 && (
        <p>Link Steam, GOG, or Epic in Settings to see filtered deals.</p>
      )}
    </div>
  );
}
