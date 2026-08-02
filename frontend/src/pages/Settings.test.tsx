// Feature: install-folder-library, Task 13.3: Example tests for the Settings section
// **Validates: Requirements 1.13, 1.14, 5.1, 5.7, 5.10**

import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, act } from "@testing-library/react";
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
    ...overrides,
  };
  (window as any).monocleApi = base;
  return base;
}

describe("Settings — Install Folders section", () => {
  afterEach(() => {
    delete (window as any).monocleApi;
    vi.restoreAllMocks();
  });

  it("displays empty-state message when no install folders are configured (AC 1.13)", async () => {
    mockMonocleApi({ getInstallFolders: vi.fn().mockResolvedValue([]) });

    render(<Settings />);

    expect(await screen.findByText("No install folders configured")).toBeInTheDocument();
  });

  it("overwrite checkbox is cleared on mount (AC 5.1)", async () => {
    mockMonocleApi();

    render(<Settings />);

    const checkbox = await screen.findByRole("checkbox", { name: /overwrite existing artwork/i });
    expect(checkbox).not.toBeChecked();
  });

  it("rejected add shows the error reason and leaves the list unchanged (AC 1.14)", async () => {
    mockMonocleApi({
      getInstallFolders: vi.fn().mockResolvedValue([
        { id: 1, path: "C:\\Games\\FolderA", added_at: "2024-01-01" },
      ]),
      addInstallFolder: vi.fn().mockRejectedValue(new Error("Path does not exist: D:\\Bad")),
    });

    render(<Settings />);

    // Wait for the initial folder to render
    expect(await screen.findByText("C:\\Games\\FolderA")).toBeInTheDocument();

    // Click the add button
    const addButton = screen.getByRole("button", { name: /add install folder/i });
    await act(async () => {
      addButton.click();
    });

    // The error message should appear
    expect(await screen.findByText("Path does not exist: D:\\Bad")).toBeInTheDocument();

    // The existing folder should still be displayed (list unchanged)
    expect(screen.getByText("C:\\Games\\FolderA")).toBeInTheDocument();
  });

  it("completed-run summary renders four counts plus failure reasons (AC 5.7)", async () => {
    const report = {
      updated: 3,
      overwritten: 1,
      skipped: 2,
      failed: 2,
      total: 8,
      entries: [
        { id: 1, title: "Game A", status: "updated" as const, reason: null },
        { id: 2, title: "Game B", status: "failed" as const, reason: "no confident match" },
        { id: 3, title: "Game C", status: "failed" as const, reason: "IGDB rate limit exceeded" },
      ],
      rescan_ok: true,
      rescan_error: null,
    };

    mockMonocleApi({
      fetchInstallArtwork: vi.fn().mockResolvedValue(report),
      getInstallArtworkProgress: vi.fn().mockResolvedValue({ running: false, completed: 8, total: 8 }),
    });

    render(<Settings />);

    // Wait for the component to settle
    const fetchBtn = await screen.findByRole("button", { name: /fetch missing artwork/i });

    await act(async () => {
      fetchBtn.click();
    });

    // Wait for report to render
    expect(await screen.findByText(/Updated: 3/)).toBeInTheDocument();

    // Check the four counts
    expect(screen.getByText(/Overwritten: 1/)).toBeInTheDocument();
    expect(screen.getByText(/Skipped: 2/)).toBeInTheDocument();
    expect(screen.getByText(/Failed: 2/)).toBeInTheDocument();

    // Check failure reasons are rendered
    expect(screen.getByText(/Game B/)).toBeInTheDocument();
    expect(screen.getByText(/no confident match/)).toBeInTheDocument();
    expect(screen.getByText(/Game C/)).toBeInTheDocument();
    expect(screen.getByText(/IGDB rate limit exceeded/)).toBeInTheDocument();
  });

  it("displays 'No entry required artwork' when report total is 0 (AC 5.10)", async () => {
    const report = {
      updated: 0,
      overwritten: 0,
      skipped: 0,
      failed: 0,
      total: 0,
      entries: [],
      rescan_ok: true,
      rescan_error: null,
    };

    mockMonocleApi({
      fetchInstallArtwork: vi.fn().mockResolvedValue(report),
      getInstallArtworkProgress: vi.fn().mockResolvedValue({ running: false, completed: 0, total: 0 }),
    });

    render(<Settings />);

    const fetchBtn = await screen.findByRole("button", { name: /fetch missing artwork/i });

    await act(async () => {
      fetchBtn.click();
    });

    expect(await screen.findByText("No entry required artwork")).toBeInTheDocument();
  });
});

