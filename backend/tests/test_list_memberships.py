"""Unit tests for list_memberships function."""

import sqlite3

from monocle.categories import init_tables, list_memberships, create_category


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    init_tables(conn)
    return conn


def test_list_memberships_empty():
    conn = _make_conn()
    result = list_memberships(conn)
    assert result == []


def test_list_memberships_ordered_by_category_id_and_source_key():
    conn = _make_conn()
    create_category(conn, "Shooters")  # id=1
    create_category(conn, "Action")    # id=2

    # Insert memberships out of order
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (2, 'launcher', 'steam:99999')"
    )
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (1, 'install', 'Zebra_path')"
    )
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (1, 'offline', '/games/doom')"
    )
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (1, 'launcher', 'steam:12345')"
    )
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (2, 'install', 'alpha_path')"
    )
    conn.commit()

    result = list_memberships(conn)

    assert len(result) == 5

    # Category 1 first (ordered by LOWER(source_key)):
    # /games/doom < steam:12345 < Zebra_path (case-insensitive: /games/doom < steam:12345 < zebra_path)
    assert result[0] == {"category_id": 1, "game_source": "offline", "source_key": "/games/doom"}
    assert result[1] == {"category_id": 1, "game_source": "launcher", "source_key": "steam:12345"}
    assert result[2] == {"category_id": 1, "game_source": "install", "source_key": "Zebra_path"}

    # Category 2 next (ordered by LOWER(source_key)):
    # alpha_path < steam:99999
    assert result[3] == {"category_id": 2, "game_source": "install", "source_key": "alpha_path"}
    assert result[4] == {"category_id": 2, "game_source": "launcher", "source_key": "steam:99999"}


def test_list_memberships_case_insensitive_source_key_ordering():
    conn = _make_conn()
    create_category(conn, "RPG")  # id=1

    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (1, 'launcher', 'Zelda')"
    )
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (1, 'launcher', 'alpha')"
    )
    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (1, 'launcher', 'Beta')"
    )
    conn.commit()

    result = list_memberships(conn)

    # Case-insensitive: alpha < Beta < Zelda
    assert result[0]["source_key"] == "alpha"
    assert result[1]["source_key"] == "Beta"
    assert result[2]["source_key"] == "Zelda"


def test_list_memberships_returns_correct_keys():
    conn = _make_conn()
    create_category(conn, "Test")  # id=1

    conn.execute(
        "INSERT INTO category_memberships (category_id, game_source, source_key) "
        "VALUES (1, 'offline', '/path/to/game')"
    )
    conn.commit()

    result = list_memberships(conn)

    assert len(result) == 1
    assert set(result[0].keys()) == {"category_id", "game_source", "source_key"}
    assert result[0]["category_id"] == 1
    assert result[0]["game_source"] == "offline"
    assert result[0]["source_key"] == "/path/to/game"
