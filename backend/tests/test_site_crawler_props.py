# Feature: marketplace-sites, Property 7: Consecutive-slug stop condition
"""Property-based tests for the crawler consecutive-slug stop condition.

**Validates: Requirements 6.2, 6.3**
"""

import sqlite3
from pathlib import Path
from unittest.mock import patch

import hypothesis.strategies as st
from hypothesis import given, settings, assume

from monocle import site_crawler


_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def _fresh_db() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite database seeded from schema.sql."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    return conn


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_fitgirl_html(slugs: list[str]) -> str:
    """Build a FitGirl-style listing HTML page with the given slugs.

    Each slug becomes an <article> element with all required fields so the
    parser will extract it as a valid entry.
    """
    articles = []
    for slug in slugs:
        article = f"""
        <article>
            <h1 class="entry-title">
                <a href="https://fitgirl-repacks.site/{slug}/">{slug.replace('-', ' ').title()}</a>
            </h1>
            <div class="entry-content">
                <img src="https://fitgirl-repacks.site/wp-content/uploads/{slug}.jpg" />
            </div>
        </article>
        """
        articles.append(article)
    return f"<html><body>{''.join(articles)}</body></html>"


def _pre_populate_cache(conn: sqlite3.Connection, site_id: str, slugs: set[str]) -> None:
    """Insert slugs directly into the site_cache so they are 'known'."""
    for slug in slugs:
        conn.execute(
            """
            INSERT OR IGNORE INTO site_cache
                (site_id, title, thumbnail_url, source_url, slug, cached_at)
            VALUES (?, ?, ?, ?, ?, datetime('now'))
            """,
            (site_id, f"Title {slug}", f"https://img/{slug}.jpg",
             f"https://fitgirl-repacks.site/{slug}/", slug),
        )
    conn.commit()


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------


@st.composite
def slug_sequence_across_pages(draw):
    """Generate a sequence of (slug, is_known) entries distributed across pages.

    Returns:
        - entries_per_page: int (how many entries on each page, 1-10)
        - threshold: int (consecutive known slug threshold, 2-8)
        - slug_flags: list of (slug: str, is_known: bool) tuples
            The list length is between threshold and 60 entries.
            At least one sequence of consecutive known slugs of length >= threshold
            exists, so we can verify the crawler stops.
    """
    threshold = draw(st.integers(min_value=2, max_value=8))
    entries_per_page = draw(st.integers(min_value=1, max_value=10))

    # We need at least threshold entries total, and enough to have some
    # unknown slugs before the stopping sequence.
    # Generate a prefix of mixed entries, then the stopping run.
    prefix_len = draw(st.integers(min_value=0, max_value=30))

    prefix_flags: list[bool] = []
    for _ in range(prefix_len):
        is_known = draw(st.booleans())
        prefix_flags.append(is_known)

    # Ensure the prefix doesn't already contain threshold consecutive known slugs
    # by resetting any run that reaches threshold-1 to include an unknown.
    sanitized_prefix: list[bool] = []
    run = 0
    for flag in prefix_flags:
        if flag:
            run += 1
            if run >= threshold:
                # Replace this with unknown to prevent early stopping
                sanitized_prefix.append(False)
                run = 0
            else:
                sanitized_prefix.append(True)
        else:
            run = 0
            sanitized_prefix.append(False)

    # Now append exactly `threshold` known slugs to trigger the stop
    stopping_run = [True] * threshold

    # Optionally add some trailing entries (shouldn't be reached)
    tail_len = draw(st.integers(min_value=0, max_value=10))
    tail_flags = [draw(st.booleans()) for _ in range(tail_len)]

    all_flags = sanitized_prefix + stopping_run + tail_flags

    # Generate unique slugs for each entry
    slug_flags = []
    for i, is_known in enumerate(all_flags):
        slug_flags.append((f"game-{i:04d}", is_known))

    return {
        "entries_per_page": entries_per_page,
        "threshold": threshold,
        "slug_flags": slug_flags,
        "prefix_len": len(sanitized_prefix),
    }


# ---------------------------------------------------------------------------
# Property 7: Consecutive-slug stop condition
# ---------------------------------------------------------------------------


