"""Unit tests for purge_orphans in monocle.categories.

Validates Requirements 7.8, 8.13:
- Purge deletes exactly memberships whose game_ref is NOT in active set
- Leaves all other memberships unchanged
- Returns count of purged records
"""

import sqlite3

import pytest

from monocle.categories import (
    assign_game,
    create_category,
    init_tables,
    list_memberships,
    purge_orphans,
)


@pytest.fixture
def conn():
    """In-memory SQLite connection with category tables initialized."""
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    init_tables(connection)
    yield connection
    connection.close()


def test_purge_orphans_empty_active_refs_deletes_all(conn):
    """When active_refs is empty, all memberships are orphaned and deleted."""
    cat = create_category(conn, "Action")
    assign_game(conn, cat["id"], "launcher", "steam:12345")
    assign_game(conn, cat["id"], "offline", "/games/doom")

    result = purge_orphans(conn, set())

    assert result == {"purged": 2}
    assert list_memberships(conn) == []


def test_purge_orphans_all_active_deletes_none(conn):
    """When all memberships are in the active set, nothing is purged."""
    cat = create_category(conn, "RPG")
    assign_game(conn, cat["id"], "launcher", "steam:100")
    assign_game(conn, cat["id"], "offline", "/games/skyrim")

    active = {("launcher", "steam:100"), ("offline", "/games/skyrim")}
    result = purge_orphans(conn, active)

    assert result == {"purged": 0}
    assert len(list_memberships(conn)) == 2


def test_purge_orphans_partial(conn):
    """Purges only memberships not in the active set, leaves others intact."""
    cat = create_category(conn, "Sims")
    assign_game(conn, cat["id"], "launcher", "steam:1")
    assign_game(conn, cat["id"], "launcher", "steam:2")
    assign_game(conn, cat["id"], "offline", "/games/orphan")

    # Only steam:1 is active — steam:2 and the offline game are orphaned
    active = {("launcher", "steam:1")}
    result = purge_orphans(conn, active)

    assert result == {"purged": 2}
    remaining = list_memberships(conn)
    assert len(remaining) == 1
    assert remaining[0]["game_source"] == "launcher"
    assert remaining[0]["source_key"] == "steam:1"


def test_purge_orphans_no_memberships(conn):
    """When there are no memberships at all, purge returns 0."""
    create_category(conn, "Empty")

    active = {("launcher", "steam:1")}
    result = purge_orphans(conn, active)

    assert result == {"purged": 0}


def test_purge_orphans_multiple_categories_same_ref(conn):
    """A game assigned to multiple categories: purge removes all memberships
    for that ref if orphaned, across all categories."""
    cat1 = create_category(conn, "Action")
    cat2 = create_category(conn, "Favorites")
    assign_game(conn, cat1["id"], "launcher", "steam:orphan")
    assign_game(conn, cat2["id"], "launcher", "steam:orphan")
    assign_game(conn, cat1["id"], "launcher", "steam:active")

    active = {("launcher", "steam:active")}
    result = purge_orphans(conn, active)

    # Both membership records for steam:orphan should be purged
    assert result == {"purged": 2}
    remaining = list_memberships(conn)
    assert len(remaining) == 1
    assert remaining[0]["source_key"] == "steam:active"


def test_purge_orphans_preserves_categories(conn):
    """Purging orphans never deletes category records themselves."""
    cat = create_category(conn, "Strategy")
    assign_game(conn, cat["id"], "install", "/games/civ6")

    purge_orphans(conn, set())

    # Category still exists
    row = conn.execute(
        "SELECT id, name FROM categories WHERE id = ?", (cat["id"],)
    ).fetchone()
    assert row is not None
    assert row[1] == "Strategy"
