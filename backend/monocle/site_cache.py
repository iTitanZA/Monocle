"""Site cache: SQLite operations for cached game listings."""

import sqlite3
from datetime import datetime, timedelta, timezone


# ---------------------------------------------------------------------------
# Query operations
# ---------------------------------------------------------------------------


def get_entries(
    conn: sqlite3.Connection,
    site_id: str,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """Return paginated cache entries for a site.

    Returns: {entries: [...], has_more: bool, total: int}
    Entries ordered by cached_at DESC (newest first).
    Each entry: {id, title, thumbnail_url, source_url, slug, cached_at}
    """
    # Get total count
    total = count_entries(conn, site_id)

    # Calculate offset
    offset = (page - 1) * page_size

    cursor = conn.execute(
        """
        SELECT id, title, thumbnail_url, source_url, slug, cached_at
        FROM site_cache
        WHERE site_id = ?
        ORDER BY cached_at DESC
        LIMIT ? OFFSET ?
        """,
        (site_id, page_size, offset),
    )

    entries = [
        {
            "id": row[0],
            "title": row[1],
            "thumbnail_url": row[2],
            "source_url": row[3],
            "slug": row[4],
            "cached_at": row[5],
        }
        for row in cursor.fetchall()
    ]

    has_more = total > page * page_size

    return {
        "entries": entries,
        "has_more": has_more,
        "total": total,
    }


# ---------------------------------------------------------------------------
# Insertion
# ---------------------------------------------------------------------------


def insert_entries(
    conn: sqlite3.Connection,
    site_id: str,
    entries: list[dict],
    base_timestamp: str,
    descending: bool = True,
) -> int:
    """Batch insert entries with descending timestamps.

    Each entry in the list should be a dict with:
        {title, thumbnail_url, source_url, slug}

    Assigns cached_at timestamps in descending order so that the first entry
    gets the most recent timestamp. The formula:
        cached_at = base_timestamp - offset seconds
    where offset increases by 1 for each successive entry.

    Uses INSERT OR IGNORE to skip duplicates (unique constraint on site_id + slug).

    Args:
        conn: SQLite connection
        site_id: The site identifier
        entries: List of entry dicts
        base_timestamp: ISO format UTC timestamp string (the base time)
        descending: If True, timestamps decrease for later entries (default)

    Returns:
        Number of entries actually inserted (skipping duplicates).
    """
    if not entries:
        return 0

    base_dt = datetime.fromisoformat(base_timestamp)
    inserted = 0

    for i, entry in enumerate(entries):
        if descending:
            offset = timedelta(seconds=i)
            cached_at = (base_dt - offset).isoformat()
        else:
            offset = timedelta(seconds=i)
            cached_at = (base_dt + offset).isoformat()

        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO site_cache
                (site_id, title, thumbnail_url, source_url, slug, cached_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                site_id,
                entry["title"],
                entry.get("thumbnail_url"),
                entry["source_url"],
                entry["slug"],
                cached_at,
            ),
        )
        if cursor.rowcount > 0:
            inserted += 1

    conn.commit()
    return inserted


# ---------------------------------------------------------------------------
# Existence check
# ---------------------------------------------------------------------------


def slug_exists(conn: sqlite3.Connection, site_id: str, slug: str) -> bool:
    """Check if a slug already exists in the cache for this site."""
    row = conn.execute(
        """
        SELECT 1 FROM site_cache
        WHERE site_id = ? AND slug = ?
        LIMIT 1
        """,
        (site_id, slug),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# Cache management
# ---------------------------------------------------------------------------


def clear_cache(conn: sqlite3.Connection, site_id: str) -> int:
    """Delete all cache entries for a site. Returns count deleted."""
    cursor = conn.execute(
        "DELETE FROM site_cache WHERE site_id = ?",
        (site_id,),
    )
    conn.commit()
    return cursor.rowcount


def count_entries(conn: sqlite3.Connection, site_id: str) -> int:
    """Return total number of cached entries for a site."""
    row = conn.execute(
        "SELECT COUNT(*) FROM site_cache WHERE site_id = ?",
        (site_id,),
    ).fetchone()
    return row[0]
