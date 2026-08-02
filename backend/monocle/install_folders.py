"""Install folder management: configure folders holding game install media."""

import logging
import os
import sqlite3
import threading
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

IGNORE_FILENAME = ".monocle-ignore"
ICON_NAMES = ("icon.png", "icon.jpg")  # compared against name.lower()
MAX_PATH_LEN = 4096
MAX_TITLE_LEN = 255


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ScanInProgress(Exception):
    """Raised when a scan is requested while one is already running."""


# ---------------------------------------------------------------------------
# Path normalization (pure)
# ---------------------------------------------------------------------------


def normalize_folder_path(raw: str) -> str:
    """Absolute, symlink-resolved, trailing-separator-stripped path.

    Raises ValueError when raw is empty/whitespace, exceeds MAX_PATH_LEN,
    or cannot be resolved to an absolute path.  (AC 1.3, 1.6)
    """
    if not raw or not raw.strip():
        raise ValueError("Path is empty or contains only whitespace")

    if len(raw) > MAX_PATH_LEN:
        raise ValueError(
            f"Path exceeds {MAX_PATH_LEN} characters: {raw[:80]}..."
        )

    try:
        p = Path(raw).resolve()
    except (OSError, ValueError) as exc:
        raise ValueError(
            f"Cannot resolve path to an absolute path: {raw!r} ({exc})"
        ) from exc

    normalized = str(p)

    # Strip trailing separator (resolve() typically doesn't leave one,
    # but guard against root paths like "C:\" or "/")
    if len(normalized) > 1 and normalized.endswith(os.sep):
        normalized = normalized.rstrip(os.sep)

    return normalized


def path_key(normalized: str) -> str:
    """Case-folded comparison key: os.path.normcase(normalized).  (AC 1.7)"""
    return os.path.normcase(normalized)


# ---------------------------------------------------------------------------
# Folder management
# ---------------------------------------------------------------------------


def list_folders(conn: sqlite3.Connection) -> list[dict]:
    """Return all configured install folders.

    id, path, added_at ordered by path COLLATE NOCASE.  (AC 1.1, 1.10, 8.1)
    """
    rows = conn.execute(
        "SELECT id, path, added_at FROM install_folders ORDER BY path COLLATE NOCASE"
    ).fetchall()
    return [dict(r) for r in rows]


def add_folder(conn: sqlite3.Connection, path: str) -> dict:
    """Validate, normalize, upsert-by-path_key, return the record.

    Raises ValueError for every AC 1.5 / 1.6 rejection reason.  Existing
    records are returned unchanged and the row count is unaffected (AC 1.7).
    """
    # Normalize (handles empty, whitespace, too-long, unresolvable)
    normalized = normalize_folder_path(path)

    # Check existence and directory status (AC 1.5)
    p = Path(normalized)
    if not p.exists() or not p.is_dir():
        raise ValueError(
            f"Path does not exist or is not a directory: {normalized}"
        )

    # Check listing permission (AC 1.6)
    try:
        next(p.iterdir(), None)
    except PermissionError as exc:
        raise ValueError(
            f"Permission error listing directory: {normalized} ({exc})"
        ) from exc

    key = path_key(normalized)

    # Attempt insert; ON CONFLICT does nothing so existing rows are untouched
    conn.execute(
        "INSERT OR IGNORE INTO install_folders (path, path_key) VALUES (?, ?)",
        (normalized, key),
    )
    conn.commit()

    # Fetch the (possibly pre-existing) row
    row = conn.execute(
        "SELECT id, path, added_at FROM install_folders WHERE path_key = ?",
        (key,),
    ).fetchone()
    return dict(row)


