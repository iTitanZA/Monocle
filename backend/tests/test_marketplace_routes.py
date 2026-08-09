"""Integration tests for marketplace sites FastAPI routes.

Tests the /marketplace/sites/* endpoints using FastAPI's TestClient with a
real (temp) database that has the schema loaded and FitGirl seeded.

Requirements satisfied: 3.4, 5.2, 5.3, 9.1
"""

import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from monocle.serve import app
from monocle.db import init_db, get_connection
import monocle.site_crawler as site_crawler_module


@pytest.fixture(autouse=True)
def setup_test_db(tmp_path):
    """Override app.state.db_path with a temp DB for each test."""
    db_path = str(tmp_path / "test.db")
    init_db(db_path)
    app.state.db_path = db_path
    yield db_path
    # Ensure crawl lock is released between tests so background threads
    # from previous tests don't pollute state.
    _wait_for_crawl_lock()


def _wait_for_crawl_lock(timeout: float = 5.0):
    """Wait until the crawl lock is released (background thread finished)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if site_crawler_module._lock.acquire(blocking=False):
            site_crawler_module._lock.release()
            return
        time.sleep(0.05)


@pytest.fixture
def client():
    """Return a TestClient for the FastAPI app."""
    return TestClient(app)


# ---------------------------------------------------------------------------
# GET /marketplace/sites - returns seeded FitGirl config
# ---------------------------------------------------------------------------


class TestListMarketplaceSites:
    def test_returns_200_with_list(self, client):
        resp = client.get("/marketplace/sites")
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)
        assert len(body) >= 1

    def test_contains_fitgirl(self, client):
        resp = client.get("/marketplace/sites")
        assert resp.status_code == 200
        body = resp.json()
        site_ids = [s["site_id"] for s in body]
        assert "fitgirl" in site_ids

    def test_fitgirl_has_expected_fields(self, client):
        resp = client.get("/marketplace/sites")
        body = resp.json()
        fitgirl = next(s for s in body if s["site_id"] == "fitgirl")
        assert fitgirl["display_name"] == "FitGirl"
        assert fitgirl["base_url"] == "https://fitgirl-repacks.site"
        assert "{page}" in fitgirl["pagination_pattern"]
        assert fitgirl["active"] is True


# ---------------------------------------------------------------------------
# GET /marketplace/sites/{site_id} - returns single site
# ---------------------------------------------------------------------------


class TestGetMarketplaceSite:
    def test_fitgirl_returns_200(self, client):
        resp = client.get("/marketplace/sites/fitgirl")
        assert resp.status_code == 200
        body = resp.json()
        assert body["site_id"] == "fitgirl"
        assert body["display_name"] == "FitGirl"
        assert body["base_url"] == "https://fitgirl-repacks.site"
        assert body["active"] is True

    def test_response_includes_all_fields(self, client):
        resp = client.get("/marketplace/sites/fitgirl")
        body = resp.json()
        expected_keys = {
            "id", "site_id", "display_name", "base_url",
            "listing_start_url", "pagination_pattern",
            "active", "last_synced_at", "newest_slug",
        }
        assert expected_keys.issubset(set(body.keys()))


# ---------------------------------------------------------------------------
# GET /marketplace/sites/unknown - returns 404
# ---------------------------------------------------------------------------


class TestGetUnknownSite:
    def test_unknown_site_returns_404(self, client):
        resp = client.get("/marketplace/sites/unknown")
        assert resp.status_code == 404
        body = resp.json()
        assert "detail" in body
        assert "unknown" in body["detail"].lower() or "not found" in body["detail"].lower()

    def test_nonexistent_site_returns_404(self, client):
        resp = client.get("/marketplace/sites/does-not-exist")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /marketplace/sites/fitgirl/entries - returns paginated results
# ---------------------------------------------------------------------------


class TestGetSiteEntries:
    def test_empty_cache_returns_empty_entries(self, client):
        resp = client.get("/marketplace/sites/fitgirl/entries")
        assert resp.status_code == 200
        body = resp.json()
        assert body["entries"] == []
        assert body["has_more"] is False
        assert body["total"] == 0

    def test_with_seeded_entries(self, client, setup_test_db):
        """Insert entries directly and verify paginated retrieval."""
        conn = get_connection(setup_test_db)
        try:
            # Insert 25 entries so we can test pagination
            for i in range(25):
                conn.execute(
                    """
                    INSERT INTO site_cache
                        (site_id, title, thumbnail_url, source_url, slug, cached_at)
                    VALUES (?, ?, ?, ?, ?, datetime('now', ?))
                    """,
                    (
                        "fitgirl",
                        f"Game {i:02d}",
                        f"https://example.com/thumb{i}.jpg",
                        f"https://fitgirl-repacks.site/game-{i:02d}/",
                        f"game-{i:02d}",
                        f"-{i} seconds",
                    ),
                )
            conn.commit()
        finally:
            conn.close()

        # First page (default page_size=20)
        resp = client.get("/marketplace/sites/fitgirl/entries")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["entries"]) == 20
        assert body["has_more"] is True
        assert body["total"] == 25

        # Second page
        resp = client.get("/marketplace/sites/fitgirl/entries?page=2")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["entries"]) == 5
        assert body["has_more"] is False
        assert body["total"] == 25

    def test_custom_page_size(self, client, setup_test_db):
        """Test requesting a custom page_size."""
        conn = get_connection(setup_test_db)
        try:
            for i in range(10):
                conn.execute(
                    """
                    INSERT INTO site_cache
                        (site_id, title, thumbnail_url, source_url, slug, cached_at)
                    VALUES (?, ?, ?, ?, ?, datetime('now', ?))
                    """,
                    (
                        "fitgirl",
                        f"Game {i}",
                        None,
                        f"https://fitgirl-repacks.site/game-{i}/",
                        f"game-{i}",
                        f"-{i} seconds",
                    ),
                )
            conn.commit()
        finally:
            conn.close()

        resp = client.get("/marketplace/sites/fitgirl/entries?page=1&page_size=5")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body["entries"]) == 5
        assert body["has_more"] is True
        assert body["total"] == 10

    def test_entries_include_expected_fields(self, client, setup_test_db):
        """Each entry has the required fields."""
        conn = get_connection(setup_test_db)
        try:
            conn.execute(
                """
                INSERT INTO site_cache
                    (site_id, title, thumbnail_url, source_url, slug, cached_at)
                VALUES (?, ?, ?, ?, ?, datetime('now'))
                """,
                (
                    "fitgirl",
                    "Test Game",
                    "https://example.com/thumb.jpg",
                    "https://fitgirl-repacks.site/test-game/",
                    "test-game",
                ),
            )
            conn.commit()
        finally:
            conn.close()

        resp = client.get("/marketplace/sites/fitgirl/entries")
        body = resp.json()
        entry = body["entries"][0]
        assert "id" in entry
        assert entry["title"] == "Test Game"
        assert entry["thumbnail_url"] == "https://example.com/thumb.jpg"
        assert entry["source_url"] == "https://fitgirl-repacks.site/test-game/"
        assert entry["slug"] == "test-game"
        assert "cached_at" in entry

    def test_unknown_site_returns_404(self, client):
        resp = client.get("/marketplace/sites/unknown/entries")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# POST /marketplace/sites/fitgirl/crawl - starts crawl and returns progress
# ---------------------------------------------------------------------------


# A minimal HTML page that the parser can extract entries from
_FAKE_HTML = """
<html><body>
<article>
  <h1 class="entry-title"><a href="https://fitgirl-repacks.site/test-game-1/">Test Game 1</a></h1>
  <div class="entry-content"><img src="https://example.com/thumb1.jpg" /></div>
