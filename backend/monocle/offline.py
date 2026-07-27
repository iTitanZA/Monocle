"""Offline game discovery: scan user-configured folders for games."""

import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Folder management
# ---------------------------------------------------------------------------

def list_folders(conn: sqlite3.Connection) -> list[dict]:
    """Return all configured offline scan folders."""
    rows = conn.execute(
        "SELECT id, path, added_at FROM offline_folders ORDER BY path"
    ).fetchall()
    return [dict(r) for r in rows]


def add_folder(conn: sqlite3.Connection, path: str) -> dict:
    """Add a new scan folder. Raises ValueError if it doesn't exist on disk."""
    p = Path(path)
    if not p.exists() or not p.is_dir():
        raise ValueError(f"Path does not exist or is not a directory: {path}")
    normalized = str(p.resolve())
    conn.execute(
        "INSERT OR IGNORE INTO offline_folders (path) VALUES (?)",
        (normalized,),
    )
    conn.commit()
    row = conn.execute(
        "SELECT id, path, added_at FROM offline_folders WHERE path = ?",
        (normalized,),
    ).fetchone()
    return dict(row)


def remove_folder(conn: sqlite3.Connection, folder_id: int) -> bool:
    """Remove a folder and its discovered games (CASCADE)."""
    result = conn.execute(
        "DELETE FROM offline_folders WHERE id = ?", (folder_id,)
    )
    conn.commit()
    return result.rowcount > 0


# ---------------------------------------------------------------------------
# Ignore-file helpers
# ---------------------------------------------------------------------------

IGNORE_FILENAME = ".monocle-ignore"


def _load_ignore_patterns(folder_path: Path) -> list[str]:
    """Return a list of fnmatch patterns from <folder>/.monocle-ignore.

    Blank lines and lines starting with '#' are skipped.
    """
    ignore_file = folder_path / IGNORE_FILENAME
    if not ignore_file.is_file():
        return []
    patterns: list[str] = []
    try:
        for line in ignore_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                patterns.append(line)
    except Exception as exc:
        logger.warning("Could not read %s: %s", ignore_file, exc)
    return patterns


def _is_ignored(name: str, patterns: list[str]) -> bool:
    import fnmatch
    return any(fnmatch.fnmatch(name, pat) for pat in patterns)


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------

def scan_all(conn: sqlite3.Connection) -> int:
    """Scan every configured folder, upsert offline_games rows.

    Each *direct* subdirectory of a configured folder is treated as one game.
    The folder name is used as the game title.
    A ``capsule.png`` file inside the subfolder marks it as having artwork.
    Subfolders matching a pattern in ``.monocle-ignore`` are skipped.

    Returns the total number of games found.
    """
    folders = list_folders(conn)
    total = 0

    for folder in folders:
        folder_id = folder["id"]
        folder_path = Path(folder["path"])

        if not folder_path.exists():
            logger.warning("Offline folder no longer exists: %s", folder_path)
            continue

        ignore_patterns = _load_ignore_patterns(folder_path)
        found_paths: set[str] = set()

        for entry in folder_path.iterdir():
            if not entry.is_dir():
                continue

            if _is_ignored(entry.name, ignore_patterns):
                logger.debug("Skipping ignored folder: %s", entry.name)
                continue

            game_title = entry.name
            game_path = str(entry.resolve())
            has_capsule = (entry / "capsule.png").is_file()

            found_paths.add(game_path)

            conn.execute(
                """
                INSERT INTO offline_games (folder_id, title, path, has_capsule, updated_at)
                VALUES (?, ?, ?, ?, datetime('now'))
                ON CONFLICT(path) DO UPDATE SET
                    title        = excluded.title,
                    has_capsule  = excluded.has_capsule,
                    updated_at   = datetime('now')
                """,
                (folder_id, game_title, game_path, int(has_capsule)),
            )
            total += 1

        # Remove stale entries for this folder that no longer exist on disk
        existing = conn.execute(
            "SELECT path FROM offline_games WHERE folder_id = ?", (folder_id,)
        ).fetchall()
        for row in existing:
            if row["path"] not in found_paths:
                conn.execute(
                    "DELETE FROM offline_games WHERE folder_id = ? AND path = ?",
                    (folder_id, row["path"]),
                )

    conn.commit()
    return total


# ---------------------------------------------------------------------------
# Listing
# ---------------------------------------------------------------------------

def list_games(conn: sqlite3.Connection) -> list[dict]:
    """Return all discovered offline games."""
    rows = conn.execute(
        """
        SELECT og.id, og.title, og.path, og.has_capsule, og.updated_at,
               of.path AS folder_path
        FROM offline_games og
        JOIN offline_folders of ON of.id = og.folder_id
        ORDER BY og.title COLLATE NOCASE
        """
    ).fetchall()
    return [dict(r) for r in rows]
