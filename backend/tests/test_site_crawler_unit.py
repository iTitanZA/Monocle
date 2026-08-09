"""Unit tests for site_crawler module: incremental crawl behavior, error handling, concurrency."""

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from monocle import site_crawler
from monocle.site_cache import count_entries, insert_entries, slug_exists

_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def _make_conn() -> sqlite3.Connection:
    """Create an in-memory SQLite DB with the full schema (includes FitGirl seed)."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    return conn


def _build_listing_html(slugs: list[str]) -> str:
    """Build a FitGirl-style listing page HTML with the given slugs.

    Each slug becomes an <article> with title, thumbnail, and source_url.
    """
    articles = []
    for slug in slugs:
        title = slug.replace("-", " ").title()
        articles.append(
            f'<article>\n'
            f'  <h1 class="entry-title">'
            f'<a href="https://fitgirl-repacks.site/{slug}/">{title}</a></h1>\n'
            f'  <div class="entry-content">'
            f'<p><img src="https://example.com/{slug}.jpg" /></p></div>\n'
            f'</article>'
        )
    return "<html><body>" + "\n".join(articles) + "</body></html>"


def _seed_known_slugs(conn: sqlite3.Connection, slugs: list[str]) -> None:
    """Insert entries into site_cache so they are 'known' slugs."""
    entries = [
        {
            "title": slug.replace("-", " ").title(),
            "thumbnail_url": f"https://example.com/{slug}.jpg",
            "source_url": f"https://fitgirl-repacks.site/{slug}/",
            "slug": slug,
        }
        for slug in slugs
    ]
    if entries:
        insert_entries(conn, "fitgirl", entries, "2024-01-01T00:00:00")


# ---------------------------------------------------------------------------
# Incremental crawl: consecutive known slug threshold
# ---------------------------------------------------------------------------


class TestIncrementalCrawlThreshold:
    """Tests for the consecutive-known-slug stop condition."""

    def test_stops_after_5_consecutive_known_slugs(self):
        """Validates: Requirement 6.2 - Crawler stops after threshold consecutive known slugs."""
        conn = _make_conn()

        # Pre-seed 5 known slugs
        known_slugs = [f"known-game-{i}" for i in range(5)]
        _seed_known_slugs(conn, known_slugs)

        # Page returns exactly those 5 known slugs
        page_html = _build_listing_html(known_slugs)

        with patch("monocle.site_crawler._fetch_page") as mock_fetch, \
             patch("monocle.site_crawler.time.sleep"):
            mock_fetch.return_value = (200, page_html)

            result = site_crawler.incremental_crawl(
                conn, "fitgirl", consecutive_threshold=5
            )

        assert result.success is True
        assert result.stopped_reason == "threshold"
        assert result.entries_added == 0
        # Only fetched 1 page (stopped within it)
        assert result.pages_fetched == 1

    def test_resets_counter_on_unknown_slug(self):
        """Validates: Requirement 6.3 - Counter resets to 0 on unknown slug."""
        conn = _make_conn()

        # Pre-seed some known slugs
        known_slugs = [f"known-{i}" for i in range(4)]
        _seed_known_slugs(conn, known_slugs)

        # Page 1: 4 known, then 1 unknown, then 4 known (should NOT stop)
        # The unknown slug resets the counter, so total consecutive known never reaches 5
        page1_slugs = ["known-0", "known-1", "known-2", "known-3",
                       "brand-new-game",
                       "known-0", "known-1", "known-2", "known-3"]
        page1_html = _build_listing_html(page1_slugs)

        # Page 2: return 404 to end crawl
        call_count = [0]

        def mock_fetch(url):
            call_count[0] += 1
            if call_count[0] == 1:
                return (200, page1_html)
            return (404, "")

        with patch("monocle.site_crawler._fetch_page", side_effect=mock_fetch), \
             patch("monocle.site_crawler.time.sleep"):

            result = site_crawler.incremental_crawl(
                conn, "fitgirl", consecutive_threshold=5
            )

        assert result.success is True
        assert result.stopped_reason == "404"
        # The unknown slug "brand-new-game" should have been inserted
        assert slug_exists(conn, "fitgirl", "brand-new-game") is True


# ---------------------------------------------------------------------------
# Incremental crawl: first-run behavior
# ---------------------------------------------------------------------------


class TestFirstRunCrawl:
    """Tests for first-run (empty cache) crawl behavior."""

    def test_first_run_crawl_fetches_until_404(self):
        """Validates: Requirement 6.4 - First run fetches until 404."""
        conn = _make_conn()

        # Cache is empty so this is a first run
        assert count_entries(conn, "fitgirl") == 0

        page1_html = _build_listing_html(["game-a", "game-b"])
        page2_html = _build_listing_html(["game-c", "game-d"])

        call_count = [0]

        def mock_fetch(url):
            call_count[0] += 1
            if call_count[0] == 1:
                return (200, page1_html)
            elif call_count[0] == 2:
                return (200, page2_html)
            else:
                return (404, "")

        with patch("monocle.site_crawler._fetch_page", side_effect=mock_fetch), \
             patch("monocle.site_crawler.time.sleep"):

            result = site_crawler.incremental_crawl(conn, "fitgirl")

        assert result.success is True
        assert result.stopped_reason == "404"
        assert result.pages_fetched == 2
        assert result.entries_added == 4
        # All 4 games should be in cache
        assert slug_exists(conn, "fitgirl", "game-a") is True
        assert slug_exists(conn, "fitgirl", "game-d") is True


# ---------------------------------------------------------------------------
# Error handling: HTTP 5xx
# ---------------------------------------------------------------------------


class TestCrawlErrorHandling:
    """Tests for error handling during crawl."""

    def test_crawl_stops_on_http_5xx_and_reports_error_with_page(self):
        """Validates: Requirement 6.7 - 5xx stops crawl with error and page number."""
        conn = _make_conn()

        page1_html = _build_listing_html(["game-ok"])

        call_count = [0]

        def mock_fetch(url):
            call_count[0] += 1
            if call_count[0] == 1:
                return (200, page1_html)
            else:
                return (503, "Service Unavailable")

        with patch("monocle.site_crawler._fetch_page", side_effect=mock_fetch), \
             patch("monocle.site_crawler.time.sleep"):

            result = site_crawler.incremental_crawl(conn, "fitgirl")

        assert result.success is False
        assert result.stopped_reason == "error"
        assert "503" in result.error_message
        assert result.failed_page == 2
        # Entries from page 1 should be retained
        assert result.pages_fetched == 1
        assert slug_exists(conn, "fitgirl", "game-ok") is True

    def test_http_404_treated_as_successful_end(self):
        """Validates: Requirement 6.8 - HTTP 404 is a successful end-of-pages."""
        conn = _make_conn()

        page1_html = _build_listing_html(["game-one", "game-two"])

        call_count = [0]

        def mock_fetch(url):
            call_count[0] += 1
            if call_count[0] == 1:
                return (200, page1_html)
            else:
                return (404, "Not Found")

        with patch("monocle.site_crawler._fetch_page", side_effect=mock_fetch), \
             patch("monocle.site_crawler.time.sleep"):

            result = site_crawler.incremental_crawl(conn, "fitgirl")

        assert result.success is True
        assert result.stopped_reason == "404"
        assert result.error_message is None
        assert result.failed_page is None
        assert result.pages_fetched == 1
        assert result.entries_added == 2


# ---------------------------------------------------------------------------
# Concurrency: lock prevents concurrent crawls
# ---------------------------------------------------------------------------


class TestCrawlConcurrency:
    """Tests for concurrent crawl prevention."""

    def test_concurrent_crawl_request_returns_error(self):
        """Validates: Requirement 6.9 - Only one crawl at a time; concurrent returns error."""
        conn = _make_conn()

        # Manually acquire the module-level lock to simulate an ongoing crawl
        acquired = site_crawler._lock.acquire(blocking=False)
        assert acquired is True

        try:
            result = site_crawler.incremental_crawl(conn, "fitgirl")

            assert result.success is False
            assert result.stopped_reason == "error"
            assert "already in progress" in result.error_message
            assert result.pages_fetched == 0
            assert result.entries_added == 0
        finally:
            # Release the lock so other tests aren't affected
            site_crawler._lock.release()


# ---------------------------------------------------------------------------
# Rate limiting: 1-second delay between fetches
# ---------------------------------------------------------------------------


class TestCrawlRateLimiting:
    """Tests for rate limiting between page fetches."""

    def test_1_second_delay_enforced_between_fetches(self):
        """Validates: Requirement 6.9 - 1-second delay between consecutive fetches."""
        conn = _make_conn()

        page1_html = _build_listing_html(["game-1"])
        page2_html = _build_listing_html(["game-2"])

        call_count = [0]

        def mock_fetch(url):
            call_count[0] += 1
            if call_count[0] == 1:
                return (200, page1_html)
            elif call_count[0] == 2:
                return (200, page2_html)
            else:
                return (404, "")

        with patch("monocle.site_crawler._fetch_page", side_effect=mock_fetch), \
             patch("monocle.site_crawler.time.sleep") as mock_sleep:

            result = site_crawler.incremental_crawl(
                conn, "fitgirl", delay_seconds=1.0
            )

        assert result.success is True
        # sleep should have been called between page fetches
        # Page 1 fetched, then sleep, then page 2 fetched, then sleep, then page 3 (404)
        assert mock_sleep.call_count == 2
        # Each call should use the configured delay
        for call in mock_sleep.call_args_list:
            assert call[0][0] == 1.0
