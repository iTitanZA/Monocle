"""Unit tests for assign_game function."""

import sqlite3

import pytest

from monocle.categories import (
    CategoryNotFound,
    assign_game,
    create_category,
    init_tables,
)


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    init_tables(conn)
    return conn


# ---------------------------------------------------------------------------
# Success cases
# ---------------------------------------------------------------------------


def test_assign_game_basic():
    conn = _make_conn()
    cat = create_category(conn, "Shooters")
    result = assign_game(conn, cat["id"], "launcher", "steam:12345")
    assert result == {"ok": True}


def test_assign_game_persists_membership():
    conn = _make_conn()
    cat = create_category(conn, "RPG")
    assign_game(conn, cat["id"], "offline", "/games/skyrim")
    row = conn.execute(
        "SELECT category_id, game_source, source_key FROM category_memberships"
    ).fetchone()
    assert row == (cat["id"], "offline", "/games/skyrim")


def test_assign_game_idempotent():
    """Assigning the same game twice does not create a duplicate."""
    conn = _make_conn()
    cat = create_category(conn, "Action")
    assign_game(conn, cat["id"], "install", "c:\\games\\doom")
    assign_game(conn, cat["id"], "install", "c:\\games\\doom")
    count = conn.execute(
        "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
        (cat["id"],),
    ).fetchone()[0]
    assert count == 1


def test_assign_game_trims_source_key():
    conn = _make_conn()
    cat = create_category(conn, "Puzzle")
    assign_game(conn, cat["id"], "launcher", "  steam:999  ")
    row = conn.execute(
        "SELECT source_key FROM category_memberships"
    ).fetchone()
    assert row[0] == "steam:999"


# ---------------------------------------------------------------------------
# Validation: category_id not found (CategoryNotFound)
# ---------------------------------------------------------------------------


def test_assign_game_category_not_found():
    conn = _make_conn()
    with pytest.raises(CategoryNotFound) as exc_info:
        assign_game(conn, 9999, "launcher", "steam:1")
    assert exc_info.value.category_id == 9999


# ---------------------------------------------------------------------------
# Validation: invalid game_source (ValueError)
# ---------------------------------------------------------------------------


def test_assign_game_invalid_source():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    with pytest.raises(ValueError, match="Invalid game_source"):
        assign_game(conn, cat["id"], "epic", "game:1")


def test_assign_game_empty_source():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    with pytest.raises(ValueError, match="Invalid game_source"):
        assign_game(conn, cat["id"], "", "game:1")


# ---------------------------------------------------------------------------
# Validation: source_key length (ValueError)
# ---------------------------------------------------------------------------


def test_assign_game_empty_source_key():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    with pytest.raises(ValueError, match="must not be empty"):
        assign_game(conn, cat["id"], "launcher", "")


def test_assign_game_whitespace_only_source_key():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    with pytest.raises(ValueError, match="must not be empty"):
        assign_game(conn, cat["id"], "launcher", "   ")


def test_assign_game_source_key_too_long():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    long_key = "x" * 1025
    with pytest.raises(ValueError, match="must not exceed 1024"):
        assign_game(conn, cat["id"], "launcher", long_key)


def test_assign_game_source_key_exactly_1024_succeeds():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    key = "a" * 1024
    result = assign_game(conn, cat["id"], "launcher", key)
    assert result == {"ok": True}


def test_assign_game_source_key_exactly_1_char_succeeds():
    conn = _make_conn()
    cat = create_category(conn, "Test")
    result = assign_game(conn, cat["id"], "offline", "x")
    assert result == {"ok": True}


# ---------------------------------------------------------------------------
# Limit: 32 categories per game
# ---------------------------------------------------------------------------


def test_assign_game_32_category_limit():
    conn = _make_conn()
    # Create 32 categories and assign the same game to all of them
    for i in range(32):
        cat = create_category(conn, f"Cat{i}")
        assign_game(conn, cat["id"], "launcher", "steam:42")

    # 33rd category should fail
    extra = create_category(conn, "OneMore")
    with pytest.raises(ValueError, match="32"):
        assign_game(conn, extra["id"], "launcher", "steam:42")


def test_assign_game_32_limit_idempotent_ok():
    """Re-assigning to an already-assigned category at the limit should succeed."""
    conn = _make_conn()
    cats = []
    for i in range(32):
        cat = create_category(conn, f"Cat{i}")
        assign_game(conn, cat["id"], "launcher", "steam:42")
        cats.append(cat)

    # Re-assign to the first category (already assigned) — should not raise
    result = assign_game(conn, cats[0]["id"], "launcher", "steam:42")
    assert result == {"ok": True}


# ---------------------------------------------------------------------------
# Limit: 10,000 games per category
# ---------------------------------------------------------------------------


def test_assign_game_10000_category_limit():
    conn = _make_conn()
    cat = create_category(conn, "BigCat")
    # Directly insert 10,000 memberships for speed
    for i in range(10000):
        conn.execute(
            "INSERT INTO category_memberships (category_id, game_source, source_key) VALUES (?, ?, ?)",
            (cat["id"], "launcher", f"steam:{i}"),
        )
    conn.commit()

    # 10,001st game should fail
    with pytest.raises(ValueError, match="10000"):
        assign_game(conn, cat["id"], "launcher", "steam:new")


def test_assign_game_10000_limit_idempotent_ok():
    """Re-assigning an already-assigned game at the limit should succeed."""
    conn = _make_conn()
    cat = create_category(conn, "BigCat")
    # Insert 10,000 memberships including our target game
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) VALUES (?, ?, ?)",
        (cat["id"], "launcher", "steam:target"),
    )
    for i in range(9999):
        conn.execute(
            "INSERT INTO category_memberships (category_id, game_source, source_key) VALUES (?, ?, ?)",
            (cat["id"], "launcher", f"steam:{i}"),
        )
    conn.commit()

    # Re-assign the already-assigned game — should not raise
    result = assign_game(conn, cat["id"], "launcher", "steam:target")
    assert result == {"ok": True}
