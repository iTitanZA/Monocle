import { useEffect, useState } from "react";

interface LibraryGame {
  id: number;
  title: string;
  platform_id: string;
  platform_game_id: string;
  installed_path?: string | null;
}

export default function Library() {
  const [games, setGames] = useState<LibraryGame[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const api = (window as Window & { monocleApi?: { getLibrary: () => Promise<LibraryGame[]> } }).monocleApi;
    if (api?.getLibrary) {
      api.getLibrary().then((g) => {
        setGames(g);
        setLoading(false);
      }).catch(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, []);

  const api = (window as Window & { monocleApi?: { launchGame: (p: string, id: string) => Promise<void>; installGame: (p: string, id: string) => Promise<void> } }).monocleApi;

  return (
    <div>
      <h1>Library</h1>
      {loading ? <p>Loading...</p> : (
        games.length === 0 ? (
          <p>Your game library will appear here.</p>
        ) : (
          <ul style={{ listStyle: "none", padding: 0 }}>
            {games.map((g) => (
              <li key={g.id} className="card" style={{ marginBottom: "0.5rem", display: "flex", alignItems: "center", gap: "1rem" }}>
                <span style={{ flex: 1 }}>{g.title} ({g.platform_id})</span>
                {api?.launchGame && (
                  <button className="primary" onClick={() => api.launchGame(g.platform_id, g.platform_game_id)}>
                    Play
                  </button>
                )}
                {api?.installGame && (
                  <button onClick={() => api.installGame(g.platform_id, g.platform_game_id)}>
                    Install
                  </button>
                )}
              </li>
            ))}
          </ul>
        )
      )}
    </div>
  );
}
