"""Marketplace site registry: manages site configurations in SQLite."""

import sqlite3
from typing import Optional


# ---------------------------------------------------------------------------
# Default site configuration
# ---------------------------------------------------------------------------

_FITGIRL_CONFIG = {
    "site_id": "fitgirl",
    "display_name": "FitGirl",
    "base_url": "https://fitgirl-repacks.site",
    "listing_start_url": "https://fitgirl-repacks.site/?ref=cybrhome",
    "pagination_pattern": "https://fitgirl-repacks.site/page/{page}/",
    "active": 1,
}


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def seed_default_sites(conn: sqlite3.Connection) -> None:
    """Insert default site configs (FitGirl) if not already present.

    Called during init_db startup. Idempotent via INSERT OR IGNORE.
    """
    conn.execute(
        """
        INSERT OR IGNORE INTO marketplace_sites
            (site_id, display_name, base_url, listing_start_url, pagination_pattern, active)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            _FITGIRL_CONFIG["site_id"],
            _FITGIRL_CONFIG["display_name"],
            _FITGIRL_CONFIG["base_url"],
            _FITGIRL_CONFIG["listing_start_url"],
            _FITGIRL_CONFIG["pagination_pattern"],
            _FITGIRL_CONFIG["active"],
        ),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Query operations
# ---------------------------------------------------------------------------


def list_sites(conn: sqlite3.Connection, active_only: bool = True) -> list[dict]:
    """Return site configs ordered by display_name.

    Each dict: {id, site_id, display_name, base_url, listing_start_url,
                pagination_pattern, active, last_synced_at, newest_slug}
    """
    if active_only:
        cursor = conn.execute(
            """
            SELECT id, site_id, display_name, base_url, listing_start_url,
                   pagination_pattern, active, last_synced_at, newest_slug
            FROM marketplace_sites
            WHERE active = 1
            ORDER BY display_name ASC
            """
        )
    else:
        cursor = conn.execute(
            """
            SELECT id, site_id, display_name, base_url, listing_start_url,
                   pagination_pattern, active, last_synced_at, newest_slug
            FROM marketplace_sites
            ORDER BY display_name ASC
            """
        )

    return [
        {
            "id": row[0],
            "site_id": row[1],
            "display_name": row[2],
            "base_url": row[3],
            "listing_start_url": row[4],
            "pagination_pattern": row[5],
            "active": bool(row[6]),
            "last_synced_at": row[7],
            "newest_slug": row[8],
        }
        for row in cursor.fetchall()
    ]


def get_site(conn: sqlite3.Connection, site_id: str) -> Optional[dict]:
    """Return a single site config by site_id, or None."""
    row = conn.execute(
        """
        SELECT id, site_id, display_name, base_url, listing_start_url,
               pagination_pattern, active, last_synced_at, newest_slug
        FROM marketplace_sites
        WHERE site_id = ?
        """,
        (site_id,),
    ).fetchone()

    if row is None:
        return None

    return {
        "id": row[0],
        "site_id": row[1],
        "display_name": row[2],
        "base_url": row[3],
        "listing_start_url": row[4],
        "pagination_pattern": row[5],
        "active": bool(row[6]),
        "last_synced_at": row[7],
        "newest_slug": row[8],
    }


# ---------------------------------------------------------------------------
# Mutation operations
# ---------------------------------------------------------------------------


def add_site(
    conn: sqlite3.Connection,
    site_id: str,
    display_name: str,
    base_url: str,
    listing_start_url: str,
    pagination_pattern: str,
) -> dict:
    """Add a new site config. Raises ValueError on validation failure.

    Returns:
      A dict with the created site configuration fields.

    Raises:
      ValueError: If validation fails (invalid lengths, missing placeholder, etc.)
    """
    errors = validate_site_config(
        site_id, display_name, base_url, listing_start_url, pagination_pattern
    )
    if errors:
        raise ValueError(
            f"Site config validation failed: {'; '.join(errors)}"
        )

    # Check uniqueness
    existing = conn.execute(
        "SELECT site_id FROM marketplace_sites WHERE site_id = ?", (site_id,)
    ).fetchone()
    if existing is not None:
        raise ValueError(
            f"Site with identifier '{site_id}' already exists"
        )

    cursor = conn.execute(
        """
        INSERT INTO marketplace_sites
            (site_id, display_name, base_url, listing_start_url, pagination_pattern, active)
        VALUES (?, ?, ?, ?, ?, 1)
        """,
        (site_id, display_name, base_url, listing_start_url, pagination_pattern),
    )
    conn.commit()

    return {
        "id": cursor.lastrowid,
        "site_id": site_id,
        "display_name": display_name,
        "base_url": base_url,
        "listing_start_url": listing_start_url,
        "pagination_pattern": pagination_pattern,
        "active": True,
        "last_synced_at": None,
        "newest_slug": None,
    }


def update_site_sync(
    conn: sqlite3.Connection,
    site_id: str,
    last_synced_at: str,
    newest_slug: Optional[str],
) -> None:
    """Update sync metadata after a successful crawl."""
    conn.execute(
        """
        UPDATE marketplace_sites
        SET last_synced_at = ?, newest_slug = ?
        WHERE site_id = ?
        """,
        (last_synced_at, newest_slug, site_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_site_config(
    site_id: str,
    display_name: str,
    base_url: str,
    listing_start_url: str,
    pagination_pattern: str,
) -> list[str]:
    """Return list of violated constraints (empty = valid).

    Checks: lengths, non-empty, {page} placeholder presence.
    """
    errors: list[str] = []

    # site_id: 1-64 characters
    if not site_id or len(site_id) < 1:
        errors.append("site_id must not be empty")
    elif len(site_id) > 64:
        errors.append("site_id must not exceed 64 characters")

    # display_name: 1-128 characters
    if not display_name or len(display_name) < 1:
        errors.append("display_name must not be empty")
    elif len(display_name) > 128:
        errors.append("display_name must not exceed 128 characters")

    # base_url: 1-2048 characters
    if not base_url or len(base_url) < 1:
        errors.append("base_url must not be empty")
    elif len(base_url) > 2048:
        errors.append("base_url must not exceed 2048 characters")

    # listing_start_url: 1-2048 characters
    if not listing_start_url or len(listing_start_url) < 1:
        errors.append("listing_start_url must not be empty")
    elif len(listing_start_url) > 2048:
        errors.append("listing_start_url must not exceed 2048 characters")

    # pagination_pattern: 1-2048 characters, must contain {page}
    if not pagination_pattern or len(pagination_pattern) < 1:
        errors.append("pagination_pattern must not be empty")
    elif len(pagination_pattern) > 2048:
        errors.append("pagination_pattern must not exceed 2048 characters")
    elif "{page}" not in pagination_pattern:
        errors.append("pagination_pattern must contain the {page} placeholder")

    return errors


# ---------------------------------------------------------------------------
# URL construction
# ---------------------------------------------------------------------------


def build_page_url(pagination_pattern: str, page_number: int) -> str:
    """Replace {page} placeholder with page_number."""
    return pagination_pattern.replace("{page}", str(page_number))
