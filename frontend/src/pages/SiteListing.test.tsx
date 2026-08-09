import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import SiteListing from "./SiteListing";
import type { SiteCachePage } from "../monocleApi";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function renderWithRouter(siteId = "fitgirl") {
  return render(
    <MemoryRouter initialEntries={[`/marketplace/${siteId}`]}>
      <Routes>
        <Route path="/marketplace/:siteId" element={<SiteListing />} />
      </Routes>
    </MemoryRouter>
  );
}

function mockEntry(overrides: Partial<{ id: number; title: string; thumbnail_url: string | null; source_url: string; slug: string; cached_at: string }> = {}) {
  return {
    id: 1,
    title: "Test Game",
    thumbnail_url: "https://example.com/thumb.jpg",
    source_url: "https://fitgirl-repacks.site/test-game/",
    slug: "test-game",
    cached_at: "2024-01-01T00:00:00",
    ...overrides,
  };
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

describe("SiteListing", () => {
  let mockGetSiteCacheEntries: ReturnType<typeof vi.fn>;
  let mockOpenExternal: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    mockGetSiteCacheEntries = vi.fn();
    mockOpenExternal = vi.fn().mockResolvedValue(undefined);

    (window as any).monocleApi = {
      getSiteCacheEntries: mockGetSiteCacheEntries,
      openExternal: mockOpenExternal,
    };
  });

  afterEach(() => {
    delete (window as any).monocleApi;
  });

  // -------------------------------------------------------------------------
  // 1. Loading state renders loading indicator
  // Validates: Requirement 3.6
  // -------------------------------------------------------------------------
  it("renders loading indicator while fetching entries", () => {
    // Return a promise that never resolves to keep loading state
    mockGetSiteCacheEntries.mockReturnValue(new Promise(() => {}));

    renderWithRouter();

    expect(screen.getByText("Loading…")).toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // 2. Empty state renders "no games available" message
  // Validates: Requirement 3.5
  // -------------------------------------------------------------------------
  it("renders 'No games available' when entries are empty", async () => {
    const emptyPage: SiteCachePage = { entries: [], has_more: false, total: 0 };
    mockGetSiteCacheEntries.mockResolvedValue(emptyPage);

    renderWithRouter();

    await waitFor(() => {
      expect(screen.getByText("No games available")).toBeInTheDocument();
    });
  });

  // -------------------------------------------------------------------------
  // 3. Error state retains existing cards and shows error
  // Validates: Requirement 3.7
  // -------------------------------------------------------------------------
  it("retains existing cards and shows error when second fetch fails", async () => {
    const firstPage: SiteCachePage = {
      entries: [mockEntry({ id: 1, title: "Game One" })],
      has_more: true,
      total: 40,
    };

    // First call succeeds, second call rejects
    mockGetSiteCacheEntries
      .mockResolvedValueOnce(firstPage)
      .mockRejectedValueOnce(new Error("Network error"));

    renderWithRouter();

    // Wait for initial entries to render
    await waitFor(() => {
      expect(screen.getByText("Game One")).toBeInTheDocument();
    });

    // Click Load More to trigger the failing second fetch
    const loadMoreBtn = screen.getByText("Load More");
    await act(async () => {
      fireEvent.click(loadMoreBtn);
    });

    // Existing card should still be visible
    await waitFor(() => {
      expect(screen.getByText("Game One")).toBeInTheDocument();
    });

    // Error message should be displayed
    await waitFor(() => {
      expect(screen.getByText(/Network error/)).toBeInTheDocument();
    });
  });

  // -------------------------------------------------------------------------
  // 4. Title truncation at 100 characters
  // Validates: Requirement 3.1
  // -------------------------------------------------------------------------
  it("truncates titles longer than 100 characters to 97 chars + ellipsis", async () => {
    const longTitle = "A".repeat(120);
    const expectedTruncated = "A".repeat(97) + "...";

    const page: SiteCachePage = {
      entries: [mockEntry({ id: 1, title: longTitle })],
      has_more: false,
      total: 1,
    };
    mockGetSiteCacheEntries.mockResolvedValue(page);

    renderWithRouter();

    await waitFor(() => {
      // The truncated title should appear in the card heading
      const headings = screen.getAllByRole("heading", { level: 3 });
      const titleHeading = headings.find(h => h.textContent === expectedTruncated);
      expect(titleHeading).toBeTruthy();
      // The rendered text should be at most 100 characters
      expect(titleHeading!.textContent!.length).toBeLessThanOrEqual(100);
    });
  });

  it("does not truncate titles at or below 100 characters", async () => {
    const shortTitle = "B".repeat(100);

    const page: SiteCachePage = {
      entries: [mockEntry({ id: 1, title: shortTitle })],
      has_more: false,
      total: 1,
    };
    mockGetSiteCacheEntries.mockResolvedValue(page);

    renderWithRouter();

    await waitFor(() => {
      const headings = screen.getAllByRole("heading", { level: 3 });
      const titleHeading = headings.find(h => h.textContent === shortTitle);
      expect(titleHeading).toBeTruthy();
      // Should be the original title without truncation
      expect(titleHeading!.textContent).toBe(shortTitle);
    });
  });

  // -------------------------------------------------------------------------
  // 5. Card click calls openExternal with correct URL
  // Validates: Requirement 4.1
  // -------------------------------------------------------------------------
  it("calls openExternal with the source URL when a card is clicked", async () => {
    const sourceUrl = "https://fitgirl-repacks.site/some-cool-game/";

    const page: SiteCachePage = {
      entries: [mockEntry({ id: 1, title: "Cool Game", source_url: sourceUrl })],
      has_more: false,
      total: 1,
    };
    mockGetSiteCacheEntries.mockResolvedValue(page);

    renderWithRouter();

    await waitFor(() => {
      expect(screen.getByText("Cool Game")).toBeInTheDocument();
    });

    // Click the card (the li element with class "card")
    const card = screen.getByText("Cool Game").closest("li");
    expect(card).toBeTruthy();

    await act(async () => {
      fireEvent.click(card!);
    });

    expect(mockOpenExternal).toHaveBeenCalledWith(sourceUrl);
    expect(mockOpenExternal).toHaveBeenCalledTimes(1);
  });

  // -------------------------------------------------------------------------
  // 6. Load More button appears when has_more is true
  // Validates: Requirement 3.1
  // -------------------------------------------------------------------------
  it("shows Load More button when has_more is true", async () => {
    const page: SiteCachePage = {
      entries: [
        mockEntry({ id: 1, title: "Game 1" }),
        mockEntry({ id: 2, title: "Game 2", slug: "game-2" }),
      ],
      has_more: true,
      total: 40,
    };
    mockGetSiteCacheEntries.mockResolvedValue(page);

    renderWithRouter();

    await waitFor(() => {
      expect(screen.getByText("Game 1")).toBeInTheDocument();
    });

    expect(screen.getByText("Load More")).toBeInTheDocument();
  });

  it("does not show Load More button when has_more is false", async () => {
    const page: SiteCachePage = {
      entries: [mockEntry({ id: 1, title: "Only Game" })],
      has_more: false,
      total: 1,
    };
    mockGetSiteCacheEntries.mockResolvedValue(page);

    renderWithRouter();

    await waitFor(() => {
      expect(screen.getByText("Only Game")).toBeInTheDocument();
    });

    expect(screen.queryByText("Load More")).not.toBeInTheDocument();
  });
});