def remove_folder(conn: sqlite3.Connection, folder_id: int) -> bool:
    """Delete the folder row and its install_entries rows in one
    transaction.  Returns False when no row matched (AC 1.8, 8.4).
    Touches no files on disk (AC 1.9).

    Since PRAGMA foreign_keys is OFF by default in SQLite, we explicitly
    delete child rows before the parent.
    """
    # Check if the folder exists first
    row = conn.execute(
        "SELECT id FROM install_folders WHERE id = ?", (folder_id,)
    ).fetchone()
    if row is None:
        return False

    # Delete child install_entries rows explicitly, then the folder itself
    conn.execute(
        "DELETE FROM install_entries WHERE folder_id = ?", (folder_id,)
    )
    conn.execute(
        "DELETE FROM install_folders WHERE id = ?", (folder_id,)
    )
    conn.commit()
    return True


# ---------------------------------------------------------------------------
# Ignore file (pure-ish)
# ---------------------------------------------------------------------------


def load_ignore_patterns(folder: Path) -> tuple[list[str], bool]:
    """Return (patterns, readable).

    Blank lines and lines whose first non-whitespace character is '#' are
    dropped.  readable is False when the file exists but cannot be read or
    decoded (AC 2.4, 2.12).
    """
    ignore_path = folder / IGNORE_FILENAME
    if not ignore_path.exists():
        return ([], True)

    try:
        text = ignore_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ([], False)

    patterns: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            continue
        patterns.append(stripped)

    return (patterns, True)


def is_ignored(name: str, patterns: list[str]) -> bool:
    """fnmatchcase(name.lower(), pattern.lower()) for any pattern.  (AC 2.4)"""
    name_lower = name.lower()
    for pattern in patterns:
        if fnmatchcase(name_lower, pattern.lower()):
            return True
    return False


# ---------------------------------------------------------------------------
# Icon detection (pure given a directory listing)
# ---------------------------------------------------------------------------


def select_icon_file(entry_dir: Path) -> str | None:
    """Name of the winning Icon file among the *direct* children, or None.

    Candidates: regular files whose lowercased name is in ICON_NAMES and
    whose size is > 0 (AC 3.1, 3.3, 3.8).  Ordering: '.png' before '.jpg',
    then case-sensitive name ascending (AC 3.2).  Raises OSError to the
    caller on permission/read failure (AC 3.7).
    """
    candidates: list[str] = []

    for child in entry_dir.iterdir():
        # Only regular files (not directories, symlinks to dirs, etc.)
        if not child.is_file():
            continue
        if child.name.lower() not in ICON_NAMES:
            continue
        if child.stat().st_size == 0:
            continue
        candidates.append(child.name)

    if not candidates:
        return None

    # Sort: .png before .jpg, then case-sensitive name ascending
    def sort_key(name: str) -> tuple[int, str]:
        ext = name.lower().rsplit(".", 1)[-1]
        ext_priority = 0 if ext == "png" else 1
        return (ext_priority, name)

    candidates.sort(key=sort_key)
    return candidates[0]


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------


@dataclass
class ScanResult:
    scanned: int = 0
    skipped_folders: list[str] = field(default_factory=list)
    skipped_entries: list[str] = field(default_factory=list)
    unreadable_ignore_files: list[str] = field(default_factory=list)
    artwork_failures: list[str] = field(default_factory=list)
    error: str | None = None


_scan_lock = threading.Lock()


def scan_all(conn: sqlite3.Connection) -> ScanResult:
    """Single-flight, single-transaction scan of every configured folder."""
    if not _scan_lock.acquire(blocking=False):
        raise ScanInProgress("A scan is already running")
    try:
        return _scan_all_locked(conn)
    finally:
        _scan_lock.release()


def _scan_all_locked(conn: sqlite3.Connection) -> ScanResult:
    """Internal implementation: scans all configured folders in one transaction."""
    result = ScanResult()
    folder_path = ""

    # Save original isolation_level and switch to manual transaction control
    original_isolation = conn.isolation_level
    conn.isolation_level = None

    try:
        conn.execute("BEGIN IMMEDIATE")

        # Fetch all configured folders
        folders = conn.execute(
            "SELECT id, path FROM install_folders"
        ).fetchall()

        for folder_row in folders:
            folder_id = folder_row["id"] if isinstance(folder_row, sqlite3.Row) else folder_row[0]
            folder_path = folder_row["path"] if isinstance(folder_row, sqlite3.Row) else folder_row[1]

            _scan_one_folder(conn, folder_id, folder_path, result)

        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        return ScanResult(
            scanned=0,
            error=f"scan aborted while processing {folder_path}",
        )
    finally:
        conn.isolation_level = original_isolation

    # Count total persisted entries (excluding skipped)
    row = conn.execute("SELECT COUNT(*) FROM install_entries").fetchone()
    result.scanned = row[0] if row else 0
    return result


