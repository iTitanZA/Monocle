"""Unit tests for list_categories function."""

import sqlite3

from monocle.categories import init_tables, list_categories


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    init_tables(conn)
    return conn


def test_list_categories_empty():
    conn = _make_conn()
    result = list_categories(conn)
    assert result == []


def test_list_categories_with_data():
    conn = _make_conn()
    conn.execute("INSERT INTO categories (name, name_key) VALUES ('Shooters', 'shooters')")
    conn.execute("INSERT INTO categories (name, name_key) VALUES ('Action', 'action')")
    conn.execute("INSERT INTO categories (name, name_key) VALUES ('zen games', 'zen games')")

    # Add memberships to Action (id=2)
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (2, 'launcher', 'steam:12345')"
    )
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (2, 'offline', '/games/doom')"
    )
    # Add one membership to Shooters (id=1)
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (1, 'launcher', 'steam:99999')"
    )

    result = list_categories(conn)

    # Verify ordering: case-insensitive -> Action, Shooters, zen games
    assert len(result) == 3
    assert result[0]["name"] == "Action"
    assert result[1]["name"] == "Shooters"
    assert result[2]["name"] == "zen games"

    # Verify membership counts
    assert result[0]["membership_count"] == 2
    assert result[1]["membership_count"] == 1
    assert result[2]["membership_count"] == 0

    # Verify dict keys
    for r in result:
        assert set(r.keys()) == {"id", "name", "membership_count"}


def test_list_categories_case_insensitive_ordering():
    conn = _make_conn()
    conn.execute("INSERT INTO categories (name, name_key) VALUES ('Bravo', 'bravo')")
    conn.execute("INSERT INTO categories (name, name_key) VALUES ('alpha', 'alpha')")
    conn.execute("INSERT INTO categories (name, name_key) VALUES ('Charlie', 'charlie')")

    result = list_categories(conn)

    # alpha < Bravo < Charlie when case-insensitive
    assert result[0]["name"] == "alpha"
    assert result[1]["name"] == "Bravo"
    assert result[2]["name"] == "Charlie"


def test_list_categories_returns_correct_ids():
    conn = _make_conn()
    conn.execute("INSERT INTO categories (name, name_key) VALUES ('ZZZ', 'zzz')")
    conn.execute("INSERT INTO categories (name, name_key) VALUES ('AAA', 'aaa')")

    result = list_categories(conn)

    # AAA first (case-insensitive order), but it has id=2
    assert result[0]["name"] == "AAA"
    assert result[0]["id"] == 2
    assert result[1]["name"] == "ZZZ"
    assert result[1]["id"] == 1
