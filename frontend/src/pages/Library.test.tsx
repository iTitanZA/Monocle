// Feature: install-folder-library, Property 20: The INSTALL badge marks exactly the install cards
// **Validates: Requirements 4.5**
// Feature: install-folder-library, Property 21: Install source failures do not suppress other sources
// **Validates: Requirements 4.10, 4.11**

import { describe, it, expect, vi, afterEach } from "vitest";
import { render } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import * as fc from "fast-check";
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

describe("Property 20: The INSTALL badge marks exactly the install cards", () => {
  afterEach(() => {
    delete (window as any).monocleApi;
    vi.restoreAllMocks();
  });

  it("INSTALL badge appears on every install entry card and on no other card", async () => {
    // Use a fixed set of mixed entries that guarantees representation of all three kinds
    // We use fc.assert with an async property to generate random install entry counts
    await fc.assert(
      fc.asyncProperty(
        // Generate 1-5 install entries
        fc.integer({ min: 1, max: 5 }).chain((count) =>
          fc.tuple(
            ...Array.from({ length: count }, (_, i) =>
              fc.record({
                id: fc.constant(100 + i),
                title: fc.stringOf(fc.char().filter(c => c >= 'a' && c <= 'z'), { minLength: 3, maxLength: 12 }).map(s => `Install_${s}`),
                path: fc.constant(`C:\\Installs\\Game${i}`),
                path_key: fc.constant(`c:\\installs\\game${i}`),
                icon_file: fc.oneof(fc.constant(null), fc.constant("Icon.png")),
                folder_id: fc.constant(1),
                folder_path: fc.constant("C:\\Installs"),
                updated_at: fc.constant("2024-01-01"),
              })
            )
          )
        ),
        async (installEntries) => {
          // Fixed launcher and offline entries (always present)
          const launcherGames = [
            { id: 1, title: "LauncherGame_A", platform_id: "steam", platform_game_id: "123", installed_path: "C:\\Steam\\GameA", metadata_json: null },
          ];
          const offlineGames = [
            { id: 1, title: "OfflineGame_B", path: "C:\\Offline\\GameB", has_capsule: 0 },
          ];

          mockMonocleApi({
            getLibrary: vi.fn().mockResolvedValue(launcherGames),
            getOfflineGames: vi.fn().mockResolvedValue(offlineGames),
            getInstallEntries: vi.fn().mockResolvedValue(installEntries),
          });

          const { container, unmount } = render(<Library />);

          // Wait for the grid to render with all entries
          const totalCards = launcherGames.length + offlineGames.length + installEntries.length;
          await vi.waitFor(() => {
            const cards = container.querySelectorAll("li.card");
            expect(cards.length).toBe(totalCards);
          });

          // Collect all badge texts and their associated card titles
          const cards = container.querySelectorAll("li.card");
          const installBadgeCards: string[] = [];
          const nonInstallBadgeCards: string[] = [];

          cards.forEach((card) => {
            const title = card.querySelector("h3")?.textContent ?? "";
            const badges = card.querySelectorAll("span");
            const badgeTexts = Array.from(badges)
              .map(b => b.textContent)
              .filter(t => t !== null);

            if (badgeTexts.includes("INSTALL")) {
              installBadgeCards.push(title);
            } else {
              nonInstallBadgeCards.push(title);
            }
          });

          // Every install entry must have the INSTALL badge
          const installTitles = installEntries.map(e => e.title);
          for (const title of installTitles) {
            expect(installBadgeCards).toContain(title);
          }

          // Launcher and offline cards must NOT have the INSTALL badge
          expect(nonInstallBadgeCards).toContain("LauncherGame_A");
          expect(nonInstallBadgeCards).toContain("OfflineGame_B");

          // No launcher or offline card should appear in the INSTALL badge list
          expect(installBadgeCards).not.toContain("LauncherGame_A");
          expect(installBadgeCards).not.toContain("OfflineGame_B");

          unmount();
          delete (window as any).monocleApi;
        }
      ),
      { numRuns: 20 }
    );
  });
});


