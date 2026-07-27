export interface MonocleApi {
  discoverPlugins: () => Promise<Array<{ platform: string; guid: string; name: string; version: string; script: string }>>;
  runPlugin: (platform: string) => Promise<{ platform: string; features: string[]; status: string }>;
  getLibrary: () => Promise<Array<{ id: number; platform_id: string; platform_game_id: string; installed_path: string | null; title: string; metadata_json?: string | null }>>;
  launchGame: (platform: string, gameId: string) => Promise<void>;
  installGame: (platform: string, gameId: string) => Promise<void>;
  syncPlatform: (platform: string) => Promise<void>;
  getLinkedAccounts: () => Promise<Array<{ platform_id: string; user_id: string; username: string }>>;
  linkSteam: () => Promise<void>;
  linkEpic: () => Promise<void>;
  linkGog: () => Promise<void>;
  unlinkAccount: (platform: string) => Promise<void>;
  getSyncStatus: () => Promise<Record<string, string>>;
  getDeals: (storeIds: string[], filters?: object) => Promise<unknown[]>;
  getStores: () => Promise<unknown[]>;
  openExternal: (url: string) => Promise<void>;
  // Offline games
  getOfflineFolders: () => Promise<Array<{ id: number; path: string; added_at: string }>>;
  addOfflineFolder: () => Promise<{ id: number; path: string; added_at: string } | null>;
  removeOfflineFolder: (id: number) => Promise<{ ok: boolean }>;
  scanOfflineGames: () => Promise<{ scanned: number }>;
  getOfflineGames: () => Promise<Array<{ id: number; title: string; path: string; has_capsule: number; updated_at: string; folder_path: string }>>;
  openFolderInExplorer: (path: string) => Promise<void>;
}

declare global {
  interface Window {
    monocleApi?: MonocleApi;
  }
}
