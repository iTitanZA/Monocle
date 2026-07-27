import { useEffect, useState } from "react";

export default function Settings() {
  const [plugins, setPlugins] = useState<Array<{ platform: string; name: string }>>([]);
  const [linked, setLinked] = useState<Array<{ platform_id: string; username: string }>>([]);
  const [loading, setLoading] = useState(true);
  const [linking, setLinking] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncStatus, setSyncStatus] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const refresh = () => {
    const api = (window as Window & { monocleApi?: { discoverPlugins: () => Promise<unknown[]>; getLinkedAccounts: () => Promise<unknown[]> } }).monocleApi;
    if (api?.discoverPlugins) {
      api.discoverPlugins().then((p: { platform: string; name: string }[]) => setPlugins(p));
    }
    if (api?.getLinkedAccounts) {
      api.getLinkedAccounts().then((a: unknown) => setLinked((a as { platform_id: string; username: string }[]) || []));
    }
    const statusApi = (window as Window & { monocleApi?: { getSyncStatus: () => Promise<Record<string, string>> } }).monocleApi;
    if (statusApi?.getSyncStatus) {
      statusApi.getSyncStatus().then(setSyncStatus);
    }
    setLoading(false);
    setError(null);
  };

  useEffect(() => {
    refresh();
  }, []);

  const api = (window as Window & { monocleApi?: { linkSteam: () => Promise<unknown> } }).monocleApi;
  const handleLinkSteam = () => {
    if (!api?.linkSteam) return;
    setLinking(true);
    setError(null);
    api.linkSteam().then(() => {
      refresh();
      setLinking(false);
    }).catch((e: Error) => {
      setLinking(false);
      setError(e?.message || "Link failed");
    });
  };

  return (
    <div>
      <h1>Settings</h1>
      <h2>Linked Accounts</h2>
      {error && <p style={{ color: "#e74c3c" }}>{error}</p>}
      <ul>
        {linked.map((a) => (
          <li key={a.platform_id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.5rem", padding: "0.5rem", background: "var(--surface-steel)", borderRadius: 4 }}>
            <span>{a.platform_id}: <strong>{a.username || a.platform_id}</strong></span>
            <button
              onClick={() => {
                if (!confirm(`Unlink ${a.platform_id}? This will remove local credentials and library data.`)) return;
                const api = (window as Window & { monocleApi?: { unlinkAccount: (p: string) => Promise<unknown> } }).monocleApi;
                api?.unlinkAccount(a.platform_id).then(refresh).catch(console.error);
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
              const api = (window as Window & { monocleApi?: { linkEpic: () => Promise<unknown> } }).monocleApi;
              setError(null);
              api?.linkEpic().then(() => refresh()).catch((e: Error) => setError(e?.message || "Epic link failed"));
            }}
          >
            Link Epic
          </button>
        )}
        {!linked.some((a) => a.platform_id === "gog") && (
          <button
            onClick={() => {
              const api = (window as Window & { monocleApi?: { linkGog: () => Promise<unknown> } }).monocleApi;
              setError(null);
              api?.linkGog().then(() => refresh()).catch((e: Error) => setError(e?.message || "GOG link failed"));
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
              const syncApi = (window as Window & { monocleApi?: { syncPlatform: (p: string) => Promise<unknown> } }).monocleApi;
              setSyncing(true);
              setError(null);
              syncApi?.syncPlatform("steam").then(() => refresh()).catch((e: Error) => setError(e?.message || "Sync failed")).finally(() => setSyncing(false));
            }}
            disabled={syncing}
          >
            {syncing ? "Syncing..." : "Sync Steam Library"}
          </button>
          {syncStatus.steam && <span style={{ marginLeft: "0.5rem", fontSize: "0.9em", color: "var(--text-cream)" }}>Last: {syncStatus.steam}</span>}
        </>
      )}
      <h2>Discovered Plugins</h2>
      {loading ? <p>Loading...</p> : (
        <ul>
          {plugins.length === 0 ? <li>No plugins found</li> : plugins.map((p) => (
            <li key={p.platform}>{p.name} ({p.platform})</li>
          ))}
        </ul>
      )}
    </div>
  );
}
