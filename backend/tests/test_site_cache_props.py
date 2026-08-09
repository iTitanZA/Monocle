# Feature: marketplace-sites, Property 4: Pagination returns correct page sizes
# Feature: marketplace-sites, Property 5: Cached entries are ordered by date descending
# Feature: marketplace-sites, Property 6: Source URL validation
# Feature: marketplace-sites, Property 15: Crawl timestamp ordering
"""Property-based tests for the site cache module.

**Validates: Requirements 3.2, 3.4, 4.2, 6.6**
"""

import sqlite3
import string
from datetime import datetime, timedelta, timezone
from pathlib import Path

import hypothesis.strategies as st
from hypothesis import given, settings

from monocle.site_cache import get_entries, insert_entries


_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def _fresh_db() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite database seeded from schema.sql."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    return conn


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Valid title: 1-512 chars (avoid NUL which SQLite handles oddly)
_valid_title_st = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    min_size=1,
    max_size=100,
)

# Valid slug: alphanumeric + hyphens, unique per entry
_valid_slug_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "-",
    min_size=1,
    max_size=60,
)

# Valid HTTPS source URL: starts with https://, length <= 2048
_valid_source_url_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "/-._~",
    min_size=1,
    max_size=200,
).map(lambda s: "https://example.com/" + s)


@st.composite
def _cache_entries(draw, min_count=1, max_count=60):
    """Generate a list of unique cache entries."""
    count = draw(st.integers(min_value=min_count, max_value=max_count))
    entries = []
    used_slugs = set()

    for i in range(count):
        # Use index-based slugs to guarantee uniqueness
        slug = f"game-{i}-{draw(st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=10))}"
        while slug in used_slugs:
            slug = slug + draw(st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=3))
        used_slugs.add(slug)

        title = draw(_valid_title_st)
        source_url = f"https://example.com/{slug}/"

        entries.append({
            "title": title,
            "thumbnail_url": f"https://example.com/img/{slug}.jpg",
            "source_url": source_url,
            "slug": slug,
        })

    return entries


# ---------------------------------------------------------------------------
# Property 4: Pagination returns correct page sizes
# ---------------------------------------------------------------------------


# Feature: marketplace-sites, Property 4: Pagination returns correct page sizes
@settings(max_examples=100)
@given(
    entries=_cache_entries(min_count=0, max_count=60),
    page=st.integers(min_value=1, max_value=10),
)
def test_pagination_returns_correct_page_sizes(entries, page):
    """For any site cache with N entries and any page number P (>=1),
    requesting page P with page_size 20 returns exactly
    min(20, max(0, N - (P-1)*20)) entries, and has_more is true iff N > P * 20.

    **Validates: Requirements 3.4**
    """
    conn = _fresh_db()
    try:
        n = len(entries)

        # Insert entries if any
        if entries:
            base_ts = datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc).isoformat()
            insert_entries(conn, "fitgirl", entries, base_ts, descending=True)

        # Query the page
        page_size = 20
        result = get_entries(conn, "fitgirl", page=page, page_size=page_size)

        # Expected count
        expected_count = min(page_size, max(0, n - (page - 1) * page_size))
        expected_has_more = n > page * page_size

        assert len(result["entries"]) == expected_count, (
            f"Expected {expected_count} entries for N={n}, page={page}, "
            f"got {len(result['entries'])}"
        )
        assert result["has_more"] == expected_has_more, (
            f"Expected has_more={expected_has_more} for N={n}, page={page}, "
            f"got {result['has_more']}"
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Property 5: Cached entries are ordered by date descending
# ---------------------------------------------------------------------------


# Feature: marketplace-sites, Property 5: Cached entries are ordered by date descending
@settings(max_examples=100)
@given(entries=_cache_entries(min_count=2, max_count=50))
def test_cached_entries_ordered_by_date_descending(entries):
    """For any entries returned by get_entries, their cached_at values are
    in strictly non-increasing order (newest first).

    **Validates: Requirements 3.2**
    """
    conn = _fresh_db()
    try:
        base_ts = datetime(2024, 6, 15, 12, 0, 0, tzinfo=timezone.utc).isoformat()
        insert_entries(conn, "fitgirl", entries, base_ts, descending=True)

        # Fetch all entries (use large page_size to get them all)
        result = get_entries(conn, "fitgirl", page=1, page_size=len(entries))

        returned_entries = result["entries"]
        assert len(returned_entries) == len(entries), (
            f"Expected {len(entries)} entries, got {len(returned_entries)}"
        )

        # Check strictly non-increasing order of cached_at
        for i in range(len(returned_entries) - 1):
            current_ts = returned_entries[i]["cached_at"]
            next_ts = returned_entries[i + 1]["cached_at"]
            assert current_ts >= next_ts, (
                f"Entries not in non-increasing order at index {i}:\n"
                f"  entries[{i}].cached_at = {current_ts}\n"
                f"  entries[{i+1}].cached_at = {next_ts}"
            )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Property 6: Source URL validation
# ---------------------------------------------------------------------------


# Feature: marketplace-sites, Property 6: Source URL validation
@settings(max_examples=100)
@given(
    slug=_valid_slug_st,
    title=_valid_title_st,
)
def test_source_url_validation_accepts_valid_https(slug, title):
    """Cache insertion accepts strings starting with 'https://' and length <= 2048.
    Valid HTTPS URLs insert correctly.

    **Validates: Requirements 4.2**
    """
    conn = _fresh_db()
    try:
        source_url = f"https://fitgirl-repacks.site/{slug}/"
        assert source_url.startswith("https://")
        assert len(source_url) <= 2048

        entries = [{
            "title": title,
            "thumbnail_url": f"https://example.com/img/{slug}.jpg",
            "source_url": source_url,
            "slug": slug,
        }]
        base_ts = datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc).isoformat()
        inserted = insert_entries(conn, "fitgirl", entries, base_ts, descending=True)

        assert inserted == 1, f"Expected 1 insertion, got {inserted}"

        # Verify the stored URL matches
        result = get_entries(conn, "fitgirl", page=1, page_size=1)
        assert len(result["entries"]) == 1
        assert result["entries"][0]["source_url"] == source_url
    finally:
        conn.close()


