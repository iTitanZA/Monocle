export interface InstallFolder { id: number; path: string; added_at: string; }
export interface InstallEntry {
  id: number; title: string; path: string; path_key: string;
  icon_file: string | null; folder_id: number; folder_path: string; updated_at: string;
}
export interface ScanResult {
  scanned: number; skipped_folders: string[]; skipped_entries: string[];
  unreadable_ignore_files: string[]; artwork_failures: string[]; error: string | null;
}
export interface FetchReportEntry {
  id: number; title: string;
  status: "updated" | "overwritten" | "skipped" | "failed"; reason: string | null;
}
export interface FetchReport {
  updated: number; overwritten: number; skipped: number; failed: number; total: number;
  entries: FetchReportEntry[]; rescan_ok: boolean; rescan_error: string | null;
}
export interface ArtworkProgress { running: boolean; completed: number; total: number; }

export interface Category {
  id: number;
  name: string;
  membership_count: number;
}

export interface CategoryMembership {
  category_id: number;
  game_source: "launcher" | "offline" | "install";
  source_key: string;
}

export interface MarketplaceSite {
  id: number;
  site_id: string;
  display_name: string;
  base_url: string;
  listing_start_url: string;
  pagination_pattern: string;
  active: boolean;
  last_synced_at: string | null;
  newest_slug: string | null;
}

export interface SiteCacheEntry {
  id: number;
  title: string;
  thumbnail_url: string | null;
  source_url: string;
  slug: string;
  cached_at: string;
}

export interface SiteCachePage {
  entries: SiteCacheEntry[];
  has_more: boolean;
  total: number;
}

export interface CrawlProgress {
  running: boolean;
  site_id: string;
  pages_fetched: number;
  entries_added: number;
  current_page: number;
}

export interface CrawlResult {
  success: boolean;
  pages_fetched: number;
  entries_added: number;
  stopped_reason: string;
  error_message: string | null;
  failed_page: number | null;
}

export interface MonocleApi {
  discoverPlugins: () => Promise<Array<{ platform: string; guid: string; name: string; version: string; script: string }>>;
  runPlugin: (platform: string) => Promise<{ platform: string; features: string[]; status: string }>;
  getLibrary: () => Promise<Array<{ id: number; platform_id: string; platform_game_id: string; installed_path: string | null; title: string; metadata_json?: string | null }>>;
  launchGame: (platform: string, gameId: string) => Promise<void>;
  installGame: (platform: string, gameId: string) => Promise<void>;
  syncPlatform: (platform: string) => Promise<{ synced: number; warnings: string[] }>;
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
  // Install folders
  getInstallFolders: () => Promise<InstallFolder[]>;
  addInstallFolder: () => Promise<InstallFolder | null>;
  removeInstallFolder: (id: number) => Promise<{ ok: boolean }>;
  scanInstallFolders: () => Promise<ScanResult>;
  getInstallEntries: () => Promise<InstallEntry[]>;
  fetchInstallArtwork: (overwrite: boolean) => Promise<FetchReport>;
  getInstallArtworkProgress: () => Promise<ArtworkProgress>;
  // Categories
  listCategories: () => Promise<Category[]>;
  createCategory: (name: string) => Promise<Category>;
  renameCategory: (id: number, name: string) => Promise<Category>;
  deleteCategory: (id: number) => Promise<{ id: number; deleted_memberships: number }>;
  listMemberships: () => Promise<CategoryMembership[]>;
  assignGame: (categoryId: number, gameSource: string, sourceKey: string) => Promise<{ ok: boolean }>;
  unassignGame: (categoryId: number, gameSource: string, sourceKey: string) => Promise<{ ok: boolean; message?: string }>;
  purgeOrphans: () => Promise<{ purged: number }>;
  // Marketplace Sites
  getMarketplaceSites: () => Promise<MarketplaceSite[]>;
  getSiteCacheEntries: (siteId: string, page?: number, pageSize?: number) => Promise<SiteCachePage>;
  crawlSite: (siteId: string) => Promise<CrawlResult>;
  clearAndCrawlSite: (siteId: string) => Promise<CrawlResult>;
  getCrawlProgress: (siteId: string) => Promise<CrawlProgress>;
  // App lifecycle
  quitApp: () => Promise<void>;
}

declare global {
  interface Window {
    monocleApi?: MonocleApi;
  }
}