describe("Settings — Category Manager delete controls", () => {
  afterEach(() => {
    delete (window as any).monocleApi;
    vi.restoreAllMocks();
  });

  it("displays a delete button for every category including empty ones (AC 3.1)", async () => {
    mockMonocleApi({
      listCategories: vi.fn().mockResolvedValue([
        { id: 1, name: "Shooters", membership_count: 5 },
        { id: 2, name: "Empty Cat", membership_count: 0 },
      ]),
    });

    render(<Settings />);

    // Wait for categories to load
    expect(await screen.findByText(/Shooters/)).toBeInTheDocument();
    expect(screen.getByText(/Empty Cat/)).toBeInTheDocument();

    // Both should have Delete buttons
    const deleteButtons = screen.getAllByRole("button", { name: /delete/i });
    expect(deleteButtons.length).toBeGreaterThanOrEqual(2);
  });

  it("shows confirmation prompt with category name and membership count (AC 3.2)", async () => {
    mockMonocleApi({
      listCategories: vi.fn().mockResolvedValue([
        { id: 1, name: "Simulators", membership_count: 3 },
      ]),
    });

    render(<Settings />);

    // Wait for the category to render
    expect(await screen.findByText(/Simulators/)).toBeInTheDocument();

    // Click delete button
    const deleteBtn = screen.getByRole("button", { name: /delete simulators/i });
    await act(async () => {
      deleteBtn.click();
    });

    // Confirmation prompt should show the category name and membership count
    const dialog = screen.getByRole("dialog");
    expect(dialog).toBeInTheDocument();
    expect(dialog).toHaveTextContent(/Simulators/);
    expect(screen.getByText(/3 memberships/)).toBeInTheDocument();
  });

  it("dismiss closes prompt without sending delete request (AC 3.4)", async () => {
    const api = mockMonocleApi({
      listCategories: vi.fn().mockResolvedValue([
        { id: 1, name: "RPGs", membership_count: 2 },
      ]),
    });

    render(<Settings />);

    expect(await screen.findByText(/RPGs/)).toBeInTheDocument();

    // Open the delete confirmation
    const deleteBtn = screen.getByRole("button", { name: /delete rpgs/i });
    await act(async () => {
      deleteBtn.click();
    });

    expect(screen.getByRole("dialog")).toBeInTheDocument();

    // Click Dismiss
    const dismissBtn = screen.getByRole("button", { name: /dismiss/i });
    await act(async () => {
      dismissBtn.click();
    });

    // Dialog should be closed
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // deleteCategory should NOT have been called
    expect(api.deleteCategory).not.toHaveBeenCalled();

    // Category should still be in the list
    expect(screen.getByText(/RPGs/)).toBeInTheDocument();
  });

  it("confirm sends delete request and removes category from list on success (AC 3.10)", async () => {
    const api = mockMonocleApi({
      listCategories: vi.fn().mockResolvedValue([
        { id: 1, name: "Action", membership_count: 4 },
        { id: 2, name: "Puzzle", membership_count: 1 },
      ]),
      deleteCategory: vi.fn().mockResolvedValue({ id: 1, deleted_memberships: 4 }),
    });

    render(<Settings />);

    expect(await screen.findByText(/Action/)).toBeInTheDocument();

    // Open delete prompt for Action
    const deleteBtn = screen.getByRole("button", { name: /delete action/i });
    await act(async () => {
      deleteBtn.click();
    });

    // Click Confirm
    const confirmBtn = screen.getByRole("button", { name: /confirm/i });
    await act(async () => {
      confirmBtn.click();
    });

    // deleteCategory should have been called with the correct id
    expect(api.deleteCategory).toHaveBeenCalledWith(1);

    // Action should be removed from the list
    expect(screen.queryByText(/Action/)).not.toBeInTheDocument();

    // Puzzle should still be there
    expect(screen.getByText(/Puzzle/)).toBeInTheDocument();
  });

  it("on API error: shows error message and retains category in list (AC 3.11)", async () => {
    mockMonocleApi({
      listCategories: vi.fn().mockResolvedValue([
        { id: 1, name: "Strategy", membership_count: 7 },
      ]),
      deleteCategory: vi.fn().mockRejectedValue(new Error("Category could not be deleted")),
    });

    render(<Settings />);

    expect(await screen.findByText(/Strategy/)).toBeInTheDocument();

    // Open delete prompt
    const deleteBtn = screen.getByRole("button", { name: /delete strategy/i });
    await act(async () => {
      deleteBtn.click();
    });

    // Click Confirm
    const confirmBtn = screen.getByRole("button", { name: /confirm/i });
    await act(async () => {
      confirmBtn.click();
    });

    // Error message should be displayed
    expect(screen.getByText("Category could not be deleted")).toBeInTheDocument();

    // Dialog should still be visible (user can dismiss or retry)
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    // Category should still be in the list after dismissing
    const dismissBtn = screen.getByRole("button", { name: /dismiss/i });
    await act(async () => {
      dismissBtn.click();
    });

    expect(screen.getByText(/Strategy/)).toBeInTheDocument();
  });

  it("shows 0 memberships in prompt for empty categories (AC 3.2)", async () => {
    mockMonocleApi({
      listCategories: vi.fn().mockResolvedValue([
        { id: 1, name: "Empty", membership_count: 0 },
      ]),
    });

    render(<Settings />);

    expect(await screen.findByText(/Empty/)).toBeInTheDocument();

    const deleteBtn = screen.getByRole("button", { name: /delete empty/i });
    await act(async () => {
      deleteBtn.click();
    });

    // Should show "0 memberships"
    expect(screen.getByText(/0 membership/)).toBeInTheDocument();
  });
});
