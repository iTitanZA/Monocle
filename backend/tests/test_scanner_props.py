# Feature: install-folder-library, Property 7: A scan records exactly the depth-1 directories that survive exclusion
"""Property-based tests for depth-1 entry discovery via scanning.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4**

Property 7: A scan records exactly the depth-1 directories that survive exclusion
- After a scan, the set of recorded Install_Entry paths equals exactly the set
  of direct subdirectories of configured folders that are NOT ignored by
  .monocle-ignore patterns.
- Non-directory children do NOT appear in entries.
- Ignored directories do NOT appear.
- The title equals the directory name (up to 255 chars).
- The path is the absolute resolved path.
"""

import os
import shutil
import sqlite3
import string
import tempfile
from pathlib import Path

import hypothesis.strategies as st
from hypothesis import given, settings, HealthCheck

from monocle.install_folders import (
    add_folder,
    is_ignored,
    scan_all,
    select_icon_file,
    IGNORE_FILENAME,
    MAX_TITLE_LEN,
)


_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def _fresh_db() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite database seeded from schema.sql."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    return conn


def _make_tree(root: Path, spec: dict) -> None:
    """Create a directory tree on disk from a nested dict specification.
    If a value is a dict, the key becomes a subdirectory and the value is
    recursed into."""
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


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Characters safe for directory/file names on all platforms.
# Use lowercase only so that unique=True in st.lists also guarantees
# case-insensitive uniqueness (important on Windows/macOS).
_SAFE_CHARS = string.ascii_lowercase + string.digits + "_-"

# Strategy for valid directory names (won't collide with OS reserved names)
_dir_name_st = st.text(
    alphabet=_SAFE_CHARS,
    min_size=1,
    max_size=30,
).filter(
    lambda s: s.strip(" .") != "" and s.strip() != ""
)

# Strategy for file names that won't collide with directory names
_file_name_st = st.text(
    alphabet=_SAFE_CHARS,
    min_size=2,
    max_size=15,
).filter(
    lambda s: s.strip(" .") != "" and s.strip() != ""
).map(
    # Prefix with "f_" to avoid collisions with dir names
    lambda s: f"f_{s}"
)

# Strategy for glob-style ignore patterns
_ignore_pattern_st = st.one_of(
    # Patterns like "temp*"
    st.text(alphabet=string.ascii_lowercase, min_size=2, max_size=5).map(lambda n: n + "*"),
    # Patterns like "*backup"
    st.text(alphabet=string.ascii_lowercase, min_size=2, max_size=5).map(lambda n: "*" + n),
    # Exact name patterns drawn from the dir names strategy
    _dir_name_st,
)


