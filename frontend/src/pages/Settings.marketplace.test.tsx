// Feature: marketplace-sites, Task 10.2: Component tests for Settings marketplace section
// **Validates: Requirements 5.1, 5.4, 5.5, 5.6**

import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, act, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import Settings from "./Settings";

function mockMonocleApi(overrides: Partial<typeof window.monocleApi> = {}) {
  const base = {
    discoverPlugins: vi.fn().mockResolvedValue([]),
    getLinkedAccounts: vi.fn().mockResolvedValue([]),
    getSyncStatus: vi.fn().mockResolvedValue({}),
    getInstallFolders: vi.fn().mockResolvedValue([]),
    addInstallFolder: vi.fn().mockResolvedValue(null),
    removeInstallFolder: vi.fn().mockResolvedValue({ ok: true }),
    scanInstallFolders: vi.fn().mockResolvedValue({ scanned: 0, skipped_folders: [], skipped_entries: [], unreadable_ignore_files: [], artwork_failures: [], error: null }),
    getInstallEntries: vi.fn().mockResolvedValue([]),
    fetchInstallArtwork: vi.fn().mockResolvedValue({ updated: 0, overwritten: 0, skipped: 0, failed: 0, total: 0, entries: [], rescan_ok: true, rescan_error: null }),
    getInstallArtworkProgress: vi.fn().mockResolvedValue({ running: false, completed: 0, total: 0 }),
    getLibrary: vi.fn().mockResolvedValue([]),
    launchGame: vi.fn().mockResolvedValue(undefined),
    installGame: vi.fn().mockResolvedValue(undefined),
    syncPlatform: vi.fn().mockResolvedValue(undefined),
    linkSteam: vi.fn().mockResolvedValue(undefined),
    linkEpic: vi.fn().mockResolvedValue(undefined),
    linkGog: vi.fn().mockResolvedValue(undefined),
    unlinkAccount: vi.fn().mockResolvedValue(undefined),
    runPlugin: vi.fn().mockResolvedValue({ platform: "", features: [], status: "" }),
    getDeals: vi.fn().mockResolvedValue([]),
    getStores: vi.fn().mockResolvedValue([]),
    openExternal: vi.fn().mockResolvedValue(undefined),
    getOfflineFolders: vi.fn().mockResolvedValue([]),
    addOfflineFolder: vi.fn().mockResolvedValue(null),
    removeOfflineFolder: vi.fn().mockResolvedValue({ ok: true }),
    scanOfflineGames: vi.fn().mockResolvedValue({ scanned: 0 }),
    getOfflineGames: vi.fn().mockResolvedValue([]),
    openFolderInExplorer: vi.fn().mockResolvedValue(undefined),
    listCategories: vi.fn().mockResolvedValue([]),
    createCategory: vi.fn().mockResolvedValue({ id: 1, name: "Test", membership_count: 0 }),
    renameCategory: vi.fn().mockResolvedValue({ id: 1, name: "Test", membership_count: 0 }),
    deleteCategory: vi.fn().mockResolvedValue({ id: 1, deleted_memberships: 0 }),
    listMemberships: vi.fn().mockResolvedValue([]),
    assignGame: vi.fn().mockResolvedValue({ ok: true }),
    unassignGame: vi.fn().mockResolvedValue({ ok: true }),
    purgeOrphans: vi.fn().mockResolvedValue({ purged: 0 }),
    getMarketplaceSites: vi.fn().mockResolvedValue([]),
    getSiteCacheEntries: vi.fn().mockResolvedValue({ entries: [], has_more: false, total: 0 }),
    crawlSite: vi.fn().mockResolvedValue({ success: true, pages_fetched: 0, entries_added: 0, stopped_reason: "threshold", error_message: null, failed_page: null }),
    clearAndCrawlSite: vi.fn().mockResolvedValue({ success: true, pages_fetched: 0, entries_added: 0, stopped_reason: "threshold", error_message: null, failed_page: null }),
    getCrawlProgress: vi.fn().mockResolvedValue({ running: false, site_id: "", pages_fetched: 0, entries_added: 0, current_page: 0 }),
    quitApp: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
  (window as any).monocleApi = base;
  return base;
}

const FITGIRL_SITE = {
  id: 1,
  site_id: "fitgirl",
  display_name: "FitGirl",
  base_url: "https://fitgirl-repacks.site",
  listing_start_url: "https://fitgirl-repacks.site/?ref=cybrhome",
  pagination_pattern: "https://fitgirl-repacks.site/page/{page}/",
  active: true,
  last_synced_at: null as string | null,
  newest_slug: null as string | null,
};

describe("Settings — Marketplace Sites section", () => {
  afterEach(() => {
    delete (window as any).monocleApi;
    vi.restoreAllMocks();
  });

  it("displays 'Never' when last_synced_at is null (AC 5.1)", async () => {
    mockMonocleApi({
      getMarketplaceSites: vi.fn().mockResolvedValue([{ ...FITGIRL_SITE }]),
    });

    render(<Settings />);

    expect(await screen.findByText(/Never/)).toBeInTheDocument();
  });

  it("disables buttons while a crawl is in progress (AC 5.4)", async () => {
    // Create a crawl promise that doesn't resolve immediately
    let resolveCrawl!: (value: any) => void;
    const crawlPromise = new Promise((resolve) => {
      resolveCrawl = resolve;
    });

    mockMonocleApi({
      getMarketplaceSites: vi.fn().mockResolvedValue([{ ...FITGIRL_SITE }]),
      crawlSite: vi.fn().mockReturnValue(crawlPromise),
      getCrawlProgress: vi.fn().mockResolvedValue({ running: true, site_id: "fitgirl", pages_fetched: 3, entries_added: 40, current_page: 3 }),
    });

    render(<Settings />);

    // Wait for the site to appear
    const fetchBtn = await screen.findByRole("button", { name: /Fetch New Games/i });
    const clearBtn = screen.getByRole("button", { name: /Clear Cache & Re-fetch/i });

    // Both buttons should be enabled initially
    expect(fetchBtn).not.toBeDisabled();
    expect(clearBtn).not.toBeDisabled();

    // Start the crawl (don't await the click since crawl won't resolve)
    await act(async () => {
      fetchBtn.click();
    });

    // Both buttons should now be disabled
    expect(fetchBtn).toBeDisabled();
    expect(clearBtn).toBeDisabled();

    // Cleanup: resolve the promise
    await act(async () => {
      resolveCrawl({ success: true, pages_fetched: 3, entries_added: 40, stopped_reason: "threshold", error_message: null, failed_page: null });
    });
  });

  it("shows progress indicator with page count (AC 5.4)", async () => {
    // Use a deferred crawl so we can observe polling
    let resolveCrawl!: (value: any) => void;
    const crawlPromise = new Promise((resolve) => {
      resolveCrawl = resolve;
    });

    const getCrawlProgressMock = vi.fn().mockResolvedValue({
      running: true,
      site_id: "fitgirl",
      pages_fetched: 5,
      entries_added: 80,
      current_page: 5,
    });

    mockMonocleApi({
      getMarketplaceSites: vi.fn().mockResolvedValue([{ ...FITGIRL_SITE }]),
      crawlSite: vi.fn().mockReturnValue(crawlPromise),
      getCrawlProgress: getCrawlProgressMock,
    });

    render(<Settings />);

    const fetchBtn = await screen.findByRole("button", { name: /Fetch New Games/i });

    // Start the crawl
    await act(async () => {
      fetchBtn.click();
    });

    // The component immediately sets crawling status with pages_fetched: 0
    // so "Pages processed: 0" should be visible initially
    expect(await screen.findByText(/Pages processed: 0/)).toBeInTheDocument();

    // Now simulate the polling interval firing by advancing a real timeout
    // The polling uses setInterval(2000). We need to wait for it to fire.
    // Use waitFor with a reasonable timeout to allow the interval to trigger.
    await waitFor(
      () => {
        expect(screen.getByText(/Pages processed: 5/)).toBeInTheDocument();
      },
      { timeout: 3000 }
    );

    // Cleanup
    await act(async () => {
      resolveCrawl({ success: true, pages_fetched: 5, entries_added: 80, stopped_reason: "threshold", error_message: null, failed_page: null });
    });
  });

  it("displays error message on crawl failure (AC 5.5)", async () => {
    mockMonocleApi({
      getMarketplaceSites: vi.fn().mockResolvedValue([{ ...FITGIRL_SITE }]),
      crawlSite: vi.fn().mockResolvedValue({
        success: false,
        pages_fetched: 3,
        entries_added: 40,
        stopped_reason: "error",
        error_message: "Connection timeout on page 4",
        failed_page: 4,
      }),
      getCrawlProgress: vi.fn().mockResolvedValue({ running: false, site_id: "fitgirl", pages_fetched: 0, entries_added: 0, current_page: 0 }),
    });

    render(<Settings />);

    const fetchBtn = await screen.findByRole("button", { name: /Fetch New Games/i });

    await act(async () => {
      fetchBtn.click();
    });

    // Error should be displayed with the site name and the error message
    expect(await screen.findByText(/FitGirl: Connection timeout on page 4/)).toBeInTheDocument();

    // Buttons should be re-enabled after failure
    expect(screen.getByRole("button", { name: /Fetch New Games/i })).not.toBeDisabled();
    expect(screen.getByRole("button", { name: /Clear Cache & Re-fetch/i })).not.toBeDisabled();
  });

  it("updates Last Fetched timestamp on successful crawl (AC 5.6)", async () => {
    mockMonocleApi({
      getMarketplaceSites: vi.fn().mockResolvedValue([{ ...FITGIRL_SITE }]),
      crawlSite: vi.fn().mockResolvedValue({
        success: true,
        pages_fetched: 10,
        entries_added: 150,
        stopped_reason: "threshold",
        error_message: null,
        failed_page: null,
      }),
      getCrawlProgress: vi.fn().mockResolvedValue({ running: false, site_id: "fitgirl", pages_fetched: 0, entries_added: 0, current_page: 0 }),
    });

    render(<Settings />);

    // Initially should show "Never"
    expect(await screen.findByText(/Never/)).toBeInTheDocument();

    const fetchBtn = screen.getByRole("button", { name: /Fetch New Games/i });

    await act(async () => {
      fetchBtn.click();
    });

    // After successful crawl, "Never" should no longer be present
    await waitFor(() => {
      expect(screen.queryByText(/Never/)).not.toBeInTheDocument();
    });

    // The Last Fetched label should still be present (now with a date)
    expect(screen.getByText(/Last Fetched:/)).toBeInTheDocument();
  });
});
