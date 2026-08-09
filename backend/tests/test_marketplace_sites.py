"""Unit tests for marketplace_sites module: seeding, CRUD, and filtering."""

import sqlite3
from pathlib import Path

import pytest

from monocle.marketplace_sites import (
    add_site,
    list_sites,
    seed_default_sites,
)

_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def _make_conn() -> sqlite3.Connection:
    """Create an in-memory SQLite DB with the full schema (minus the seed INSERT)."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    # Execute the schema which includes the marketplace_sites table
    # and the default FitGirl INSERT OR IGNORE.
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    return conn


def _make_conn_empty_registry() -> sqlite3.Connection:
    """Create an in-memory SQLite DB with schema but without seeded data.

    Removes the INSERT OR IGNORE for marketplace_sites so we can test
    seed_default_sites explicitly.
    """
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    # Remove the seed INSERT so the table starts empty
    lines = schema_sql.split("\n")
    filtered = []
    skip = False
    for line in lines:
        if "INSERT OR IGNORE INTO marketplace_sites" in line:
            skip = True
        if skip:
            if line.strip().endswith(";"):
                skip = False
            continue
        filtered.append(line)
    conn.executescript("\n".join(filtered))
    return conn


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


class TestSeedDefaultSites:
    """Tests for seed_default_sites function."""

    def test_seeding_creates_fitgirl_config_with_correct_fields(self):
        """Validates: Requirement 2.1 - FitGirl is seeded with correct config."""
        conn = _make_conn_empty_registry()

        # Verify table is empty before seeding
        count = conn.execute(
            "SELECT COUNT(*) FROM marketplace_sites"
        ).fetchone()[0]
        assert count == 0

        seed_default_sites(conn)

        row = conn.execute(
            "SELECT site_id, display_name, base_url, listing_start_url, "
            "pagination_pattern, active, last_synced_at, newest_slug "
            "FROM marketplace_sites WHERE site_id = 'fitgirl'"
        ).fetchone()

        assert row is not None
        assert row[0] == "fitgirl"
        assert row[1] == "FitGirl"
        assert row[2] == "https://fitgirl-repacks.site"
        assert row[3] == "https://fitgirl-repacks.site/?ref=cybrhome"
        assert row[4] == "https://fitgirl-repacks.site/page/{page}/"
        assert row[5] == 1  # active
        assert row[6] is None  # last_synced_at
        assert row[7] is None  # newest_slug

    def test_double_seeding_leaves_config_unchanged(self):
        """Validates: Requirement 2.2 - Idempotent seeding."""
        conn = _make_conn_empty_registry()

        seed_default_sites(conn)

        # Capture state after first seed
        row_before = conn.execute(
            "SELECT site_id, display_name, base_url, listing_start_url, "
            "pagination_pattern, active, last_synced_at, newest_slug, created_at "
            "FROM marketplace_sites WHERE site_id = 'fitgirl'"
        ).fetchone()

        # Seed again
        seed_default_sites(conn)

        # Verify nothing changed
        row_after = conn.execute(
            "SELECT site_id, display_name, base_url, listing_start_url, "
            "pagination_pattern, active, last_synced_at, newest_slug, created_at "
            "FROM marketplace_sites WHERE site_id = 'fitgirl'"
        ).fetchone()

        assert row_before == row_after

        # Verify still only one row
        count = conn.execute(
            "SELECT COUNT(*) FROM marketplace_sites"
        ).fetchone()[0]
        assert count == 1


# ---------------------------------------------------------------------------
# add_site
# ---------------------------------------------------------------------------


class TestAddSite:
    """Tests for add_site function."""

    def test_add_site_with_valid_config_succeeds(self):
        """Validates: Requirement 9.1 - Sites stored in DB with valid config."""
        conn = _make_conn()

        result = add_site(
            conn,
            site_id="dodi",
            display_name="DODI Repacks",
            base_url="https://dodi-repacks.site",
            listing_start_url="https://dodi-repacks.site/games/",
            pagination_pattern="https://dodi-repacks.site/games/page/{page}/",
        )

        assert result["site_id"] == "dodi"
        assert result["display_name"] == "DODI Repacks"
        assert result["base_url"] == "https://dodi-repacks.site"
        assert result["listing_start_url"] == "https://dodi-repacks.site/games/"
        assert result["pagination_pattern"] == "https://dodi-repacks.site/games/page/{page}/"
        assert result["active"] is True
        assert result["last_synced_at"] is None
        assert result["newest_slug"] is None
        assert isinstance(result["id"], int)
        assert result["id"] > 0

    def test_add_site_with_duplicate_site_id_raises_error(self):
        """Validates: Requirement 9.1 - Unique constraint on site_id."""
        conn = _make_conn()

        # "fitgirl" already exists from schema seed
        with pytest.raises(ValueError, match="already exists"):
            add_site(
                conn,
                site_id="fitgirl",
                display_name="FitGirl Duplicate",
                base_url="https://example.com",
                listing_start_url="https://example.com/start",
                pagination_pattern="https://example.com/page/{page}/",
            )


# ---------------------------------------------------------------------------
# list_sites
# ---------------------------------------------------------------------------


class TestListSites:
    """Tests for list_sites function."""

    def test_list_sites_returns_only_active_sites_when_active_only_true(self):
        """Validates: Requirement 9.1 - active_only filtering."""
        conn = _make_conn()

        # Add a second active site
        add_site(
            conn,
            site_id="dodi",
            display_name="DODI Repacks",
            base_url="https://dodi-repacks.site",
            listing_start_url="https://dodi-repacks.site/games/",
            pagination_pattern="https://dodi-repacks.site/games/page/{page}/",
        )

        # Deactivate the DODI site directly
        conn.execute(
            "UPDATE marketplace_sites SET active = 0 WHERE site_id = 'dodi'"
        )
        conn.commit()

        # active_only=True should return only FitGirl
        active_sites = list_sites(conn, active_only=True)
        assert len(active_sites) == 1
        assert active_sites[0]["site_id"] == "fitgirl"
        assert active_sites[0]["active"] is True

        # active_only=False should return both
        all_sites = list_sites(conn, active_only=False)
        assert len(all_sites) == 2
        site_ids = {s["site_id"] for s in all_sites}
        assert site_ids == {"fitgirl", "dodi"}