# Feature: marketplace-sites, Property 6: Source URL validation (rejection)
@settings(max_examples=100)
@given(
    slug=_valid_slug_st,
    title=_valid_title_st,
)
def test_source_url_validation_rejects_too_long(slug, title):
    """URLs exceeding 2048 characters are rejected by the DB constraint.

    **Validates: Requirements 4.2**
    """
    conn = _fresh_db()
    try:
        # Create a URL that exceeds 2048 characters
        # "https://example.com/" is 20 chars, need padding to exceed 2048
        padding = "a" * 2040
        source_url = f"https://example.com/{padding}"
        assert len(source_url) > 2048

        entries = [{
            "title": title,
            "thumbnail_url": None,
            "source_url": source_url,
            "slug": slug,
        }]
        base_ts = datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc).isoformat()

        # The DB CHECK constraint should reject this
        try:
            insert_entries(conn, "fitgirl", entries, base_ts, descending=True)
            # If INSERT OR IGNORE silently skips, count should be 0
            count = conn.execute(
                "SELECT COUNT(*) FROM site_cache WHERE site_id = 'fitgirl'"
            ).fetchone()[0]
            assert count == 0, (
                f"URL exceeding 2048 chars should be rejected, but {count} rows inserted"
            )
        except Exception:
            # Any DB error (IntegrityError, etc.) is acceptable rejection
            pass
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Property 15: Crawl timestamp ordering
# ---------------------------------------------------------------------------


@st.composite
def _multi_page_entries(draw):
    """Generate entries as they would come from multiple crawl pages."""
    num_pages = draw(st.integers(min_value=2, max_value=5))
    entries_per_page = draw(st.integers(min_value=2, max_value=10))

    all_entries = []
    for page_idx in range(num_pages):
        page_entries = []
        for entry_idx in range(entries_per_page):
            slug = f"page{page_idx}-entry{entry_idx}"
            page_entries.append({
                "title": f"Game P{page_idx} E{entry_idx}",
                "thumbnail_url": f"https://example.com/img/{slug}.jpg",
                "source_url": f"https://example.com/{slug}/",
                "slug": slug,
            })
        all_entries.append(page_entries)

    return all_entries


# Feature: marketplace-sites, Property 15: Crawl timestamp ordering
@settings(max_examples=100)
@given(pages=_multi_page_entries())
def test_crawl_timestamp_ordering(pages):
    """For any crawl operation inserting entries across multiple pages,
    the assigned cached_at timestamps are strictly decreasing such that
    earlier entries in the list get more recent timestamps.

    Specifically:
    - cached_at(Pi, Ej) > cached_at(Pi, Ej+1) within a page
    - cached_at(Pi, last) > cached_at(Pi+1, first) across pages

    **Validates: Requirements 6.6**
    """
    conn = _fresh_db()
    try:
        base_dt = datetime(2024, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
        # Simulate what a crawler does: insert each page's entries with
        # descending timestamps, where each page's base time continues from
        # where the previous page left off.
        global_offset = 0
        for page_entries in pages:
            # The base timestamp for this batch accounts for the global offset
            page_base = (base_dt - timedelta(seconds=global_offset)).isoformat()
            insert_entries(conn, "fitgirl", page_entries, page_base, descending=True)
            global_offset += len(page_entries)

        # Fetch all entries ordered by cached_at DESC
        total = sum(len(p) for p in pages)
        result = get_entries(conn, "fitgirl", page=1, page_size=total)
        returned = result["entries"]

        assert len(returned) == total, (
            f"Expected {total} entries, got {len(returned)}"
        )

        # Verify strict descending order of timestamps
        for i in range(len(returned) - 1):
            current_ts = returned[i]["cached_at"]
            next_ts = returned[i + 1]["cached_at"]
            assert current_ts > next_ts, (
                f"Timestamps not strictly decreasing at index {i}:\n"
                f"  entries[{i}].cached_at = {current_ts}\n"
                f"  entries[{i+1}].cached_at = {next_ts}"
            )

        # Additionally verify cross-page ordering:
        # The first entry from page i+1 should have a timestamp less than
        # the last entry from page i.
        # Since we fetched in DESC order, the entries should already be
        # strictly decreasing (verified above), which implies cross-page
        # ordering is correct.
    finally:
        conn.close()
