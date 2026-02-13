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
}

const STORE_IDS: Record<string, string> = { steam: "1", gog: "7", epic: "25" };

export default function Marketplace() {
  const [deals, setDeals] = useState<Deal[]>([]);
  const [linkedStoreIds, setLinkedStoreIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);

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
        const data = await api.getDeals(ids);
        setDeals(Array.isArray(data) ? data : []);
      } catch (e) {
        console.error(e);
      }
      setLoading(false);
    };
    load();
  }, []);

  const api = (window as Window & { monocleApi?: { openExternal: (url: string) => void } }).monocleApi;

  return (
    <div>
      <h1>Marketplace</h1>
      <p>Deals from your linked stores (Steam, GOG, Epic).</p>
      {loading ? (
        <p>Loading...</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0 }}>
          {deals.map((d) => (
            <li key={d.dealID} className="card" style={{ marginBottom: "0.5rem", display: "flex", alignItems: "center", gap: "1rem", flexWrap: "wrap" }}>
              <span style={{ flex: "1 1 200px" }}>{d.title}</span>
              <span>${d.salePrice} <s>${d.normalPrice}</s> ({d.savings}% off)</span>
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
      )}
      {!loading && linkedStoreIds.length === 0 && (
        <p>Link Steam, GOG, or Epic in Settings to see filtered deals.</p>
      )}
    </div>
  );
}
