"""SQLite database initialization and connection."""

import os
import sqlite3
from pathlib import Path
from typing import Optional

from monocle.marketplace_sites import seed_default_sites


def get_schema_path() -> Path:
    """Path to schema.sql relative to this package."""
    return Path(__file__).resolve().parent.parent / "schema.sql"


def init_db(db_path: str) -> sqlite3.Connection:
    """Create database and tables from schema.sql if they don't exist."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    schema_path = get_schema_path()
    if not schema_path.exists():
        raise FileNotFoundError(f"Schema not found: {schema_path}")

    with open(schema_path, encoding="utf-8") as f:
        conn.executescript(f.read())

    conn.commit()

    seed_default_sites(conn)

    return conn


def get_connection(db_path: str) -> sqlite3.Connection:
    """Return a connection to the database. Does not create schema."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn
