"""Unit tests for site_cache module: get_entries, insert_entries, slug_exists, clear_cache, pagination."""

import sqlite3
from pathlib import Path

import pytest

from monocle.site_cache import (
    clear_cache,
    count_entries,
    get_entries,
    insert_entries,
    slug_exists,
)

_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def _make_conn() -> sqlite3.Connection:
    """Create an in-memory SQLite DB with the full schema (includes FitGirl seed)."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    return conn


def _sample_entries(count: int) -> list[dict]:
    """Generate a list of sample cache entries."""
    return [
        {
            "title": f"Game Title {i}",
            "thumbnail_url": f"https://example.com/thumb_{i}.jpg",
            "source_url": f"https://fitgirl-repacks.site/game-{i}/",
            "slug": f"game-{i}",
        }
        for i in range(count)
    ]


# ---------------------------------------------------------------------------
# get_entries - unknown site_id
# ---------------------------------------------------------------------------


class TestGetEntriesEmpty:
    """Tests for get_entries on unknown or empty site."""

    def test_get_entries_returns_empty_for_unknown_site_id(self):
        """Validates: Requirement 3.4 - get_entries for a non-existent site returns empty result."""
        conn = _make_conn()

        result = get_entries(conn, "nonexistent_site")

        assert result["entries"] == []
        assert result["has_more"] is False
        assert result["total"] == 0

    def test_get_entries_returns_empty_for_site_with_no_entries(self):
        """Validates: Requirement 3.4 - get_entries for fitgirl with no cached entries."""
        conn = _make_conn()

        result = get_entries(conn, "fitgirl")

        assert result["entries"] == []
        assert result["has_more"] is False
        assert result["total"] == 0


# ---------------------------------------------------------------------------
# insert_entries and get_entries round-trip
# ---------------------------------------------------------------------------


class TestInsertAndGetRoundTrip:
    """Tests for inserting entries and reading them back."""

    def test_insert_and_get_preserves_entry_data(self):
        """Validates: Requirement 7.1 - Round-trip: inserted entries can be retrieved."""
        conn = _make_conn()
        entries = [
            {
                "title": "Elden Ring",
                "thumbnail_url": "https://example.com/elden.jpg",
                "source_url": "https://fitgirl-repacks.site/elden-ring/",
                "slug": "elden-ring",
            },
            {
                "title": "Cyberpunk 2077",
                "thumbnail_url": "https://example.com/cyber.jpg",
                "source_url": "https://fitgirl-repacks.site/cyberpunk-2077/",
                "slug": "cyberpunk-2077",
            },
        ]

        inserted = insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")
        assert inserted == 2

        result = get_entries(conn, "fitgirl")
        assert result["total"] == 2
        assert len(result["entries"]) == 2

        # Entries should be ordered by cached_at DESC (first entry has newest timestamp)
        assert result["entries"][0]["title"] == "Elden Ring"
        assert result["entries"][0]["thumbnail_url"] == "https://example.com/elden.jpg"
        assert result["entries"][0]["source_url"] == "https://fitgirl-repacks.site/elden-ring/"
        assert result["entries"][0]["slug"] == "elden-ring"

        assert result["entries"][1]["title"] == "Cyberpunk 2077"
        assert result["entries"][1]["slug"] == "cyberpunk-2077"

    def test_insert_entries_skips_duplicate_slugs(self):
        """Validates: Requirement 7.1 - Duplicate slugs are silently skipped."""
        conn = _make_conn()
        entries = [
            {
                "title": "Game A",
                "thumbnail_url": None,
                "source_url": "https://fitgirl-repacks.site/game-a/",
                "slug": "game-a",
            },
        ]

        # First insert
        inserted = insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")
        assert inserted == 1

        # Second insert with same slug
        inserted = insert_entries(conn, "fitgirl", entries, "2024-01-15T13:00:00")
        assert inserted == 0

        # Still only 1 entry
        assert count_entries(conn, "fitgirl") == 1

    def test_insert_entries_with_null_thumbnail(self):
        """Validates: Requirement 7.1 - Entries with null thumbnail_url are stored correctly."""
        conn = _make_conn()
        entries = [
            {
                "title": "No Thumb Game",
                "thumbnail_url": None,
                "source_url": "https://fitgirl-repacks.site/no-thumb/",
                "slug": "no-thumb",
            },
        ]

        inserted = insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")
        assert inserted == 1

        result = get_entries(conn, "fitgirl")
        assert result["entries"][0]["thumbnail_url"] is None

    def test_insert_entries_with_empty_list_returns_zero(self):
        """Validates: Requirement 7.1 - Empty entries list inserts nothing."""
        conn = _make_conn()

        inserted = insert_entries(conn, "fitgirl", [], "2024-01-15T12:00:00")
        assert inserted == 0


# ---------------------------------------------------------------------------
# slug_exists
# ---------------------------------------------------------------------------


class TestSlugExists:
    """Tests for slug_exists function."""

    def test_slug_exists_returns_false_before_insert(self):
        """Validates: Requirement 7.1 - slug_exists is False for unknown slugs."""
        conn = _make_conn()

        assert slug_exists(conn, "fitgirl", "nonexistent-slug") is False

    def test_slug_exists_returns_true_after_insert(self):
        """Validates: Requirement 7.1 - slug_exists is True after insertion."""
        conn = _make_conn()
        entries = [
            {
                "title": "Test Game",
                "thumbnail_url": "https://example.com/img.jpg",
                "source_url": "https://fitgirl-repacks.site/test-game/",
                "slug": "test-game",
            },
        ]

        insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")

        assert slug_exists(conn, "fitgirl", "test-game") is True

    def test_slug_exists_is_site_specific(self):
        """Validates: Requirement 7.1 - slug_exists checks are scoped to site_id."""
        conn = _make_conn()

        # Add another site
        conn.execute(
            """INSERT INTO marketplace_sites
               (site_id, display_name, base_url, listing_start_url, pagination_pattern, active)
               VALUES ('dodi', 'DODI', 'https://dodi.example.com',
                       'https://dodi.example.com/start', 'https://dodi.example.com/page/{page}/', 1)"""
        )
        conn.commit()

        entries = [
            {
                "title": "Shared Slug Game",
                "thumbnail_url": None,
                "source_url": "https://fitgirl-repacks.site/shared/",
                "slug": "shared-slug",
            },
        ]
        insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")

        # Slug exists for fitgirl but not for dodi
        assert slug_exists(conn, "fitgirl", "shared-slug") is True
        assert slug_exists(conn, "dodi", "shared-slug") is False


# ---------------------------------------------------------------------------
# clear_cache
# ---------------------------------------------------------------------------


class TestClearCache:
    """Tests for clear_cache function."""

    def test_clear_cache_removes_all_entries_for_site(self):
        """Validates: Requirement 3.4 - clear_cache deletes all entries for a given site."""
        conn = _make_conn()
        entries = _sample_entries(5)

        insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")
        assert count_entries(conn, "fitgirl") == 5

        deleted = clear_cache(conn, "fitgirl")
        assert deleted == 5
        assert count_entries(conn, "fitgirl") == 0

    def test_clear_cache_does_not_affect_other_sites(self):
        """Validates: Requirement 3.4 - clear_cache only removes entries for the specified site."""
        conn = _make_conn()

        # Add another site
        conn.execute(
            """INSERT INTO marketplace_sites
               (site_id, display_name, base_url, listing_start_url, pagination_pattern, active)
               VALUES ('dodi', 'DODI', 'https://dodi.example.com',
                       'https://dodi.example.com/start', 'https://dodi.example.com/page/{page}/', 1)"""
        )
        conn.commit()

        # Insert entries for both sites
        insert_entries(conn, "fitgirl", _sample_entries(3), "2024-01-15T12:00:00")
        dodi_entries = [
            {
                "title": f"DODI Game {i}",
                "thumbnail_url": None,
                "source_url": f"https://dodi.example.com/game-{i}/",
                "slug": f"dodi-game-{i}",
            }
            for i in range(2)
        ]
        insert_entries(conn, "dodi", dodi_entries, "2024-01-15T12:00:00")

        # Clear only fitgirl
        clear_cache(conn, "fitgirl")

        assert count_entries(conn, "fitgirl") == 0
        assert count_entries(conn, "dodi") == 2

    def test_clear_cache_on_empty_site_returns_zero(self):
        """Validates: Requirement 3.4 - clear_cache on site with no entries returns 0."""
        conn = _make_conn()

        deleted = clear_cache(conn, "fitgirl")
        assert deleted == 0


# ---------------------------------------------------------------------------
# Pagination boundary cases
# ---------------------------------------------------------------------------


class TestPaginationBoundaries:
    """Tests for pagination edge cases: last page, beyond last page."""

    def test_last_page_returns_remaining_entries(self):
        """Validates: Requirement 3.4 - Last page returns remaining entries with has_more=False."""
        conn = _make_conn()
        # Insert 25 entries: page_size=20 means page 1 has 20, page 2 has 5
        entries = _sample_entries(25)
        insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")

        result = get_entries(conn, "fitgirl", page=2, page_size=20)

        assert len(result["entries"]) == 5
        assert result["has_more"] is False
        assert result["total"] == 25

    def test_beyond_last_page_returns_empty(self):
        """Validates: Requirement 3.4 - Page beyond available data returns empty list."""
        conn = _make_conn()
        entries = _sample_entries(10)
        insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")

        result = get_entries(conn, "fitgirl", page=5, page_size=20)

        assert result["entries"] == []
        assert result["has_more"] is False
        assert result["total"] == 10

    def test_exact_page_boundary(self):
        """Validates: Requirement 3.4 - Exact multiple of page_size: last page is full, has_more=False."""
        conn = _make_conn()
        # 20 entries with page_size=20: page 1 has 20, page 2 has 0
        entries = _sample_entries(20)
        insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")

        page1 = get_entries(conn, "fitgirl", page=1, page_size=20)
        assert len(page1["entries"]) == 20
        assert page1["has_more"] is False
        assert page1["total"] == 20

        page2 = get_entries(conn, "fitgirl", page=2, page_size=20)
        assert page2["entries"] == []
        assert page2["has_more"] is False

    def test_first_page_with_has_more_true(self):
        """Validates: Requirement 3.4 - First page with more entries available."""
        conn = _make_conn()
        entries = _sample_entries(30)
        insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")

        result = get_entries(conn, "fitgirl", page=1, page_size=20)

        assert len(result["entries"]) == 20
        assert result["has_more"] is True
        assert result["total"] == 30

    def test_single_entry_pagination(self):
        """Validates: Requirement 3.4 - Single entry: page 1 returns it, page 2 is empty."""
        conn = _make_conn()
        entries = _sample_entries(1)
        insert_entries(conn, "fitgirl", entries, "2024-01-15T12:00:00")

        page1 = get_entries(conn, "fitgirl", page=1, page_size=20)
        assert len(page1["entries"]) == 1
        assert page1["has_more"] is False
        assert page1["total"] == 1

        page2 = get_entries(conn, "fitgirl", page=2, page_size=20)
        assert page2["entries"] == []
        assert page2["has_more"] is False
