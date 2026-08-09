"""Site crawler: fetches and caches game listings from marketplace sites."""

import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

import requests

from monocle import HTTP_HEADERS, marketplace_sites, site_cache, site_parser


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class CrawlProgress:
    running: bool
    site_id: str
    pages_fetched: int
    entries_added: int
    current_page: int


@dataclass
class CrawlResult:
    success: bool
    pages_fetched: int
    entries_added: int
    stopped_reason: str  # "threshold", "404", "empty_page", "error", "max_pages"
    error_message: Optional[str]
    failed_page: Optional[int]


# ---------------------------------------------------------------------------
# Module-level state
# ---------------------------------------------------------------------------

_progress: CrawlProgress = CrawlProgress(
    running=False, site_id="", pages_fetched=0, entries_added=0, current_page=0
)

_lock: threading.Lock = threading.Lock()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_progress() -> dict:
    """Return current crawl progress as a dict."""
    return asdict(_progress)


def incremental_crawl(
    conn: sqlite3.Connection,
    site_id: str,
    consecutive_threshold: int = 5,
    max_pages: int = 500,
    delay_seconds: float = 1.0,
) -> CrawlResult:
    """Perform an incremental crawl for the given site.

    Stops when consecutive_threshold known slugs are encountered.
    On first run (empty cache), fetches until 404/empty/max.
    """
    global _progress

    if not _lock.acquire(blocking=False):
        return CrawlResult(
            success=False,
            pages_fetched=0,
            entries_added=0,
            stopped_reason="error",
            error_message="A crawl is already in progress",
            failed_page=None,
        )

    try:
        site = marketplace_sites.get_site(conn, site_id)
        if site is None:
            return CrawlResult(
                success=False,
                pages_fetched=0,
                entries_added=0,
                stopped_reason="error",
                error_message=f"Site '{site_id}' not found",
                failed_page=None,
            )

        # Determine if this is a first run (empty cache)
        is_first_run = site_cache.count_entries(conn, site_id) == 0

        _progress = CrawlProgress(
            running=True, site_id=site_id, pages_fetched=0, entries_added=0, current_page=0
        )

        pagination_pattern = site["pagination_pattern"]
        consecutive_known = 0
        total_pages_fetched = 0
        total_entries_added = 0
        newest_slug: Optional[str] = None

        for page_num in range(1, max_pages + 1):
            _progress.current_page = page_num

            url = marketplace_sites.build_page_url(pagination_pattern, page_num)

            # Fetch page
            try:
                status_code, body = _fetch_page(url)
            except Exception as e:
                _progress.running = False
                return CrawlResult(
                    success=False,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="error",
                    error_message=str(e),
                    failed_page=page_num,
                )

            # Handle HTTP status codes
            if status_code == 404:
                _progress.pages_fetched = total_pages_fetched
                _progress.running = False
                # Update sync metadata on success
                _update_sync(conn, site_id, newest_slug)
                return CrawlResult(
                    success=True,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="404",
                    error_message=None,
                    failed_page=None,
                )

            if status_code >= 500:
                _progress.running = False
                return CrawlResult(
                    success=False,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="error",
                    error_message=f"HTTP {status_code} on page {page_num}",
                    failed_page=page_num,
                )

            if status_code != 200:
                _progress.running = False
                return CrawlResult(
                    success=False,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="error",
                    error_message=f"HTTP {status_code} on page {page_num}",
                    failed_page=page_num,
                )

            # Parse the page
            parsed_entries = site_parser.parse_fitgirl_listing(body)
            total_pages_fetched += 1
            _progress.pages_fetched = total_pages_fetched

            # Empty page = end of content
            if not parsed_entries:
                _progress.running = False
                _update_sync(conn, site_id, newest_slug)
                return CrawlResult(
                    success=True,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="empty_page",
                    error_message=None,
                    failed_page=None,
                )

            # Process entries
            entries_to_insert: list[dict] = []

            for entry in parsed_entries:
                if not entry.source_url:
                    continue

                slug = _slug_from_url(entry.source_url)
                if not slug:
                    continue

                # Track newest slug (first entry on page 1)
                if newest_slug is None:
                    newest_slug = slug

                if site_cache.slug_exists(conn, site_id, slug):
                    consecutive_known += 1
                    # Check threshold (only on non-first-run)
                    if not is_first_run and consecutive_known >= consecutive_threshold:
                        # Insert any pending entries before stopping
                        if entries_to_insert:
                            base_ts = datetime.now(timezone.utc).isoformat()
                            inserted = site_cache.insert_entries(
                                conn, site_id, entries_to_insert, base_ts
                            )
                            total_entries_added += inserted
                            _progress.entries_added = total_entries_added

                        _progress.running = False
                        _update_sync(conn, site_id, newest_slug)
                        return CrawlResult(
                            success=True,
                            pages_fetched=total_pages_fetched,
                            entries_added=total_entries_added,
                            stopped_reason="threshold",
                            error_message=None,
                            failed_page=None,
                        )
                else:
                    consecutive_known = 0
                    entries_to_insert.append(
                        {
                            "title": entry.title,
                            "thumbnail_url": entry.thumbnail_url,
                            "source_url": entry.source_url,
                            "slug": slug,
                        }
                    )

            # Insert collected entries for this page
            if entries_to_insert:
                base_ts = datetime.now(timezone.utc).isoformat()
                inserted = site_cache.insert_entries(
                    conn, site_id, entries_to_insert, base_ts
                )
                total_entries_added += inserted
                _progress.entries_added = total_entries_added

            # Delay between requests
            if page_num < max_pages:
                time.sleep(delay_seconds)

        # Reached max pages
        _progress.running = False
        _update_sync(conn, site_id, newest_slug)
        return CrawlResult(
            success=True,
            pages_fetched=total_pages_fetched,
            entries_added=total_entries_added,
            stopped_reason="max_pages",
            error_message=None,
            failed_page=None,
        )

    finally:
        _progress.running = False
        _lock.release()