# Feature: marketplace-sites, Property 7: Consecutive-slug stop condition
@settings(max_examples=100)
@given(data=slug_sequence_across_pages())
def test_consecutive_slug_stop_condition(data):
    """For any sequence of parsed entries where each entry's slug either exists
    or does not exist in the current cache, the incremental crawler SHALL stop
    fetching further pages when it encounters `threshold` consecutive entries
    whose slugs already exist in the cache, resetting the counter to zero each
    time an unknown slug is encountered.

    **Validates: Requirements 6.2, 6.3**
    """
    entries_per_page = data["entries_per_page"]
    threshold = data["threshold"]
    slug_flags = data["slug_flags"]
    prefix_len = data["prefix_len"]

    conn = _fresh_db()
    try:
        site_id = "fitgirl"

        # Determine which slugs are "known" (pre-populate them in cache)
        known_slugs = {slug for slug, is_known in slug_flags if is_known}
        _pre_populate_cache(conn, site_id, known_slugs)

        # Split entries into pages
        pages: list[list[str]] = []
        all_slugs = [slug for slug, _ in slug_flags]
        for i in range(0, len(all_slugs), entries_per_page):
            pages.append(all_slugs[i:i + entries_per_page])

        # Determine which page the crawler should stop on.
        # Walk through entries in order, tracking consecutive known count.
        consecutive_known = 0
        stop_entry_index = None
        for i, (slug, is_known) in enumerate(slug_flags):
            if is_known:
                consecutive_known += 1
                if consecutive_known >= threshold:
                    stop_entry_index = i
                    break
            else:
                consecutive_known = 0

        # The stop should occur on the page containing stop_entry_index
        assert stop_entry_index is not None, "Test generation guarantees a stopping point"
        stop_page_num = (stop_entry_index // entries_per_page) + 1  # 1-indexed

        # Track which pages were fetched
        fetched_pages: list[int] = []

        def mock_fetch_page(url: str, timeout: int = 30) -> tuple[int, str]:
            """Mock _fetch_page to return HTML built from our slug sequences."""
            # Extract page number from URL
            # URL format: https://fitgirl-repacks.site/page/{page_num}/
            parts = url.rstrip("/").split("/")
            try:
                page_num = int(parts[-1])
            except (ValueError, IndexError):
                page_num = 1

            fetched_pages.append(page_num)

            # Return the page content or 404 if beyond our data
            page_idx = page_num - 1  # 0-indexed
            if page_idx >= len(pages):
                return (404, "")

            html = _build_fitgirl_html(pages[page_idx])
            return (200, html)

        with patch("monocle.site_crawler._fetch_page", side_effect=mock_fetch_page):
            result = site_crawler.incremental_crawl(
                conn,
                site_id,
                consecutive_threshold=threshold,
                max_pages=500,
                delay_seconds=0.0,  # No delay for testing
            )

        # The crawl should have stopped due to the threshold
        assert result.stopped_reason == "threshold", (
            f"Expected stopped_reason='threshold', got '{result.stopped_reason}'.\n"
            f"  error_message={result.error_message}\n"
            f"  pages_fetched={result.pages_fetched}\n"
            f"  threshold={threshold}, entries_per_page={entries_per_page}\n"
            f"  total entries={len(slug_flags)}, prefix_len={prefix_len}"
        )
        assert result.success is True

        # The crawler should have fetched up to and including the stop page
        assert result.pages_fetched == stop_page_num, (
            f"Expected {stop_page_num} pages fetched, got {result.pages_fetched}.\n"
            f"  stop_entry_index={stop_entry_index}, entries_per_page={entries_per_page}\n"
            f"  fetched_pages={fetched_pages}"
        )

        # Verify that new (unknown) entries before the stop were inserted
        # Count unknown entries that come before the threshold-triggering run
        expected_new_entries = sum(
            1 for slug, is_known in slug_flags[:stop_entry_index + 1]
            if not is_known
        )
        assert result.entries_added == expected_new_entries, (
            f"Expected {expected_new_entries} entries added, got {result.entries_added}.\n"
            f"  slug_flags[:stop+1] unknown count={expected_new_entries}"
        )

    finally:
        conn.close()
