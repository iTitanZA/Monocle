"""Shared test fixtures for the Monocle backend test suite."""

import sqlite3
from pathlib import Path

import pytest

_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

# Windows reserved device names.  These address a device rather than a file, so
# they can never become real directories: `mkdir NUL` reports success but
# creates nothing, leaving Path.is_dir() False.
WINDOWS_RESERVED_NAMES = frozenset((
    "CON", "PRN", "AUX", "NUL", "CLOCK$",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
))


def is_windows_reserved_name(name: str) -> bool:
    """True when name addresses a Windows reserved device instead of a file.

    Matching is case-insensitive, ignores any extension, and ignores trailing
    dots and spaces, because Windows strips those before resolving the name:
    "nul", "NUL.txt" and "Nul. " all reach the NUL device.

    Property tests that turn generated names into real directories must filter
    these out on every platform, so a run on Linux and a run on Windows explore
    the same examples.
    """
    stem = name.split(".", 1)[0].rstrip(" .")
    return stem.upper() in WINDOWS_RESERVED_NAMES


@pytest.fixture
def db():
    """In-memory SQLite connection seeded from backend/schema.sql.

    Uses sqlite3.Row as the row factory so rows behave like dicts.
    The connection is closed after the test.
    """
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    yield conn
    conn.close()


def _make_tree(root: Path, spec: dict) -> None:
    """Recursive implementation for make_tree."""
    for name, content in spec.items():
        child = root / name
        if isinstance(content, dict):
            child.mkdir(parents=True, exist_ok=True)
            _make_tree(child, content)
        elif isinstance(content, bytes):
            child.parent.mkdir(parents=True, exist_ok=True)
            child.write_bytes(content)
        else:
            child.parent.mkdir(parents=True, exist_ok=True)
            child.write_text(content, encoding="utf-8")


def make_tree(tmp_path: Path, spec: dict) -> None:
    """Create a directory tree on disk from a nested dict specification.

    Keys are file or directory names.  If the value is a dict, a subdirectory
    is created and its contents are built recursively.  If the value is a
    string, a file is created with that content.  If the value is bytes, a
    file is created with those raw bytes.

    Example::

        make_tree(tmp_path, {
            "GameA": {
                "setup.exe": "binary-content",
                "Icon.png": b"\\x89PNG...",
            },
            "GameB": {},
        })
    """
    _make_tree(tmp_path, spec)


@pytest.fixture
def tree(tmp_path):
    """Fixture that returns a make_tree helper bound to tmp_path.

    Usage in tests::

        def test_something(tree, tmp_path):
            tree({"GameA": {"Icon.png": b"..."}})
            assert (tmp_path / "GameA" / "Icon.png").exists()
    """
    def _tree(spec: dict) -> Path:
        make_tree(tmp_path, spec)
        return tmp_path
    return _tree