@given(
    dir_names=st.lists(
        _dir_name_st,
        min_size=1,
        max_size=8,
        unique=True,
    ),
    file_names=st.lists(
        _file_name_st,
        min_size=0,
        max_size=3,
        unique=True,
    ),
    ignore_patterns=st.lists(
        _ignore_pattern_st,
        min_size=0,
        max_size=3,
    ),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_depth_1_entry_discovery(tmp_path: Path, dir_names, file_names, ignore_patterns):
    """After a scan, recorded entries equal exactly the depth-1 directories
    that survive exclusion. Non-directory children and ignored directories
    are excluded. Titles equal directory names (up to 255 chars) and paths
    are absolute resolved paths.
    """
    # Each example gets its own tmp directory and database to avoid
    # interference between hypothesis examples sharing the same tmp_path.
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            # Ensure file_names don't overlap with dir_names or the ignore filename
            file_names = [
                f for f in file_names
                if f not in dir_names and f != IGNORE_FILENAME
            ]

            # Build the directory tree: subdirectories + plain files
            tree_spec: dict = {}
            for dname in dir_names:
                tree_spec[dname] = {}  # empty subdirectory
            for fname in file_names:
                tree_spec[fname] = "file content"  # plain file (non-directory)

            # Add the .monocle-ignore file if there are patterns
            if ignore_patterns:
                ignore_content = "\n".join(ignore_patterns) + "\n"
                tree_spec[IGNORE_FILENAME] = ignore_content

            _make_tree(root, tree_spec)

            # Register the folder and scan
            add_folder(db, str(root))
            result = scan_all(db)

            # The scan should not have errors
            assert result.error is None, f"Scan failed with error: {result.error}"

            # Compute expected entries: depth-1 directories that survive exclusion
            expected_entries = set()
            for dname in dir_names:
                if not is_ignored(dname, ignore_patterns):
                    expected_entries.add(dname)

            # Fetch recorded entries from the database
            rows = db.execute(
                "SELECT title, path FROM install_entries"
            ).fetchall()

            recorded_titles = {row["title"] for row in rows}

            # --- Assertion 1: The set of recorded titles matches expected ---
            expected_titles = {name[:MAX_TITLE_LEN] for name in expected_entries}
            assert recorded_titles == expected_titles, (
                f"Recorded titles do not match expected.\n"
                f"  Expected: {sorted(expected_titles)}\n"
                f"  Recorded: {sorted(recorded_titles)}\n"
                f"  Ignore patterns: {ignore_patterns}\n"
                f"  Dir names: {dir_names}"
            )

            # --- Assertion 2: Non-directory children do NOT appear ---
            for fname in file_names:
                assert fname not in recorded_titles, (
                    f"Non-directory child {fname!r} appeared in recorded entries"
                )

            # --- Assertion 3: Ignored directories do NOT appear ---
            for dname in dir_names:
                if is_ignored(dname, ignore_patterns):
                    assert dname[:MAX_TITLE_LEN] not in recorded_titles, (
                        f"Ignored directory {dname!r} appeared in recorded entries"
                    )

            # --- Assertion 4: Paths are absolute and resolved ---
            for row in rows:
                entry_path = row["path"]
                assert os.path.isabs(entry_path), (
                    f"Entry path is not absolute: {entry_path!r}"
                )
                # The resolved path should match what Path.resolve() gives
                title = row["title"]
                expected_path = str((root / title).resolve())
                assert entry_path == expected_path, (
                    f"Entry path mismatch for {title!r}:\n"
                    f"  expected: {expected_path!r}\n"
                    f"  recorded: {entry_path!r}"
                )

            # --- Assertion 5: Title equals the directory name (up to 255 chars) ---
            for row in rows:
                title = row["title"]
                assert len(title) <= MAX_TITLE_LEN, (
                    f"Title exceeds MAX_TITLE_LEN: {title!r} (len={len(title)})"
                )
        finally:
            db.close()


# Feature: install-folder-library, Property 8: Scanning is idempotent
"""
**Validates: Requirements 2.1, 2.6**

Property 8: Scanning is idempotent
- Scanning the same folder structure twice with no disk changes between scans
  produces identical results (same entry count, same titles, same paths, same
  icon_file values). No duplicate entries exist (unique path_key).
"""


@given(
    dir_names=st.lists(
        _dir_name_st,
        min_size=1,
        max_size=5,
        unique=True,
    ),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_scan_idempotence(dir_names):  # noqa: C901
    """Scanning the same folder structure twice with no disk changes between
    scans produces identical results: same entry count, same titles, same
    paths, same icon_file values, and no duplicate entries.
    """
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            # Build a simple directory tree with subdirectories
            tree_spec: dict = {}
            for dname in dir_names:
                tree_spec[dname] = {}  # empty subdirectory

            _make_tree(root, tree_spec)

            # Register the folder
            add_folder(db, str(root))

            # --- First scan ---
            result1 = scan_all(db)
            assert result1.error is None, f"First scan failed: {result1.error}"

            rows1 = db.execute(
                "SELECT title, path, path_key, icon_file FROM install_entries ORDER BY path_key"
            ).fetchall()

            entries1 = [(row["title"], row["path"], row["path_key"], row["icon_file"]) for row in rows1]
            scanned1 = result1.scanned

            # --- Second scan (no disk changes) ---
            result2 = scan_all(db)
            assert result2.error is None, f"Second scan failed: {result2.error}"

            rows2 = db.execute(
                "SELECT title, path, path_key, icon_file FROM install_entries ORDER BY path_key"
            ).fetchall()

            entries2 = [(row["title"], row["path"], row["path_key"], row["icon_file"]) for row in rows2]
            scanned2 = result2.scanned

            # --- Assertion 1: scanned count is the same ---
            assert scanned1 == scanned2, (
                f"Scanned count changed between runs: {scanned1} vs {scanned2}"
            )

            # --- Assertion 2: The set of entries (title, path) is identical ---
            titles_paths1 = {(t, p) for t, p, _, _ in entries1}
            titles_paths2 = {(t, p) for t, p, _, _ in entries2}
            assert titles_paths1 == titles_paths2, (
                f"Entry (title, path) sets differ between scans.\n"
                f"  First:  {sorted(titles_paths1)}\n"
                f"  Second: {sorted(titles_paths2)}"
            )

            # --- Assertion 3: No duplicate entries (unique path_key) ---
            path_keys2 = [row["path_key"] for row in rows2]
            assert len(path_keys2) == len(set(path_keys2)), (
                f"Duplicate path_key entries found after second scan: "
                f"{[k for k in path_keys2 if path_keys2.count(k) > 1]}"
            )

            # --- Assertion 4: icon_file values are the same ---
            icon_files1 = {(t, icon) for t, _, _, icon in entries1}
            icon_files2 = {(t, icon) for t, _, _, icon in entries2}
            assert icon_files1 == icon_files2, (
                f"icon_file values differ between scans.\n"
                f"  First:  {sorted(icon_files1)}\n"
                f"  Second: {sorted(icon_files2)}"
            )

        finally:
            db.close()


# Feature: install-folder-library, Property 15: Recorded artwork tracks the disk within one scan
"""
**Validates: Requirements 3.5, 3.6**

Property 15: Recorded artwork tracks the disk within one scan
- After a scan, each entry's recorded `icon_file` matches the actual state of
  the icon files on disk (present or absent, correct name).
- When an icon is added to an entry directory, a rescan picks it up immediately.
- When an icon is removed from an entry directory, a rescan clears `icon_file`.
"""


# Strategy: icon file presence (None = no icon, "png" or "jpg" = which icon to create)
_icon_choice_st = st.sampled_from([None, "png", "jpg", "both"])


@given(
    dir_names=st.lists(
        _dir_name_st,
        min_size=1,
        max_size=6,
        unique=True,
    ),
    icon_choices=st.lists(
        _icon_choice_st,
        min_size=1,
        max_size=6,
    ),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_artwork_tracks_disk_within_one_scan(dir_names, icon_choices):
    """After a scan, each entry's recorded icon_file matches the actual state
    of the icon files on disk. Adding an icon and rescanning picks it up;
    removing an icon and rescanning clears it.
    """
    # Align icon_choices with dir_names (truncate or pad with None)
    choices = icon_choices[:len(dir_names)]
    while len(choices) < len(dir_names):
        choices.append(None)

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            # --- Phase 1: Build entries with optional icons, scan, verify ---
            _VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8  # minimal valid-ish PNG header
            _VALID_JPG = b"\xff\xd8\xff" + b"\x00" * 8  # minimal JPEG header

            for i, dname in enumerate(dir_names):
                entry_dir = root / dname
                entry_dir.mkdir(parents=True, exist_ok=True)
                choice = choices[i]
                if choice == "png":
                    (entry_dir / "Icon.png").write_bytes(_VALID_PNG)
                elif choice == "jpg":
                    (entry_dir / "Icon.jpg").write_bytes(_VALID_JPG)
                elif choice == "both":
                    (entry_dir / "Icon.png").write_bytes(_VALID_PNG)
                    (entry_dir / "Icon.jpg").write_bytes(_VALID_JPG)
                # else: no icon

            # Register the folder and scan
            add_folder(db, str(root))
            result = scan_all(db)
            assert result.error is None, f"Scan failed: {result.error}"

            # Verify icon_file for each entry matches the disk state
            rows = db.execute(
                "SELECT title, icon_file FROM install_entries"
            ).fetchall()
            recorded = {row["title"]: row["icon_file"] for row in rows}

            for i, dname in enumerate(dir_names):
                choice = choices[i]
                entry_dir = root / dname
                # Determine expected icon_file based on disk contents
                expected_icon = _expected_icon_for_dir(entry_dir)
                assert recorded.get(dname) == expected_icon, (
                    f"Phase 1 mismatch for {dname!r}: "
                    f"expected icon_file={expected_icon!r}, "
                    f"got {recorded.get(dname)!r} (choice={choice!r})"
                )

            # --- Phase 2: Add icons to entries that had none, rescan, verify (AC 3.5) ---
            for i, dname in enumerate(dir_names):
                if choices[i] is None:
                    entry_dir = root / dname
                    (entry_dir / "Icon.png").write_bytes(_VALID_PNG)

            result2 = scan_all(db)
            assert result2.error is None, f"Rescan (add) failed: {result2.error}"

            rows2 = db.execute(
                "SELECT title, icon_file FROM install_entries"
            ).fetchall()
            recorded2 = {row["title"]: row["icon_file"] for row in rows2}

            for i, dname in enumerate(dir_names):
                entry_dir = root / dname
                expected_icon = _expected_icon_for_dir(entry_dir)
                assert recorded2.get(dname) == expected_icon, (
                    f"Phase 2 (added) mismatch for {dname!r}: "
                    f"expected icon_file={expected_icon!r}, "
                    f"got {recorded2.get(dname)!r}"
                )
                # After adding, all entries should have an icon
                if choices[i] is None:
                    assert recorded2.get(dname) is not None, (
                        f"Phase 2: entry {dname!r} should have icon after add"
                    )

            # --- Phase 3: Remove all icons, rescan, verify (AC 3.6) ---
            for dname in dir_names:
                entry_dir = root / dname
                for icon_name in ("Icon.png", "Icon.jpg", "icon.png", "icon.jpg",
                                  "ICON.PNG", "ICON.JPG"):
                    icon_path = entry_dir / icon_name
                    if icon_path.exists():
                        icon_path.unlink()

            result3 = scan_all(db)
            assert result3.error is None, f"Rescan (remove) failed: {result3.error}"

            rows3 = db.execute(
                "SELECT title, icon_file FROM install_entries"
            ).fetchall()
            recorded3 = {row["title"]: row["icon_file"] for row in rows3}

            for dname in dir_names:
                assert recorded3.get(dname) is None, (
                    f"Phase 3 (removed) mismatch for {dname!r}: "
                    f"expected icon_file=None, got {recorded3.get(dname)!r}"
                )

        finally:
            db.close()


# Feature: install-folder-library, Property 16: Artwork detection failures degrade to no-artwork
"""
**Validates: Requirements 3.7**

Property 16: Artwork detection failures degrade to no-artwork
- When icon detection raises an OSError for an entry, the scanner records that
  entry with icon_file = NULL and lists it in artwork_failures, but the entry
  (title, path) is still recorded.
"""


@given(
    dir_names=st.lists(
        _dir_name_st,
        min_size=2,
        max_size=4,
        unique=True,
    ),
    fail_index=st.data(),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_artwork_detection_failures_degrade_to_no_artwork(dir_names, fail_index):
    """When select_icon_file raises an OSError for specific entries, those
    entries are still recorded with icon_file = NULL and appear in
    artwork_failures, while unaffected entries retain correct icon_file values.
    """
    from unittest.mock import patch

    # Pick one entry to fail icon detection
    idx = fail_index.draw(st.integers(min_value=0, max_value=len(dir_names) - 1))
    fail_name = dir_names[idx]

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            _VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8

            # Create subdirectories, each with an Icon.png
            for dname in dir_names:
                entry_dir = root / dname
                entry_dir.mkdir(parents=True, exist_ok=True)
                (entry_dir / "Icon.png").write_bytes(_VALID_PNG)

            # Register the folder
            add_folder(db, str(root))

            # Patch select_icon_file to raise OSError for the chosen entry
            original_select_icon_file = select_icon_file

            def _patched_select_icon_file(entry_dir: Path) -> str | None:
                if entry_dir.name == fail_name:
                    raise OSError(f"Permission denied: {entry_dir}")
                return original_select_icon_file(entry_dir)

            with patch(
                "monocle.install_folders.select_icon_file",
                side_effect=_patched_select_icon_file,
            ):
                result = scan_all(db)

            # --- The scan should not have a fatal error ---
            assert result.error is None, f"Scan failed with error: {result.error}"

            # --- Assertion 1: The failed entry name appears in artwork_failures ---
            assert fail_name in result.artwork_failures, (
                f"Expected {fail_name!r} in artwork_failures, "
                f"got {result.artwork_failures}"
            )

            # --- Assertion 2: The failed entry is still recorded with correct title/path ---
            rows = db.execute(
                "SELECT title, path, icon_file FROM install_entries"
            ).fetchall()
            recorded = {row["title"]: row for row in rows}

            assert fail_name in recorded, (
                f"Failed entry {fail_name!r} was not recorded in install_entries. "
                f"Recorded: {sorted(recorded.keys())}"
            )

            failed_row = recorded[fail_name]
            expected_path = str((root / fail_name).resolve())
            assert failed_row["path"] == expected_path, (
                f"Failed entry path mismatch: "
                f"expected {expected_path!r}, got {failed_row['path']!r}"
            )

            # --- Assertion 3: The failed entry has icon_file = NULL ---
            assert failed_row["icon_file"] is None, (
                f"Failed entry {fail_name!r} should have icon_file=NULL, "
                f"got {failed_row['icon_file']!r}"
            )

            # --- Assertion 4: Non-failed entries still have their icon recorded ---
            for dname in dir_names:
                if dname == fail_name:
                    continue
                assert dname in recorded, (
                    f"Non-failed entry {dname!r} missing from install_entries"
                )
                assert recorded[dname]["icon_file"] is not None, (
                    f"Non-failed entry {dname!r} should have icon_file set, "
                    f"got None"
                )

        finally:
            db.close()


def _expected_icon_for_dir(entry_dir: Path) -> str | None:
    """Determine the expected icon_file based on actual disk contents.

    Mirrors the selection logic: regular files, name in ICON_NAMES case-insensitively,
    size > 0, .png before .jpg, then case-sensitive name ascending.
    """
    from monocle.install_folders import ICON_NAMES

    candidates: list[str] = []
    try:
        for child in entry_dir.iterdir():
            if not child.is_file():
                continue
            if child.name.lower() not in ICON_NAMES:
                continue
            if child.stat().st_size == 0:
                continue
            candidates.append(child.name)
    except OSError:
        return None

    if not candidates:
        return None

    def sort_key(name: str) -> tuple[int, str]:
        ext = name.lower().rsplit(".", 1)[-1]
        ext_priority = 0 if ext == "png" else 1
        return (ext_priority, name)

    candidates.sort(key=sort_key)
    return candidates[0]


# Feature: install-folder-library, Property 9: Deleted directories are pruned without touching disk
"""
**Validates: Requirements 2.5**

Property 9: Deleted directories are pruned without touching disk
- After an initial scan, if some subdirectories are deleted from disk, a second
  scan removes those entries from the DB without deleting any files on disk.
- Only remaining directories appear in the DB after the second scan.
- Files in the remaining directories are untouched.
"""


@given(
    dir_names=st.lists(
        _dir_name_st,
        min_size=2,
        max_size=5,
        unique=True,
    ),
    delete_data=st.data(),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_pruning_deleted_directories(dir_names, delete_data):
    """After an initial scan, if some subdirectories are deleted from disk,
    a second scan removes those entries from the DB without deleting any
    files on disk. Files in the remaining directories are untouched.
    """
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            # Build a directory tree: each subdirectory gets a marker file
            tree_spec: dict = {}
            for dname in dir_names:
                tree_spec[dname] = {"marker.txt": f"content of {dname}"}

            _make_tree(root, tree_spec)

            # Register the folder and perform the first scan
            add_folder(db, str(root))
            result1 = scan_all(db)
            assert result1.error is None, f"First scan failed: {result1.error}"

            # Verify all directories are recorded
            rows1 = db.execute("SELECT title FROM install_entries").fetchall()
            recorded1 = {row["title"] for row in rows1}
            assert recorded1 == set(dir_names), (
                f"First scan did not record all directories.\n"
                f"  Expected: {sorted(dir_names)}\n"
                f"  Recorded: {sorted(recorded1)}"
            )

            # Randomly select a subset (1 to N-1) to delete from disk
            num_to_delete = delete_data.draw(
                st.integers(min_value=1, max_value=len(dir_names) - 1)
            )
            indices_to_delete = delete_data.draw(
                st.lists(
                    st.sampled_from(range(len(dir_names))),
                    min_size=num_to_delete,
                    max_size=num_to_delete,
                    unique=True,
                )
            )
            deleted_names = {dir_names[i] for i in indices_to_delete}
            remaining_names = set(dir_names) - deleted_names

            # Delete the selected directories from disk
            for dname in deleted_names:
                shutil.rmtree(root / dname)

            # Snapshot the marker files in remaining directories before 2nd scan
            remaining_markers = {}
            for dname in remaining_names:
                marker_path = root / dname / "marker.txt"
                assert marker_path.exists(), (
                    f"Marker file missing in remaining dir {dname!r} before second scan"
                )
                remaining_markers[dname] = marker_path.read_text(encoding="utf-8")

            # --- Second scan ---
            result2 = scan_all(db)
            assert result2.error is None, f"Second scan failed: {result2.error}"

            # --- Assertion 1: Only remaining directories are in the DB ---
            rows2 = db.execute("SELECT title FROM install_entries").fetchall()
            recorded2 = {row["title"] for row in rows2}
            assert recorded2 == remaining_names, (
                f"After pruning, recorded entries do not match remaining dirs.\n"
                f"  Expected (remaining): {sorted(remaining_names)}\n"
                f"  Recorded: {sorted(recorded2)}\n"
                f"  Deleted: {sorted(deleted_names)}"
            )

            # --- Assertion 2: Deleted directories are gone from the DB ---
            for dname in deleted_names:
                assert dname not in recorded2, (
                    f"Deleted directory {dname!r} still appears in the DB"
                )

            # --- Assertion 3: Files in remaining directories are untouched ---
            for dname in remaining_names:
                marker_path = root / dname / "marker.txt"
                assert marker_path.exists(), (
                    f"Marker file in remaining dir {dname!r} was deleted during scan"
                )
                current_content = marker_path.read_text(encoding="utf-8")
                assert current_content == remaining_markers[dname], (
                    f"Marker file content changed in {dname!r}.\n"
                    f"  Before scan: {remaining_markers[dname]!r}\n"
                    f"  After scan:  {current_content!r}"
                )

        finally:
            db.close()


# Feature: install-folder-library, Property 10: Unreadable folders and subdirectories are skipped, never destructive
"""
**Validates: Requirements 2.7, 2.8, 2.12**

Property 10: Unreadable folders and subdirectories are skipped, never destructive
- When a configured folder is missing from disk, the scanner skips it without
  deleting existing entries; existing entries for that folder remain unchanged.
- When the ignore file is unreadable (invalid bytes), the folder is scanned
  with no patterns and appears in `unreadable_ignore_files`.
"""


@given(
    dir_names=st.lists(
        _dir_name_st,
        min_size=2,
        max_size=4,
        unique=True,
    ),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_skipped_missing_folder_preserves_entries(dir_names):
    """When a configured folder is missing from disk, the scanner skips it
    without deleting existing entries; existing entries for that folder remain
    unchanged and the folder path appears in skipped_folders.
    """
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            # Build a directory tree with 2-4 subdirectories
            tree_spec: dict = {}
            for dname in dir_names:
                tree_spec[dname] = {"data.bin": f"content of {dname}"}

            _make_tree(root, tree_spec)

            # Register the folder and scan to populate entries
            add_folder(db, str(root))
            result1 = scan_all(db)
            assert result1.error is None, f"Initial scan failed: {result1.error}"

            # Verify all directories were recorded
            rows1 = db.execute(
                "SELECT id, title, path, path_key, icon_file FROM install_entries ORDER BY title"
            ).fetchall()
            entries_before = [
                (row["title"], row["path"], row["path_key"], row["icon_file"])
                for row in rows1
            ]
            assert len(entries_before) == len(dir_names), (
                f"Expected {len(dir_names)} entries, got {len(entries_before)}"
            )

            # Capture the normalized folder path used by the scanner
            folder_row = db.execute(
                "SELECT path FROM install_folders"
            ).fetchone()
            registered_folder_path = folder_row["path"]

            # Delete (rename) the root folder from disk to simulate "missing"
            missing_path = Path(td + "_gone")
            root.rename(missing_path)

            # Scan again — folder is now missing from disk
            result2 = scan_all(db)
            assert result2.error is None, f"Second scan failed: {result2.error}"

            # --- Assertion 1: the folder path is in skipped_folders ---
            assert registered_folder_path in result2.skipped_folders, (
                f"Missing folder not in skipped_folders.\n"
                f"  Expected: {registered_folder_path!r}\n"
                f"  skipped_folders: {result2.skipped_folders}"
            )

            # --- Assertion 2: all pre-existing entries remain unchanged ---
            rows2 = db.execute(
                "SELECT id, title, path, path_key, icon_file FROM install_entries ORDER BY title"
            ).fetchall()
            entries_after = [
                (row["title"], row["path"], row["path_key"], row["icon_file"])
                for row in rows2
            ]
            assert entries_after == entries_before, (
                f"Entries changed after scanning a missing folder.\n"
                f"  Before: {entries_before}\n"
                f"  After:  {entries_after}"
            )

        finally:
            # Restore the folder so tempfile cleanup works
            if missing_path.exists() and not root.exists():
                missing_path.rename(root)
            db.close()


# Windows reserved device names that cannot be used as directory names
_WIN_RESERVED = frozenset(
    n.upper() for n in (
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    )
)

# Strategy for dir names safe on Windows (filters reserved device names)
_safe_dir_name_st = _dir_name_st.filter(
    lambda s: s.upper() not in _WIN_RESERVED
)


@given(
    dir_names=st.lists(
        _safe_dir_name_st,
        min_size=2,
        max_size=4,
        unique=True,
    ),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_skipped_unreadable_ignore_file_scans_all(dir_names):
    """When the ignore file is unreadable (invalid bytes), the folder is
    scanned with no patterns (all subdirs included) and the folder path
    appears in `unreadable_ignore_files`.
    """
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            # Build a directory tree with subdirectories
            tree_spec: dict = {}
            for dname in dir_names:
                tree_spec[dname] = {}

            # Write an unreadable .monocle-ignore file (invalid UTF-8 bytes)
            tree_spec[IGNORE_FILENAME] = b"\xfe\xff\x80\x81\xc0\xc1\xff\xfe" * 10

            _make_tree(root, tree_spec)

            # Register the folder and scan
            add_folder(db, str(root))
            result = scan_all(db)
            assert result.error is None, f"Scan failed: {result.error}"

            # Capture the normalized folder path used by the scanner
            folder_row = db.execute(
                "SELECT path FROM install_folders"
            ).fetchone()
            registered_folder_path = folder_row["path"]

            # --- Assertion 1: folder path appears in unreadable_ignore_files ---
            assert registered_folder_path in result.unreadable_ignore_files, (
                f"Folder not in unreadable_ignore_files.\n"
                f"  Expected: {registered_folder_path!r}\n"
                f"  unreadable_ignore_files: {result.unreadable_ignore_files}"
            )

            # --- Assertion 2: all subdirectories are included (no patterns applied) ---
            rows = db.execute(
                "SELECT title FROM install_entries"
            ).fetchall()
            recorded_titles = {row["title"] for row in rows}
            expected_titles = set(dir_names)
            assert recorded_titles == expected_titles, (
                f"With unreadable ignore file, not all subdirs were scanned.\n"
                f"  Expected: {sorted(expected_titles)}\n"
                f"  Recorded: {sorted(recorded_titles)}"
            )

            # --- Assertion 3: no entries were skipped or lost ---
            assert len(recorded_titles) == len(dir_names), (
                f"Expected {len(dir_names)} entries, got {len(recorded_titles)}"
            )

        finally:
            db.close()


# Feature: install-folder-library, Property 11: Reported scan count equals persisted entry count
"""
**Validates: Requirements 2.9**

Property 11: Reported scan count equals persisted entry count
- After a scan completes without error, `result.scanned` equals the total
  number of rows in `install_entries` across all configured folders (excluding
  skipped entries).
"""


@given(
    dir_names=st.lists(
        _safe_dir_name_st,
        min_size=1,
        max_size=6,
        unique=True,
    ),
    ignore_patterns=st.lists(
        _ignore_pattern_st,
        min_size=0,
        max_size=3,
    ),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_reported_scan_count_equals_persisted_entry_count(dir_names, ignore_patterns):
    """After a scan completes without error, result.scanned equals the total
    number of rows in install_entries across all configured folders (excluding
    entries skipped by ignore patterns).
    """
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            # Build the directory tree with subdirectories
            tree_spec: dict = {}
            for dname in dir_names:
                tree_spec[dname] = {}  # empty subdirectory

            # Optionally add a .monocle-ignore file with patterns
            if ignore_patterns:
                ignore_content = "\n".join(ignore_patterns) + "\n"
                tree_spec[IGNORE_FILENAME] = ignore_content

            _make_tree(root, tree_spec)

            # Register the folder and scan
            add_folder(db, str(root))
            result = scan_all(db)

            # The scan should complete without error
            assert result.error is None, f"Scan failed with error: {result.error}"

            # Count persisted entries in the database
            row = db.execute("SELECT COUNT(*) AS cnt FROM install_entries").fetchone()
            persisted_count = row["cnt"] if isinstance(row, sqlite3.Row) else row[0]

            # --- Property assertion: reported scan count equals persisted entry count ---
            assert result.scanned == persisted_count, (
                f"result.scanned ({result.scanned}) != persisted entry count ({persisted_count}).\n"
                f"  dir_names: {dir_names}\n"
                f"  ignore_patterns: {ignore_patterns}"
            )

        finally:
            db.close()


# Feature: install-folder-library, Property 17: Entry listings expose the artwork state
"""
**Validates: Requirements 3.4, 4.1, 8.1**

Property 17: Entry listings expose the artwork state
- `list_entries` returns records that include the `icon_file` field (either a
  filename or None), and entries are ordered by `title COLLATE NOCASE`.
- Each returned dict has keys: id, title, path, icon_file, updated_at, folder_id, folder_path.
- icon_file matches disk state after a scan.
"""


from monocle.install_folders import list_entries


# Strategy: icon presence per entry directory
_entry_icon_st = st.sampled_from([None, "png", "jpg"])


@given(
    dir_names=st.lists(
        _safe_dir_name_st,
        min_size=1,
        max_size=8,
        unique=True,
    ),
    icon_choices=st.lists(
        _entry_icon_st,
        min_size=1,
        max_size=8,
    ),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_entry_listings_expose_artwork_state(dir_names, icon_choices):
    """list_entries returns records that include the icon_file field matching
    the disk state, with all expected keys present, and results ordered by
    title COLLATE NOCASE.
    """
    # Align icon_choices with dir_names
    choices = icon_choices[:len(dir_names)]
    while len(choices) < len(dir_names):
        choices.append(None)

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            _VALID_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
            _VALID_JPG = b"\xff\xd8\xff" + b"\x00" * 8

            # Create entry directories with optional icon files
            for i, dname in enumerate(dir_names):
                entry_dir = root / dname
                entry_dir.mkdir(parents=True, exist_ok=True)
                choice = choices[i]
                if choice == "png":
                    (entry_dir / "Icon.png").write_bytes(_VALID_PNG)
                elif choice == "jpg":
                    (entry_dir / "Icon.jpg").write_bytes(_VALID_JPG)
                # else: no icon

            # Register the folder and scan
            add_folder(db, str(root))
            result = scan_all(db)
            assert result.error is None, f"Scan failed: {result.error}"

            # Call list_entries
            entries = list_entries(db)

            # --- Assertion 1: Each entry has all required keys ---
            required_keys = {"id", "title", "path", "path_key", "icon_file", "updated_at", "folder_id", "folder_path"}
            for entry in entries:
                assert set(entry.keys()) == required_keys, (
                    f"Entry keys mismatch.\n"
                    f"  Expected: {sorted(required_keys)}\n"
                    f"  Got: {sorted(entry.keys())}"
                )

            # --- Assertion 2: icon_file matches disk state ---
            entry_by_title = {e["title"]: e for e in entries}
            for i, dname in enumerate(dir_names):
                assert dname in entry_by_title, (
                    f"Entry {dname!r} not found in list_entries result"
                )
                entry = entry_by_title[dname]
                entry_dir = root / dname
                expected_icon = _expected_icon_for_dir(entry_dir)
                assert entry["icon_file"] == expected_icon, (
                    f"icon_file mismatch for {dname!r}: "
                    f"expected {expected_icon!r}, got {entry['icon_file']!r} "
                    f"(choice={choices[i]!r})"
                )

            # --- Assertion 3: Results are sorted by title COLLATE NOCASE ---
            titles = [e["title"] for e in entries]
            sorted_titles = sorted(titles, key=lambda t: t.lower())
            assert titles == sorted_titles, (
                f"Entries not sorted by title case-insensitively.\n"
                f"  Got:      {titles}\n"
                f"  Expected: {sorted_titles}"
            )

            # --- Assertion 4: Correct number of entries ---
            assert len(entries) == len(dir_names), (
                f"Expected {len(dir_names)} entries, got {len(entries)}"
            )

        finally:
            db.close()


# Feature: install-folder-library, Property 12: An aborted scan changes nothing
"""
**Validates: Requirements 2.10**

Property 12: An aborted scan changes nothing
- If a scan is aborted (raises an unexpected exception internally), the pre-scan
  entry set remains unchanged, and `result.scanned == 0` with an error message.
- The scanner wraps the scan in a single transaction and rolls back on any
  unexpected exception, so no creations, updates, or deletions from the
  terminated scan are applied.
"""

from unittest.mock import patch


@given(
    dir_names=st.lists(
        _safe_dir_name_st,
        min_size=2,
        max_size=4,
        unique=True,
    ),
)
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_aborted_scan_changes_nothing(dir_names):
    """If a scan is aborted (raises an unexpected exception internally), the
    pre-scan entry set remains unchanged, and result.scanned == 0 with an
    error message.
    """
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = _fresh_db()

        try:
            # Build a directory tree with subdirectories
            tree_spec: dict = {}
            for dname in dir_names:
                tree_spec[dname] = {"data.txt": f"content of {dname}"}

            _make_tree(root, tree_spec)

            # Register the folder and perform a successful initial scan to
            # establish a baseline set of entries.
            add_folder(db, str(root))
            result1 = scan_all(db)
            assert result1.error is None, f"Initial scan failed: {result1.error}"

            # Snapshot the baseline entries
            rows_before = db.execute(
                "SELECT id, title, path, path_key, icon_file FROM install_entries ORDER BY path_key"
            ).fetchall()
            entries_before = [
                (row["title"], row["path"], row["path_key"], row["icon_file"])
                for row in rows_before
            ]
            assert len(entries_before) == len(dir_names), (
                f"Expected {len(dir_names)} baseline entries, got {len(entries_before)}"
            )

            # Simulate an aborted scan by patching _scan_one_folder to raise
            # sqlite3.OperationalError. This triggers the ROLLBACK path in
            # _scan_all_locked, simulating a mid-scan abort.
            with patch(
                "monocle.install_folders._scan_one_folder",
                side_effect=sqlite3.OperationalError("simulated abort: disk I/O error"),
            ):
                result2 = scan_all(db)

            # --- Assertion 1: result.scanned == 0 ---
            assert result2.scanned == 0, (
                f"Expected result.scanned == 0 after abort, got {result2.scanned}"
            )

            # --- Assertion 2: result.error is not None ---
            assert result2.error is not None, (
                "Expected result.error to contain an error message after abort, "
                "got None"
            )

            # --- Assertion 3: The entry set is unchanged from the baseline ---
            rows_after = db.execute(
                "SELECT id, title, path, path_key, icon_file FROM install_entries ORDER BY path_key"
            ).fetchall()
            entries_after = [
                (row["title"], row["path"], row["path_key"], row["icon_file"])
                for row in rows_after
            ]
            assert entries_after == entries_before, (
                f"Entry set changed after aborted scan.\n"
                f"  Before: {entries_before}\n"
                f"  After:  {entries_after}"
            )

        finally:
            db.close()