def full_crawl(
    conn: sqlite3.Connection,
    site_id: str,
    max_pages: int = 1000,
    delay_seconds: float = 1.0,
) -> CrawlResult:
    """Delete all cache entries for the site, then crawl the A-Z listing.

    For FitGirl, uses the /all-my-repacks-a-z/ page which has all entries
    in a compact list format (no thumbnails but complete coverage).
    Falls back to regular pagination for other sites.
    """
    global _progress

    if not _lock.acquire(blocking=False):
        return CrawlResult(
            success=False,
            pages_fetched=0,
            entries_added=0,
            stopped_reason="error",
            error_message="A crawl is already in progress",
            failed_page=None,
        )

    try:
        site = marketplace_sites.get_site(conn, site_id)
        if site is None:
            return CrawlResult(
                success=False,
                pages_fetched=0,
                entries_added=0,
                stopped_reason="error",
                error_message=f"Site '{site_id}' not found",
                failed_page=None,
            )

        # Clear cache first
        try:
            site_cache.clear_cache(conn, site_id)
        except Exception as e:
            return CrawlResult(
                success=False,
                pages_fetched=0,
                entries_added=0,
                stopped_reason="error",
                error_message=f"Failed to clear cache: {e}",
                failed_page=None,
            )

        _progress = CrawlProgress(
            running=True, site_id=site_id, pages_fetched=0, entries_added=0, current_page=0
        )

        # Use regular blog pagination for all sites (includes thumbnails)
        az_pattern = site["pagination_pattern"]

        total_pages_fetched = 0
        total_entries_added = 0
        newest_slug: Optional[str] = None

        for page_num in range(1, max_pages + 1):
            _progress.current_page = page_num

            url = marketplace_sites.build_page_url(az_pattern, page_num)

            # Fetch page
            try:
                status_code, body = _fetch_page(url)
            except Exception as e:
                _progress.running = False
                return CrawlResult(
                    success=False,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="error",
                    error_message=str(e),
                    failed_page=page_num,
                )

            # Handle HTTP status codes
            if status_code == 404:
                _progress.pages_fetched = total_pages_fetched
                _progress.running = False
                _update_sync(conn, site_id, newest_slug)
                return CrawlResult(
                    success=True,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="404",
                    error_message=None,
                    failed_page=None,
                )

            if status_code >= 500:
                _progress.running = False
                return CrawlResult(
                    success=False,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="error",
                    error_message=f"HTTP {status_code} on page {page_num}",
                    failed_page=page_num,
                )

            if status_code != 200:
                _progress.running = False
                return CrawlResult(
                    success=False,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="error",
                    error_message=f"HTTP {status_code} on page {page_num}",
                    failed_page=page_num,
                )

            # Parse the page
            parsed_entries = site_parser.parse_fitgirl_listing(body)
            total_pages_fetched += 1
            _progress.pages_fetched = total_pages_fetched

            # Empty page = end of content
            if not parsed_entries:
                _progress.running = False
                _update_sync(conn, site_id, newest_slug)
                return CrawlResult(
                    success=True,
                    pages_fetched=total_pages_fetched,
                    entries_added=total_entries_added,
                    stopped_reason="empty_page",
                    error_message=None,
                    failed_page=None,
                )

            # Build entries for insertion
            entries_to_insert: list[dict] = []
            for entry in parsed_entries:
                if not entry.source_url:
                    continue

                slug = _slug_from_url(entry.source_url)
                if not slug:
                    continue

                if newest_slug is None:
                    newest_slug = slug

                entries_to_insert.append(
                    {
                        "title": entry.title,
                        "thumbnail_url": entry.thumbnail_url or None,
                        "source_url": entry.source_url,
                        "slug": slug,
                    }
                )

            # Insert entries for this page
            if entries_to_insert:
                base_ts = datetime.now(timezone.utc).isoformat()
                inserted = site_cache.insert_entries(
                    conn, site_id, entries_to_insert, base_ts
                )
                total_entries_added += inserted
                _progress.entries_added = total_entries_added

            # Delay between requests
            if page_num < max_pages:
                time.sleep(delay_seconds)

        # Reached max pages
        _progress.running = False
        _update_sync(conn, site_id, newest_slug)
        return CrawlResult(
            success=True,
            pages_fetched=total_pages_fetched,
            entries_added=total_entries_added,
            stopped_reason="max_pages",
            error_message=None,
            failed_page=None,
        )

    finally:
        _progress.running = False
        _lock.release()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _fetch_page(url: str, timeout: int = 30) -> tuple[int, str]:
    """HTTP GET a page. Returns (status_code, body_text).

    Raises on network error or timeout.
    """
    response = requests.get(url, headers=HTTP_HEADERS, timeout=timeout)
    return response.status_code, response.text


def _slug_from_url(url: str) -> str:
    """Extract the slug (path component) from a game page URL.

    Example:
        "https://fitgirl-repacks.site/game-title/" -> "game-title"
        "https://fitgirl-repacks.site/shards-of-order/" -> "shards-of-order"
    """
    parsed = urlparse(url)
    path = parsed.path.strip("/")
    # Take the last non-empty path segment as the slug
    segments = [s for s in path.split("/") if s]
    if segments:
        return segments[-1]
    return ""


def _update_sync(
    conn: sqlite3.Connection, site_id: str, newest_slug: Optional[str]
) -> None:
    """Update site sync metadata after a successful crawl."""
    now = datetime.now(timezone.utc).isoformat()
    marketplace_sites.update_site_sync(conn, site_id, now, newest_slug)
