export interface MonocleApi {
  discoverPlugins: () => Promise<Array<{ platform: string; guid: string; name: string; version: string; script: string }>>;
  runPlugin: (platform: string) => Promise<{ platform: string; features: string[]; status: string }>;
  getLibrary: () => Promise<Array<{ id: number; platform_id: string; platform_game_id: string; installed_path: string | null; title: string }>>;
}

declare global {
  interface Window {
    monocleApi?: MonocleApi;
  }
}
