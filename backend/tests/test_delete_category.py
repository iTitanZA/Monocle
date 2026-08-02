"""Unit tests for delete_category function."""

import sqlite3

import pytest

from monocle.categories import (
    CategoryNotFound,
    create_category,
    delete_category,
    init_tables,
)


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    init_tables(conn)
    return conn


def _add_memberships(conn: sqlite3.Connection, category_id: int, count: int) -> None:
    """Insert a given number of memberships for a category."""
    for i in range(count):
        conn.execute(
            "INSERT INTO category_memberships (category_id, game_source, source_key) "
            "VALUES (?, 'launcher', ?)",
            (category_id, f"platform:game_{i}"),
        )
    conn.commit()


# ---------------------------------------------------------------------------
# Success cases
# ---------------------------------------------------------------------------


def test_delete_category_basic():
    conn = _make_conn()
    cat = create_category(conn, "Shooters")
    result = delete_category(conn, cat["id"])
    assert result == {"id": cat["id"], "deleted_memberships": 0}


def test_delete_category_returns_membership_count():
    conn = _make_conn()
    cat = create_category(conn, "RPG")
    _add_memberships(conn, cat["id"], 5)
    result = delete_category(conn, cat["id"])
    assert result["id"] == cat["id"]
    assert result["deleted_memberships"] == 5


def test_delete_category_removes_record_from_database():
    conn = _make_conn()
    cat = create_category(conn, "Strategy")
    delete_category(conn, cat["id"])
    row = conn.execute(
        "SELECT id FROM categories WHERE id = ?", (cat["id"],)
    ).fetchone()
    assert row is None


def test_delete_category_cascades_memberships():
    conn = _make_conn()
    cat = create_category(conn, "Horror")
    _add_memberships(conn, cat["id"], 3)
    delete_category(conn, cat["id"])
    count = conn.execute(
        "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
        (cat["id"],),
    ).fetchone()[0]
    assert count == 0


def test_delete_category_leaves_other_categories_unchanged():
    conn = _make_conn()
    cat_a = create_category(conn, "Action")
    cat_b = create_category(conn, "Puzzle")
    _add_memberships(conn, cat_a["id"], 2)
    _add_memberships(conn, cat_b["id"], 3)

    delete_category(conn, cat_a["id"])

    # cat_b still exists with its memberships
    row = conn.execute(
        "SELECT id FROM categories WHERE id = ?", (cat_b["id"],)
    ).fetchone()
    assert row is not None
    count = conn.execute(
        "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
        (cat_b["id"],),
    ).fetchone()[0]
    assert count == 3


def test_delete_category_leaves_shared_game_memberships_in_other_category():
    """When a game belongs to both A and B, deleting A leaves B's membership intact."""
    conn = _make_conn()
    cat_a = create_category(conn, "Favorites")
    cat_b = create_category(conn, "Completed")
    # Same game in both categories
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (?, 'launcher', 'steam:12345')",
        (cat_a["id"],),
    )
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (?, 'launcher', 'steam:12345')",
        (cat_b["id"],),
    )
    conn.commit()

    delete_category(conn, cat_a["id"])

    # The game's membership in cat_b should still exist
    count = conn.execute(
        "SELECT COUNT(*) FROM category_memberships "
        "WHERE category_id = ? AND source_key = 'steam:12345'",
        (cat_b["id"],),
    ).fetchone()[0]
    assert count == 1


# ---------------------------------------------------------------------------
# CategoryNotFound cases
# ---------------------------------------------------------------------------


def test_delete_category_not_found():
    conn = _make_conn()
    with pytest.raises(CategoryNotFound) as exc_info:
        delete_category(conn, 9999)
    assert exc_info.value.category_id == 9999


def test_delete_category_already_deleted():
    conn = _make_conn()
    cat = create_category(conn, "Temp")
    delete_category(conn, cat["id"])
    with pytest.raises(CategoryNotFound) as exc_info:
        delete_category(conn, cat["id"])
    assert exc_info.value.category_id == cat["id"]