</article>
<article>
  <h1 class="entry-title"><a href="https://fitgirl-repacks.site/test-game-2/">Test Game 2</a></h1>
  <div class="entry-content"><img src="https://example.com/thumb2.jpg" /></div>
</article>
</body></html>
"""


class TestCrawlSite:
    def test_crawl_returns_progress(self, client):
        """POST /marketplace/sites/fitgirl/crawl starts a crawl and returns progress."""

        def mock_fetch_page(url, timeout=30):
            # Return 404 immediately so the crawl finishes fast
            return (404, "")

        # Patch must remain active while the background thread executes
        with patch.object(site_crawler_module, "_fetch_page", side_effect=mock_fetch_page):
            resp = client.post("/marketplace/sites/fitgirl/crawl")
            assert resp.status_code == 200
            body = resp.json()
            # The response should include crawl progress fields
            assert "running" in body
            assert "site_id" in body
            assert "pages_fetched" in body
            assert "entries_added" in body
            assert "current_page" in body
            # Wait for the background thread to finish within the patch context
            _wait_for_crawl_lock()

    def test_crawl_with_entries(self, client):
        """Crawl that fetches a page with entries, then hits 404."""
        call_count = {"n": 0}

        def mock_fetch_page(url, timeout=30):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return (200, _FAKE_HTML)
            return (404, "")

        # Keep patches active while background thread runs
        with patch.object(site_crawler_module, "_fetch_page", side_effect=mock_fetch_page), \
             patch.object(site_crawler_module.time, "sleep"):
            resp = client.post("/marketplace/sites/fitgirl/crawl")
            assert resp.status_code == 200
            # Wait for the background thread to complete
            _wait_for_crawl_lock()

        # Verify entries were cached
        entries_resp = client.get("/marketplace/sites/fitgirl/entries")
        assert entries_resp.status_code == 200
        body = entries_resp.json()
        assert body["total"] >= 2

    def test_crawl_unknown_site_returns_404(self, client):
        resp = client.post("/marketplace/sites/unknown/crawl")
        assert resp.status_code == 404

    def test_concurrent_crawl_returns_409(self, client):
        """A second crawl while one is running returns 409."""
        # Acquire the lock manually to simulate a crawl in progress
        acquired = site_crawler_module._lock.acquire(blocking=False)
        assert acquired, "Could not acquire crawl lock for test setup"
        try:
            resp = client.post("/marketplace/sites/fitgirl/crawl")
            assert resp.status_code == 409
            body = resp.json()
            assert "detail" in body
            assert "already" in body["detail"].lower()
        finally:
            site_crawler_module._lock.release()
