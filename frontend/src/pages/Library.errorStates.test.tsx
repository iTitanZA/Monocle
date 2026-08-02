// Task 11.2: Unit tests for Library_View error states
// **Validates: Requirements 5.10, 5.11, 5.12, 5.16**

import { describe, it, expect, vi, afterEach } from "vitest";
import { render, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import Library from "./Library";

function mockMonocleApi(overrides: Partial<typeof window.monocleApi> = {}) {
  const base = {
    getLibrary: vi.fn().mockResolvedValue([]),
    getOfflineGames: vi.fn().mockResolvedValue([]),
    getInstallEntries: vi.fn().mockResolvedValue([]),
    launchGame: vi.fn().mockResolvedValue(undefined),
    installGame: vi.fn().mockResolvedValue(undefined),
    syncPlatform: vi.fn().mockResolvedValue(undefined),
    getLinkedAccounts: vi.fn().mockResolvedValue([]),
    getOfflineFolders: vi.fn().mockResolvedValue([]),
    addOfflineFolder: vi.fn().mockResolvedValue(null),
    removeOfflineFolder: vi.fn().mockResolvedValue({ ok: true }),
    scanOfflineGames: vi.fn().mockResolvedValue({ scanned: 0 }),
    openFolderInExplorer: vi.fn().mockResolvedValue(undefined),
    getInstallFolders: vi.fn().mockResolvedValue([]),
    addInstallFolder: vi.fn().mockResolvedValue(null),
    removeInstallFolder: vi.fn().mockResolvedValue({ ok: true }),
    scanInstallFolders: vi.fn().mockResolvedValue({ scanned: 0, skipped_folders: [], skipped_entries: [], unreadable_ignore_files: [], artwork_failures: [], error: null }),
    fetchInstallArtwork: vi.fn().mockResolvedValue({ updated: 0, overwritten: 0, skipped: 0, failed: 0, total: 0, entries: [], rescan_ok: true, rescan_error: null }),
    getInstallArtworkProgress: vi.fn().mockResolvedValue({ running: false, completed: 0, total: 0 }),
    discoverPlugins: vi.fn().mockResolvedValue([]),
    runPlugin: vi.fn().mockResolvedValue({ platform: "", features: [], status: "" }),
    getDeals: vi.fn().mockResolvedValue([]),
    getStores: vi.fn().mockResolvedValue([]),
    openExternal: vi.fn().mockResolvedValue(undefined),
    linkSteam: vi.fn().mockResolvedValue(undefined),
    linkEpic: vi.fn().mockResolvedValue(undefined),
    linkGog: vi.fn().mockResolvedValue(undefined),
    unlinkAccount: vi.fn().mockResolvedValue(undefined),
    getSyncStatus: vi.fn().mockResolvedValue({}),
    listCategories: vi.fn().mockResolvedValue([]),
    listMemberships: vi.fn().mockResolvedValue([]),
    createCategory: vi.fn().mockResolvedValue({ id: 1, name: "", membership_count: 0 }),
    renameCategory: vi.fn().mockResolvedValue({ id: 1, name: "", membership_count: 0 }),
    deleteCategory: vi.fn().mockResolvedValue({ id: 1, deleted_memberships: 0 }),
    assignGame: vi.fn().mockResolvedValue({ ok: true }),
    unassignGame: vi.fn().mockResolvedValue({ ok: true }),
    purgeOrphans: vi.fn().mockResolvedValue({ purged: 0 }),
    ...overrides,
  };
  (window as any).monocleApi = base;
  return base;
}

afterEach(() => {
  delete (window as any).monocleApi;
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------
// Requirement 5.12: Flat grid fallback on API error with no cache
// ---------------------------------------------------------------------------
describe("Requirement 5.12: Flat grid fallback on API error with no cache", () => {
  it("renders a flat grid with no section headers when listCategories rejects and no cache exists", async () => {
    const launcherGames = [
      { id: 1, title: "Alpha Game", platform_id: "steam", platform_game_id: "100", installed_path: null, metadata_json: null },
      { id: 2, title: "Beta Game", platform_id: "epic", platform_game_id: "200", installed_path: null, metadata_json: null },
    ];

    mockMonocleApi({
      getLibrary: vi.fn().mockResolvedValue(launcherGames),
      listCategories: vi.fn().mockRejectedValue(new Error("Network error")),
      listMemberships: vi.fn().mockRejectedValue(new Error("Network error")),
    });

    const { container } = render(<Library />);

    // Wait for cards to render
    await waitFor(() => {
      const cards = container.querySelectorAll("li.card");
      expect(cards.length).toBe(2);
    });

    // Should show the error banner
    expect(container.textContent).toContain("Categories could not be loaded");

    // Should NOT have any section headers (h2) — flat grid, no grouping
    const sectionHeaders = container.querySelectorAll("h2");
    expect(sectionHeaders.length).toBe(0);

    // Cards should still be rendered
    const titles = Array.from(container.querySelectorAll("h3")).map(h => h.textContent);
    expect(titles).toContain("Alpha Game");
    expect(titles).toContain("Beta Game");
  });

  it("renders a flat grid when listMemberships rejects (categories partially fail)", async () => {
    const offlineGames = [
      { id: 1, title: "Offline Title", path: "C:\\Games\\Offline1", has_capsule: 0 },
    ];

    mockMonocleApi({
      getOfflineGames: vi.fn().mockResolvedValue(offlineGames),
      listCategories: vi.fn().mockResolvedValue([{ id: 1, name: "RPG", membership_count: 0 }]),
      listMemberships: vi.fn().mockRejectedValue(new Error("timeout")),
    });

    const { container } = render(<Library />);

    await waitFor(() => {
      const cards = container.querySelectorAll("li.card");
      expect(cards.length).toBe(1);
    });

    // Error banner should be displayed
    expect(container.textContent).toContain("Categories could not be loaded");

    // No section headers in flat grid mode
    const sectionHeaders = container.querySelectorAll("h2");
    expect(sectionHeaders.length).toBe(0);
  });

  it("does not show category filter control in no-cache error state", async () => {
    mockMonocleApi({
      getLibrary: vi.fn().mockResolvedValue([
        { id: 1, title: "Game A", platform_id: "steam", platform_game_id: "1", installed_path: null, metadata_json: null },
      ]),
      listCategories: vi.fn().mockRejectedValue(new Error("fail")),
      listMemberships: vi.fn().mockRejectedValue(new Error("fail")),
    });

    const { container } = render(<Library />);

    await waitFor(() => {
      expect(container.querySelectorAll("li.card").length).toBe(1);
    });

    // Category filter should not be shown (it's hidden when categoryError === "no-cache")
    expect(container.textContent).not.toContain("Filter:");
  });
});

// ---------------------------------------------------------------------------
// Requirement 5.11: Stale cache rendering with warning banner
// ---------------------------------------------------------------------------
describe("Requirement 5.11: Stale cache rendering with warning banner", () => {
  it("renders sections from cache and shows stale warning when API fails on subsequent load", async () => {
    const launcherGames = [
      { id: 1, title: "Game One", platform_id: "steam", platform_game_id: "10", installed_path: null, metadata_json: null },
      { id: 2, title: "Game Two", platform_id: "epic", platform_game_id: "20", installed_path: null, metadata_json: null },
    ];
    const categories = [{ id: 1, name: "Action", membership_count: 1 }];
    const memberships = [{ category_id: 1, game_source: "launcher", source_key: "steam:10" }];

    // First render: categories load successfully (populates cache)
    mockMonocleApi({
      getLibrary: vi.fn().mockResolvedValue(launcherGames),
      listCategories: vi.fn().mockResolvedValue(categories),
      listMemberships: vi.fn().mockResolvedValue(memberships),
    });

    const { container, unmount } = render(<Library />);

    // Wait for initial render with sections
    await waitFor(() => {
      const headers = container.querySelectorAll("h2");
      expect(headers.length).toBeGreaterThan(0);
    });

    // Verify initial render has the Action section header
    const headerTexts = Array.from(container.querySelectorAll("h2")).map(h => h.textContent);
    expect(headerTexts.some(t => t?.includes("Action"))).toBe(true);

    unmount();

    // Second render: categories API fails (but cache should still be populated via ref)
    // Since refs are per-component instance, we test the stale path by making APIs fail
    // from the start but with a pre-populated ref. The component uses refs internally,
    // so we need to simulate the scenario differently.
    // The actual stale-cache scenario requires the component to have successfully loaded once.
    // Since we can't preserve refs across unmount/remount, we'll test the actual flow
    // by making the API succeed initially, then fail on a refresh.

    // For this test, we create a scenario where the component has cached data already
    // by modifying the mock mid-flight. We'll use a counter to make the first call succeed
    // and second call fail.
    let callCount = 0;
    const listCategoriesMock = vi.fn().mockImplementation(() => {
      callCount++;
      if (callCount <= 1) return Promise.resolve(categories);
      return Promise.reject(new Error("Network error"));
    });
    let membershipCallCount = 0;
    const listMembershipsMock = vi.fn().mockImplementation(() => {
      membershipCallCount++;
      if (membershipCallCount <= 1) return Promise.resolve(memberships);
      return Promise.reject(new Error("Network error"));
    });

    delete (window as any).monocleApi;
    mockMonocleApi({
      getLibrary: vi.fn().mockResolvedValue(launcherGames),
      listCategories: listCategoriesMock,
      listMemberships: listMembershipsMock,
    });

    // Render fresh — first load succeeds (populates cache ref)
    const { container: container2 } = render(<Library />);

    // Wait for initial render to complete
    await waitFor(() => {
      const headers = container2.querySelectorAll("h2");
      expect(headers.length).toBeGreaterThan(0);
    });

    // Should NOT show stale warning yet
    expect(container2.textContent).not.toContain("The displayed categories may be out of date");

    // Now trigger a refresh — this will use the failing mock (callCount > 1)
    const refreshButton = Array.from(container2.querySelectorAll("button"))
      .find(b => b.textContent === "Refresh Library");
    expect(refreshButton).toBeTruthy();

    // We need to also mock getLinkedAccounts and syncPlatform for the refresh flow
    (window as any).monocleApi.getLinkedAccounts = vi.fn().mockResolvedValue([]);
    (window as any).monocleApi.syncPlatform = vi.fn().mockResolvedValue(undefined);

    refreshButton!.click();

    // Wait for the stale cache warning to appear
    await waitFor(() => {
      expect(container2.textContent).toContain("The displayed categories may be out of date");
    });

    // Sections should still be rendered from cache (Action section still visible)
    const headers2 = Array.from(container2.querySelectorAll("h2")).map(h => h.textContent);
    expect(headers2.some(t => t?.includes("Action"))).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// Requirement 5.10: Zero categories — all games in Uncategorized
// ---------------------------------------------------------------------------
describe("Requirement 5.10: Zero categories — all games in Uncategorized section", () => {
  it("renders all games in the Uncategorized section when zero categories exist", async () => {
    const launcherGames = [
      { id: 1, title: "Game Alpha", platform_id: "steam", platform_game_id: "1", installed_path: null, metadata_json: null },
      { id: 2, title: "Game Beta", platform_id: "epic", platform_game_id: "2", installed_path: null, metadata_json: null },
    ];
    const offlineGames = [
      { id: 1, title: "Game Gamma", path: "C:\\Games\\Gamma", has_capsule: 0 },
    ];

    mockMonocleApi({
      getLibrary: vi.fn().mockResolvedValue(launcherGames),
      getOfflineGames: vi.fn().mockResolvedValue(offlineGames),
      listCategories: vi.fn().mockResolvedValue([]),
      listMemberships: vi.fn().mockResolvedValue([]),
    });

    const { container } = render(<Library />);

    // Wait for cards to render
    await waitFor(() => {
      const cards = container.querySelectorAll("li.card");
      expect(cards.length).toBe(3);
    });

    // Should have exactly one section header: "Uncategorized"
    const headers = Array.from(container.querySelectorAll("h2")).map(h => h.textContent);
    expect(headers.length).toBe(1);
    expect(headers[0]).toContain("Uncategorized");

    // The count in the header should show 3
    expect(headers[0]).toContain("(3)");

    // All game titles should be rendered
    const titles = Array.from(container.querySelectorAll("h3")).map(h => h.textContent);
    expect(titles).toContain("Game Alpha");
    expect(titles).toContain("Game Beta");
    expect(titles).toContain("Game Gamma");
  });

  it("renders no category sections when zero categories exist", async () => {
    mockMonocleApi({
      getLibrary: vi.fn().mockResolvedValue([
        { id: 1, title: "Lonely Game", platform_id: "gog", platform_game_id: "42", installed_path: null, metadata_json: null },
      ]),
      listCategories: vi.fn().mockResolvedValue([]),
      listMemberships: vi.fn().mockResolvedValue([]),
    });

    const { container } = render(<Library />);

    await waitFor(() => {
      expect(container.querySelectorAll("li.card").length).toBe(1);
    });

    // Only Uncategorized header should exist — no named category headers
    const headers = Array.from(container.querySelectorAll("h2")).map(h => h.textContent);
    expect(headers.length).toBe(1);
    expect(headers[0]).toContain("Uncategorized");

    // No other section header should exist
    const nonUncategorized = headers.filter(h => !h?.includes("Uncategorized"));
    expect(nonUncategorized.length).toBe(0);
  });
});

// ---------------------------------------------------------------------------
// Requirement 5.16: Zero games — shows "library holds no games" message
// ---------------------------------------------------------------------------
describe("Requirement 5.16: Zero games — shows empty library message", () => {
  it("shows 'The library holds no games.' when all sources return empty", async () => {
    mockMonocleApi({
      getLibrary: vi.fn().mockResolvedValue([]),
      getOfflineGames: vi.fn().mockResolvedValue([]),
      getInstallEntries: vi.fn().mockResolvedValue([]),
      listCategories: vi.fn().mockResolvedValue([{ id: 1, name: "Action", membership_count: 0 }]),
      listMemberships: vi.fn().mockResolvedValue([]),
    });

    const { container } = render(<Library />);

    await waitFor(() => {
      expect(container.textContent).toContain("The library holds no games.");
    });

    // Should NOT render any section headers
    const headers = container.querySelectorAll("h2");
    expect(headers.length).toBe(0);

    // Should NOT render any game cards
    const cards = container.querySelectorAll("li.card");
    expect(cards.length).toBe(0);
  });

  it("shows empty message even when categories exist but no games are returned", async () => {
    mockMonocleApi({
      getLibrary: vi.fn().mockResolvedValue([]),
      getOfflineGames: vi.fn().mockResolvedValue([]),
      getInstallEntries: vi.fn().mockResolvedValue([]),
      listCategories: vi.fn().mockResolvedValue([
        { id: 1, name: "RPG", membership_count: 0 },
        { id: 2, name: "FPS", membership_count: 0 },
      ]),
      listMemberships: vi.fn().mockResolvedValue([]),
    });

    const { container } = render(<Library />);

    await waitFor(() => {
      expect(container.textContent).toContain("The library holds no games.");
    });

    // No categories rendered since there are no games
    const headers = container.querySelectorAll("h2");
    expect(headers.length).toBe(0);
  });

  it("does not show empty message when at least one game source returns a game", async () => {
    mockMonocleApi({
      getLibrary: vi.fn().mockResolvedValue([]),
      getOfflineGames: vi.fn().mockResolvedValue([
        { id: 1, title: "Some Game", path: "C:\\Games\\One", has_capsule: 0 },
      ]),
      getInstallEntries: vi.fn().mockResolvedValue([]),
      listCategories: vi.fn().mockResolvedValue([]),
      listMemberships: vi.fn().mockResolvedValue([]),
    });

    const { container } = render(<Library />);

    await waitFor(() => {
      expect(container.querySelectorAll("li.card").length).toBe(1);
    });

    // Should NOT show the empty library message
    expect(container.textContent).not.toContain("The library holds no games.");
  });
});