def _scan_one_folder(
    conn: sqlite3.Connection,
    folder_id: int,
    folder_path: str,
    result: ScanResult,
) -> None:
    """Scan a single folder, updating result in place."""
    p = Path(folder_path)

    # Load ignore patterns
    patterns, readable = load_ignore_patterns(p)
    if not readable:
        result.unreadable_ignore_files.append(folder_path)
        patterns = []

    # Attempt to list the folder
    try:
        children = list(p.iterdir())
    except (FileNotFoundError, PermissionError, OSError):
        result.skipped_folders.append(folder_path)
        logger.warning("Skipping folder (missing or unlistable): %s", folder_path)
        return

    # Check if the folder exists and is a directory
    if not p.exists() or not p.is_dir():
        result.skipped_folders.append(folder_path)
        logger.warning("Skipping folder (not a directory): %s", folder_path)
        return

    # Track which path_keys we see on disk for pruning
    seen_path_keys: set[str] = set()

    for child in children:
        # Non-directory children are ignored (AC 2.3)
        if not child.is_dir():
            continue

        name = child.name

        # Check ignore patterns (AC 2.4, 2.9)
        if is_ignored(name, patterns):
            continue

        # Attempt to read the subdirectory (AC 2.8)
        try:
            # Resolve the path to get the absolute canonical form
            resolved = str(child.resolve())
        except PermissionError:
            result.skipped_entries.append(name)
            continue

        entry_path_key = path_key(resolved)
        seen_path_keys.add(entry_path_key)

        # Title is the directory name, truncated to 255 chars (AC 2.2)
        title = name[:MAX_TITLE_LEN]

        # Icon detection (AC 3.1, 3.7)
        icon_file: str | None = None
        try:
            icon_file = select_icon_file(child)
        except OSError:
            result.artwork_failures.append(name)
            icon_file = None

        # Upsert on path_key
        conn.execute(
            """INSERT INTO install_entries (folder_id, title, path, path_key, icon_file, updated_at)
               VALUES (?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT(path_key) DO UPDATE SET
                   title = excluded.title,
                   icon_file = excluded.icon_file,
                   updated_at = datetime('now')""",
            (folder_id, title, resolved, entry_path_key, icon_file),
        )

    # Delete entries that are no longer on disk (AC 2.5)
    existing_entries = conn.execute(
        "SELECT id, path_key FROM install_entries WHERE folder_id = ?",
        (folder_id,),
    ).fetchall()

    for entry_row in existing_entries:
        existing_key = entry_row["path_key"] if isinstance(entry_row, sqlite3.Row) else entry_row[1]
        entry_id = entry_row["id"] if isinstance(entry_row, sqlite3.Row) else entry_row[0]
        if existing_key not in seen_path_keys:
            conn.execute(
                "DELETE FROM install_entries WHERE id = ?", (entry_id,)
            )


# ---------------------------------------------------------------------------
# Entry listing
# ---------------------------------------------------------------------------


def list_entries(conn: sqlite3.Connection) -> list[dict]:
    """id, title, path, path_key, icon_file, updated_at, folder_id, folder_path
    ordered by title COLLATE NOCASE (AC 3.4, 4.1, 8.1)."""
    rows = conn.execute(
        """SELECT ie.id, ie.title, ie.path, ie.path_key, ie.icon_file, ie.updated_at,
                  ie.folder_id, if2.path AS folder_path
           FROM install_entries ie
           JOIN install_folders if2 ON if2.id = ie.folder_id
           ORDER BY ie.title COLLATE NOCASE"""
    ).fetchall()
    return [dict(r) for r in rows]