// Feature: install-folder-library, Property 21: Install source failures do not suppress other sources
// **Validates: Requirements 4.10, 4.11**
describe("Property 21: Install source failures do not suppress other sources", () => {
  afterEach(() => {
    delete (window as any).monocleApi;
    vi.restoreAllMocks();
  });

  it("when getInstallEntries rejects, launcher and offline cards still render and an error message appears (AC 4.10)", async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.integer({ min: 1, max: 5 }).chain((launcherCount) =>
          fc.integer({ min: 1, max: 5 }).chain((offlineCount) =>
            fc.tuple(
              fc.constant(
                Array.from({ length: launcherCount }, (_, i) => ({
                  id: i + 1,
                  title: `LauncherGame_${String.fromCharCode(65 + i)}`,
                  platform_id: "steam",
                  platform_game_id: String(100 + i),
                  installed_path: `C:\\Steam\\Game${i}`,
                  metadata_json: null,
                }))
              ),
              fc.constant(
                Array.from({ length: offlineCount }, (_, i) => ({
                  id: i + 1,
                  title: `OfflineGame_${String.fromCharCode(65 + i)}`,
                  path: `C:\\Offline\\Game${i}`,
                  has_capsule: 0,
                }))
              ),
              fc.stringOf(fc.char().filter(c => c >= 'a' && c <= 'z'), { minLength: 3, maxLength: 30 }).map(s => `Error: ${s}`)
            )
          )
        ),
        async ([launcherGames, offlineGames, errorMessage]) => {
          mockMonocleApi({
            getLibrary: vi.fn().mockResolvedValue(launcherGames),
            getOfflineGames: vi.fn().mockResolvedValue(offlineGames),
            getInstallEntries: vi.fn().mockRejectedValue(new Error(errorMessage)),
          });

          const { container, unmount } = render(<Library />);

          const totalExpected = launcherGames.length + offlineGames.length;

          // Wait for cards to render (launcher + offline only, no install cards)
          await vi.waitFor(() => {
            const cards = container.querySelectorAll("li.card");
            expect(cards.length).toBe(totalExpected);
          });

          // Verify every launcher card is rendered
          for (const game of launcherGames) {
            const allHeadings = Array.from(container.querySelectorAll("h3")).map(h => h.textContent);
            expect(allHeadings).toContain(game.title);
          }

          // Verify every offline card is rendered
          for (const game of offlineGames) {
            const allHeadings = Array.from(container.querySelectorAll("h3")).map(h => h.textContent);
            expect(allHeadings).toContain(game.title);
          }

          // Verify the install error message appears
          const errorText = container.textContent ?? "";
          expect(errorText).toContain("Install entries unavailable");

          unmount();
          delete (window as any).monocleApi;
        }
      ),
      { numRuns: 20 }
    );
  });

  it("when getInstallEntries returns empty array without error, no install error message is shown (AC 4.11)", async () => {
    await fc.assert(
      fc.asyncProperty(
        fc.integer({ min: 1, max: 5 }).chain((launcherCount) =>
          fc.integer({ min: 1, max: 5 }).chain((offlineCount) =>
            fc.tuple(
              fc.constant(
                Array.from({ length: launcherCount }, (_, i) => ({
                  id: i + 1,
                  title: `LauncherGame_${String.fromCharCode(65 + i)}`,
                  platform_id: "steam",
                  platform_game_id: String(100 + i),
                  installed_path: `C:\\Steam\\Game${i}`,
                  metadata_json: null,
                }))
              ),
              fc.constant(
                Array.from({ length: offlineCount }, (_, i) => ({
                  id: i + 1,
                  title: `OfflineGame_${String.fromCharCode(65 + i)}`,
                  path: `C:\\Offline\\Game${i}`,
                  has_capsule: 0,
                }))
              )
            )
          )
        ),
        async ([launcherGames, offlineGames]) => {
          mockMonocleApi({
            getLibrary: vi.fn().mockResolvedValue(launcherGames),
            getOfflineGames: vi.fn().mockResolvedValue(offlineGames),
            getInstallEntries: vi.fn().mockResolvedValue([]),
          });

          const { container, unmount } = render(<Library />);

          const totalExpected = launcherGames.length + offlineGames.length;

          // Wait for cards to render (launcher + offline only)
          await vi.waitFor(() => {
            const cards = container.querySelectorAll("li.card");
            expect(cards.length).toBe(totalExpected);
          });

          // Verify every launcher card is rendered
          for (const game of launcherGames) {
            const allHeadings = Array.from(container.querySelectorAll("h3")).map(h => h.textContent);
            expect(allHeadings).toContain(game.title);
          }

          // Verify every offline card is rendered
          for (const game of offlineGames) {
            const allHeadings = Array.from(container.querySelectorAll("h3")).map(h => h.textContent);
            expect(allHeadings).toContain(game.title);
          }

          // Verify NO install error message is shown
          const errorText = container.textContent ?? "";
          expect(errorText).not.toContain("Install entries unavailable");

          unmount();
          delete (window as any).monocleApi;
        }
      ),
      { numRuns: 20 }
    );
  });
});
