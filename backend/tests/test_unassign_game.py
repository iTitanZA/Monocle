"""Unit tests for unassign_game function."""

import sqlite3

import pytest

from monocle.categories import (
    CategoryNotFound,
    assign_game,
    create_category,
    init_tables,
    unassign_game,
)


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    init_tables(conn)
    return conn


# ---------------------------------------------------------------------------
# Success cases
# ---------------------------------------------------------------------------


def test_unassign_game_removes_membership():
    conn = _make_conn()
    cat = create_category(conn, "Shooters")
    assign_game(conn, cat["id"], "launcher", "steam:12345")
    result = unassign_game(conn, cat["id"], "launcher", "steam:12345")
    assert result == {"ok": True, "message": "removed"}
    # Verify membership is gone
    count = conn.execute(
        "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
        (cat["id"],),
    ).fetchone()[0]
    assert count == 0


def test_unassign_game_not_found_membership():
    """Unassigning a game that is not assigned reports not_found."""
    conn = _make_conn()
    cat = create_category(conn, "RPG")
    result = unassign_game(conn, cat["id"], "offline", "/games/skyrim")
    assert result == {"ok": True, "message": "not_found"}


def test_unassign_game_leaves_other_memberships():
    """Unassigning one game leaves other memberships of the same category intact."""
    conn = _make_conn()
    cat = create_category(conn, "Action")
    assign_game(conn, cat["id"], "launcher", "steam:1")
    assign_game(conn, cat["id"], "launcher", "steam:2")
    assign_game(conn, cat["id"], "offline", "/games/doom")

    unassign_game(conn, cat["id"], "launcher", "steam:1")

    count = conn.execute(
        "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
        (cat["id"],),
    ).fetchone()[0]
    assert count == 2


def test_unassign_game_trims_source_key():
    """source_key is trimmed before the delete query."""
    conn = _make_conn()
    cat = create_category(conn, "Puzzle")
    assign_game(conn, cat["id"], "launcher", "steam:999")
    # Unassign with whitespace padding
    result = unassign_game(conn, cat["id"], "launcher", "  steam:999  ")
    assert result == {"ok": True, "message": "removed"}


# ---------------------------------------------------------------------------
# Validation: category_id not found (CategoryNotFound)
# ---------------------------------------------------------------------------


def test_unassign_game_category_not_found():
    conn = _make_conn()
    with pytest.raises(CategoryNotFound) as exc_info:
        unassign_game(conn, 9999, "launcher", "steam:1")
    assert exc_info.value.category_id == 9999


# ---------------------------------------------------------------------------
# Validation: invalid game_source (ValueError)
# ---------------------------------------------------------------------------


def test_unassign_game_invalid_source():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    with pytest.raises(ValueError, match="Invalid game_source"):
        unassign_game(conn, cat["id"], "epic", "game:1")


def test_unassign_game_empty_source():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    with pytest.raises(ValueError, match="Invalid game_source"):
        unassign_game(conn, cat["id"], "", "game:1")


# ---------------------------------------------------------------------------
# Validation: source_key length (ValueError)
# ---------------------------------------------------------------------------


def test_unassign_game_empty_source_key():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    with pytest.raises(ValueError, match="must not be empty"):
        unassign_game(conn, cat["id"], "launcher", "")


def test_unassign_game_whitespace_only_source_key():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    with pytest.raises(ValueError, match="must not be empty"):
        unassign_game(conn, cat["id"], "launcher", "   ")


def test_unassign_game_source_key_too_long():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    long_key = "x" * 1025
    with pytest.raises(ValueError, match="must not exceed 1024"):
        unassign_game(conn, cat["id"], "launcher", long_key)
