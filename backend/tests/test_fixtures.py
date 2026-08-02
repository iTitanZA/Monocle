"""Smoke tests to verify the shared fixtures work correctly."""

import sys
from pathlib import Path

# Add tests directory to path so we can import conftest helpers directly
sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import make_tree  # noqa: E402


def test_db_fixture_creates_tables(db):
    """The db fixture loads schema.sql and creates the expected tables."""
    cursor = db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    )
    tables = [row["name"] for row in cursor.fetchall()]
    assert "install_folders" in tables
    assert "install_entries" in tables
    assert "offline_folders" in tables
    assert "offline_games" in tables


def test_db_fixture_row_factory(db):
    """The db fixture uses sqlite3.Row so dict-style access works."""
    db.execute(
        "INSERT INTO install_folders (path, path_key) VALUES (?, ?)",
        ("/some/path", "/some/path"),
    )
    row = db.execute("SELECT * FROM install_folders").fetchone()
    assert row["path"] == "/some/path"
    assert row["path_key"] == "/some/path"


def test_make_tree_creates_files_and_dirs(tmp_path):
    """make_tree creates nested directories and files from a dict spec."""
    make_tree(tmp_path, {
        "GameA": {
            "setup.exe": "fake-content",
            "Icon.png": b"\x89PNG\r\n\x1a\n",
        },
        "GameB": {},
        "readme.txt": "hello",
    })

    assert (tmp_path / "GameA").is_dir()
    assert (tmp_path / "GameA" / "setup.exe").read_text() == "fake-content"
    assert (tmp_path / "GameA" / "Icon.png").read_bytes() == b"\x89PNG\r\n\x1a\n"
    assert (tmp_path / "GameB").is_dir()
    assert list((tmp_path / "GameB").iterdir()) == []
    assert (tmp_path / "readme.txt").read_text() == "hello"


def test_tree_fixture(tree, tmp_path):
    """The tree fixture binds make_tree to tmp_path."""
    tree({"SomeGame": {"data.bin": b"\x00\x01\x02"}})
    assert (tmp_path / "SomeGame" / "data.bin").read_bytes() == b"\x00\x01\x02"
