# Feature: install-folder-library, Property 1: Folder path normalization is idempotent and case-stable
"""Property-based tests for install folder path normalization.

**Validates: Requirements 1.3, 1.7**

Property 1: Folder path normalization is idempotent and case-stable
- normalize_folder_path applied twice yields the same result as applied once.
- path_key of a normalized path is stable (same value on repeated calls).
"""

import os
import string
import tempfile
from pathlib import Path

import pytest
import hypothesis.strategies as st
from hypothesis import given, settings, HealthCheck

from monocle.install_folders import normalize_folder_path, path_key
from tests.conftest import is_windows_reserved_name


# ---------------------------------------------------------------------------
# Strategy: generate directory names that are valid on the current OS
# ---------------------------------------------------------------------------

# Characters safe for directory names: letters, digits, and a few punctuation
# marks that won't collide with OS-reserved characters.
_SAFE_ALPHABET = string.ascii_letters + string.digits + " _-."

_dir_name_strategy = st.text(
    alphabet=_SAFE_ALPHABET,
    min_size=1,
    max_size=20,
).filter(
    # Filter out names that are only dots/spaces (invalid on Windows),
    # names with trailing spaces or dots (Windows strips them), and
    # reserved device names (they never become real directories).
    lambda s: (
        s.strip(" .") != ""
        and s == s.rstrip(" .")
        and not is_windows_reserved_name(s)
    )
)


@given(
    segments=st.lists(_dir_name_strategy, min_size=1, max_size=4),
)
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_normalization_idempotent_and_case_stable(tmp_path: Path, segments):
    """Normalizing a path twice gives the same result as normalizing once,
    and path_key is stable across calls on the normalized form.
    """
    # Build a real directory so resolve() can work
    target = tmp_path
    for seg in segments:
        target = target / seg

    # Create the directory on disk so normalize_folder_path can resolve it
    target.mkdir(parents=True, exist_ok=True)

    raw_path = str(target)

    # First normalization
    once = normalize_folder_path(raw_path)

    # Second normalization (idempotence)
    twice = normalize_folder_path(once)
    assert twice == once, (
        f"normalize_folder_path is not idempotent:\n"
        f"  once  = {once!r}\n"
        f"  twice = {twice!r}"
    )

    # Case-stability: path_key of the normalized path is consistent
    key1 = path_key(once)
    key2 = path_key(once)
    assert key1 == key2, (
        f"path_key is not stable:\n"
        f"  key1 = {key1!r}\n"
        f"  key2 = {key2!r}"
    )

    # Also verify path_key of the double-normalized path matches
    key_twice = path_key(twice)
    assert key_twice == key1, (
        f"path_key differs after double normalization:\n"
        f"  key(once)  = {key1!r}\n"
        f"  key(twice) = {key_twice!r}"
    )


# Feature: install-folder-library, Property 2: Invalid folder submissions are rejected without changing the store
"""Property-based tests for rejected folder submissions.

**Validates: Requirements 1.5, 1.6**

Property 2: Invalid folder submissions are rejected without changing the store
- Calling add_folder with invalid paths (empty, whitespace-only, non-existent,
  pointing to a file, or extremely long) raises ValueError and does NOT modify
  the database.
"""

from monocle.install_folders import add_folder


# Strategy: generate invalid paths from several categories
_invalid_path_strategy = st.one_of(
    # Empty string
    st.just(""),
    # Whitespace-only strings
    st.integers(min_value=1, max_value=20).map(lambda n: " " * n),
    # Extremely long paths (over 4096 characters)
    st.text(
        alphabet=string.ascii_letters + string.digits + "/\\",
        min_size=4097,
        max_size=5000,
    ),
)


@given(invalid_path=_invalid_path_strategy)
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_rejected_folder_submissions_no_store_change(db, tmp_path: Path, invalid_path):
    """Invalid folder submissions raise ValueError and leave the store unchanged.

    Tests empty strings, whitespace-only, and paths exceeding MAX_PATH_LEN.
    """
    # Count existing rows before the attempt
    row_count_before = db.execute(
        "SELECT COUNT(*) FROM install_folders"
    ).fetchone()[0]

    with pytest.raises(ValueError):
        add_folder(db, invalid_path)

    # Verify no rows were added
    row_count_after = db.execute(
        "SELECT COUNT(*) FROM install_folders"
    ).fetchone()[0]
    assert row_count_after == row_count_before, (
        f"Store was modified by invalid path {invalid_path!r}:\n"
        f"  rows before = {row_count_before}\n"
        f"  rows after  = {row_count_after}"
    )


@given(data=st.data())
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_rejected_nonexistent_paths_no_store_change(db, tmp_path: Path, data):
    """Paths that don't exist on disk raise ValueError and leave the store unchanged."""
    # Generate a random suffix to ensure the path doesn't exist
    suffix = data.draw(
        st.text(alphabet=string.ascii_lowercase + string.digits, min_size=4, max_size=20)
    )
    nonexistent = str(tmp_path / f"nonexistent_{suffix}")

    # Count existing rows before the attempt
    row_count_before = db.execute(
        "SELECT COUNT(*) FROM install_folders"
    ).fetchone()[0]

    with pytest.raises(ValueError):
        add_folder(db, nonexistent)

    # Verify no rows were added
    row_count_after = db.execute(
        "SELECT COUNT(*) FROM install_folders"
    ).fetchone()[0]
    assert row_count_after == row_count_before, (
        f"Store was modified by nonexistent path {nonexistent!r}:\n"
        f"  rows before = {row_count_before}\n"
        f"  rows after  = {row_count_after}"
    )


@given(data=st.data())
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_rejected_file_paths_no_store_change(db, tmp_path: Path, data):
    """Paths pointing to files (not directories) raise ValueError and leave the store unchanged."""
    # Generate a file name and create an actual file
    filename = data.draw(
        st.text(alphabet=string.ascii_lowercase + string.digits, min_size=1, max_size=20)
        .filter(lambda s: s.strip() != "" and not is_windows_reserved_name(s))
    )
    file_path = tmp_path / filename
    file_path.write_text("not a directory", encoding="utf-8")

    # Count existing rows before the attempt
    row_count_before = db.execute(
        "SELECT COUNT(*) FROM install_folders"
    ).fetchone()[0]

    with pytest.raises(ValueError):
        add_folder(db, str(file_path))

    # Verify no rows were added
    row_count_after = db.execute(
        "SELECT COUNT(*) FROM install_folders"
    ).fetchone()[0]
    assert row_count_after == row_count_before, (
        f"Store was modified by file path {str(file_path)!r}:\n"
        f"  rows before = {row_count_before}\n"
        f"  rows after  = {row_count_after}"
    )


# Feature: install-folder-library, Property 3: Adding a folder is idempotent
"""Property-based tests for add folder idempotence.

**Validates: Requirements 1.7**

Property 3: Adding a folder is idempotent
- Adding the same folder path multiple times always returns the same record
  and never increases the row count beyond 1 for that path_key.
"""


@given(times=st.integers(min_value=2, max_value=5))
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_add_folder_idempotent(db, tmp_path: Path, times):
    """Adding the same folder path N times returns the same record each time
    and never increases the install_folders row count beyond 1 for that path_key.
    """
    # Use tmp_path as a real, existing directory
    folder_path = str(tmp_path)

    # First add establishes the record
    first_result = add_folder(db, folder_path)

    # Subsequent adds must return the exact same record
    for i in range(times - 1):
        result = add_folder(db, folder_path)
        assert result["id"] == first_result["id"], (
            f"Call {i + 2}: id changed from {first_result['id']} to {result['id']}"
        )
        assert result["path"] == first_result["path"], (
            f"Call {i + 2}: path changed from {first_result['path']!r} to {result['path']!r}"
        )
        assert result["added_at"] == first_result["added_at"], (
            f"Call {i + 2}: added_at changed from {first_result['added_at']!r} to {result['added_at']!r}"
        )

    # Verify exactly one row exists for this path_key in the database
    key = path_key(first_result["path"])
    row_count = db.execute(
        "SELECT COUNT(*) FROM install_folders WHERE path_key = ?", (key,)
    ).fetchone()[0]
    assert row_count == 1, (
        f"Expected exactly 1 row for path_key {key!r}, found {row_count}"
    )

    # Verify path_key in the database is consistent with path_key() function
    row = db.execute(
        "SELECT path_key FROM install_folders WHERE id = ?", (first_result["id"],)
    ).fetchone()
    assert row[0] == key, (
        f"Database path_key {row[0]!r} does not match computed path_key {key!r}"
    )


# Feature: install-folder-library, Property 4: Configured folders round-trip through the store
"""Property-based tests for folder round-tripping.

**Validates: Requirements 1.1, 1.10, 8.1**

Property 4: Configured folders round-trip through the store
- Adding N distinct folders and then calling list_folders returns exactly those
  N folders with their original paths intact, ordered by path ignoring case.
"""

from monocle.install_folders import list_folders


@given(
    dir_names=st.lists(
        st.text(
            alphabet=string.ascii_letters + string.digits + " _-",
            min_size=1,
            max_size=20,
        ).filter(
            lambda s: (
                s.strip(" .-") != ""
                and s == s.rstrip(" .")
                and not is_windows_reserved_name(s)
            )
        ),
        min_size=1,
        max_size=5,
        unique_by=str.casefold,
    )
)
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_configured_folders_round_trip(db, tmp_path: Path, dir_names):
    """Adding N distinct folders and listing them returns exactly those N folders
    with correct fields, ordered by path case-insensitively.
    """
    # Clear store between hypothesis examples (db fixture is function-scoped)
    db.execute("DELETE FROM install_entries")
    db.execute("DELETE FROM install_folders")
    db.commit()

    # Create distinct directories on disk and add them to the store
    added_records = []
    for name in dir_names:
        folder = tmp_path / name
        folder.mkdir(parents=True, exist_ok=True)
        record = add_folder(db, str(folder))
        added_records.append(record)

    # Retrieve all folders via list_folders
    result = list_folders(db)

    # Exactly N folders should be returned
    assert len(result) == len(dir_names), (
        f"Expected {len(dir_names)} folders, got {len(result)}"
    )

    # Each record must have the required fields: id, path, added_at
    for row in result:
        assert "id" in row, f"Missing 'id' in row: {row}"
        assert "path" in row, f"Missing 'path' in row: {row}"
        assert "added_at" in row, f"Missing 'added_at' in row: {row}"
        assert isinstance(row["id"], int), f"'id' is not an int: {row['id']}"
        assert isinstance(row["path"], str), f"'path' is not a str: {row['path']}"
        assert isinstance(row["added_at"], str), f"'added_at' is not a str: {row['added_at']}"

    # The paths returned must match the resolved paths we added
    added_paths = {r["path"] for r in added_records}
    returned_paths = {r["path"] for r in result}
    assert returned_paths == added_paths, (
        f"Returned paths do not match added paths:\n"
        f"  added    = {sorted(added_paths)}\n"
        f"  returned = {sorted(returned_paths)}"
    )

    # Verify ordering: results should be sorted by path COLLATE NOCASE
    paths_in_order = [r["path"] for r in result]
    expected_order = sorted(paths_in_order, key=lambda p: p.lower())
    assert paths_in_order == expected_order, (
        f"Results not sorted by path case-insensitively:\n"
        f"  got      = {paths_in_order}\n"
        f"  expected = {expected_order}"
    )


# Feature: install-folder-library, Property 5: Removing a folder deletes its entries and only its entries
"""Property-based tests for scoped folder removal.

**Validates: Requirements 1.8, 1.9, 8.4**

Property 5: Removing a folder deletes its entries and only its entries
- When folder A is removed, all entries belonging to folder A are deleted.
- Entries belonging to folder B remain unchanged.
- Files on disk under both folders are unchanged.
- remove_folder returns False for non-existent folder IDs.
"""

from monocle.install_folders import remove_folder, scan_all


_safe_dir_name = st.text(
    alphabet=string.ascii_letters + string.digits + "_-",
    min_size=1,
    max_size=15,
).filter(
    lambda s: s.strip(" .-") != "" and not is_windows_reserved_name(s)
)


@given(
    sub_dirs_a=st.lists(
        _safe_dir_name,
        min_size=1,
        max_size=3,
        unique_by=str.casefold,
    ),
    sub_dirs_b=st.lists(
        _safe_dir_name,
        min_size=1,
        max_size=3,
        unique_by=str.casefold,
    ),
)
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_scoped_removal_deletes_only_target_entries(
    db, tmp_path: Path, sub_dirs_a, sub_dirs_b
):
    """Removing folder A deletes its entries and only its entries;
    folder B's entries remain unchanged and files on disk are untouched.
    """
    # Clear store between hypothesis examples
    db.execute("DELETE FROM install_entries")
    db.execute("DELETE FROM install_folders")
    db.commit()

    # Create two distinct root folders with subdirectories
    # Use exist_ok=True since tmp_path is reused across hypothesis examples
    folder_a = tmp_path / "folder_a"
    folder_b = tmp_path / "folder_b"
    folder_a.mkdir(exist_ok=True)
    folder_b.mkdir(exist_ok=True)

    # Clean out any leftover subdirectories from prior examples
    import shutil
    for child in folder_a.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
    for child in folder_b.iterdir():
        if child.is_dir():
            shutil.rmtree(child)

    for sub in sub_dirs_a:
        (folder_a / sub).mkdir(parents=True, exist_ok=True)

    for sub in sub_dirs_b:
        (folder_b / sub).mkdir(parents=True, exist_ok=True)

    # Add both folders and scan to create entries
    record_a = add_folder(db, str(folder_a))
    record_b = add_folder(db, str(folder_b))
    scan_all(db)

    # Verify entries exist for both folders before removal
    entries_a_before = db.execute(
        "SELECT id, title, path FROM install_entries WHERE folder_id = ?",
        (record_a["id"],),
    ).fetchall()
    entries_b_before = db.execute(
        "SELECT id, title, path FROM install_entries WHERE folder_id = ?",
        (record_b["id"],),
    ).fetchall()

    assert len(entries_a_before) == len(sub_dirs_a), (
        f"Expected {len(sub_dirs_a)} entries for folder A, got {len(entries_a_before)}"
    )
    assert len(entries_b_before) == len(sub_dirs_b), (
        f"Expected {len(sub_dirs_b)} entries for folder B, got {len(entries_b_before)}"
    )

    # Snapshot folder B entries for later comparison
    b_entries_snapshot = [
        {"id": dict(r)["id"], "title": dict(r)["title"], "path": dict(r)["path"]}
        for r in entries_b_before
    ]

    # Record files on disk before removal
    files_a_before = set(p.name for p in folder_a.iterdir())
    files_b_before = set(p.name for p in folder_b.iterdir())

    # Remove folder A
    result = remove_folder(db, record_a["id"])
    assert result is True, "remove_folder should return True for existing folder"

    # Verify folder A's entries are gone
    entries_a_after = db.execute(
        "SELECT id FROM install_entries WHERE folder_id = ?",
        (record_a["id"],),
    ).fetchall()
    assert len(entries_a_after) == 0, (
        f"Expected 0 entries for removed folder A, got {len(entries_a_after)}"
    )

    # Verify folder A's record is gone
    folder_a_row = db.execute(
        "SELECT id FROM install_folders WHERE id = ?", (record_a["id"],)
    ).fetchone()
    assert folder_a_row is None, "Folder A record should be deleted"

    # Verify folder B's entries are unchanged
    entries_b_after = db.execute(
        "SELECT id, title, path FROM install_entries WHERE folder_id = ?",
        (record_b["id"],),
    ).fetchall()
    b_entries_after = [
        {"id": dict(r)["id"], "title": dict(r)["title"], "path": dict(r)["path"]}
        for r in entries_b_after
    ]
    assert b_entries_after == b_entries_snapshot, (
        f"Folder B entries changed after removing folder A:\n"
        f"  before = {b_entries_snapshot}\n"
        f"  after  = {b_entries_after}"
    )

    # Verify folder B's record still exists
    folder_b_row = db.execute(
        "SELECT id FROM install_folders WHERE id = ?", (record_b["id"],)
    ).fetchone()
    assert folder_b_row is not None, "Folder B record should still exist"

    # Verify files on disk are unchanged (AC 1.9)
    files_a_after = set(p.name for p in folder_a.iterdir())
    files_b_after = set(p.name for p in folder_b.iterdir())
    assert files_a_after == files_a_before, (
        f"Files in folder A on disk changed after removal:\n"
        f"  before = {files_a_before}\n"
        f"  after  = {files_a_after}"
    )
    assert files_b_after == files_b_before, (
        f"Files in folder B on disk changed after removal:\n"
        f"  before = {files_b_before}\n"
        f"  after  = {files_b_after}"
    )


@given(
    fake_id=st.integers(min_value=9000, max_value=99999),
)
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_scoped_removal_returns_false_for_nonexistent_id(db, fake_id):
    """remove_folder returns False when given a non-existent folder ID (AC 8.4)."""
    # Clear store between hypothesis examples
    db.execute("DELETE FROM install_entries")
    db.execute("DELETE FROM install_folders")
    db.commit()

    result = remove_folder(db, fake_id)
    assert result is False, (
        f"remove_folder({fake_id}) should return False for non-existent ID, got {result}"
    )


# Feature: install-folder-library, Property 6: Install storage is disjoint from offline storage
"""Property-based tests for install/offline storage isolation.

**Validates: Requirements 1.12**

Property 6: Install storage is disjoint from offline storage
- Adding an install folder never creates or modifies offline_folders/offline_games rows.
- Adding an offline folder never creates or modifies install_folders/install_entries rows.
"""

from monocle import offline as offline_mod


def _snapshot_offline(conn):
    """Take a snapshot of offline_folders and offline_games tables."""
    folders = conn.execute(
        "SELECT id, path, added_at FROM offline_folders ORDER BY id"
    ).fetchall()
    games = conn.execute(
        "SELECT id, folder_id, title, path, has_capsule, updated_at FROM offline_games ORDER BY id"
    ).fetchall()
    return (
        [dict(r) for r in folders],
        [dict(r) for r in games],
    )


def _snapshot_install(conn):
    """Take a snapshot of install_folders and install_entries tables."""
    folders = conn.execute(
        "SELECT id, path, path_key, added_at FROM install_folders ORDER BY id"
    ).fetchall()
    entries = conn.execute(
        "SELECT id, folder_id, title, path, path_key, icon_file, updated_at FROM install_entries ORDER BY id"
    ).fetchall()
    return (
        [dict(r) for r in folders],
        [dict(r) for r in entries],
    )


@given(
    dir_names=st.lists(
        st.text(
            alphabet=string.ascii_letters + string.digits + "_-",
            min_size=1,
            max_size=15,
        ).filter(lambda s: s.strip(" .-") != ""),
        min_size=1,
        max_size=3,
        unique_by=str.casefold,
    )
)
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_storage_isolation_install_does_not_affect_offline(db, tmp_path: Path, dir_names):
    """Adding install folders and scanning never creates or modifies
    offline_folders or offline_games rows.
    """
    # Clear both stores
    db.execute("DELETE FROM install_entries")
    db.execute("DELETE FROM install_folders")
    db.execute("DELETE FROM offline_games")
    db.execute("DELETE FROM offline_folders")
    db.commit()

    # Pre-seed an offline folder with a game to ensure it's not disturbed
    offline_root = tmp_path / "offline_root"
    offline_root.mkdir(exist_ok=True)
    (offline_root / "OfflineGameA").mkdir(exist_ok=True)
    offline_mod.add_folder(db, str(offline_root))
    offline_mod.scan_all(db)

    # Snapshot the offline tables before install operations
    offline_before = _snapshot_offline(db)

    # Create directories and add them as install folders
    for name in dir_names:
        install_dir = tmp_path / f"install_{name}"
        install_dir.mkdir(exist_ok=True)
        # Create a subdirectory so scan finds entries
        (install_dir / "SomeGame").mkdir(exist_ok=True)
        add_folder(db, str(install_dir))

    # Scan install folders
    scan_all(db)

    # Snapshot the offline tables after install operations
    offline_after = _snapshot_offline(db)

    # Offline storage must be completely unchanged
    assert offline_after == offline_before, (
        "Install folder operations modified offline storage:\n"
        f"  offline_folders before = {offline_before[0]}\n"
        f"  offline_folders after  = {offline_after[0]}\n"
        f"  offline_games before   = {offline_before[1]}\n"
        f"  offline_games after    = {offline_after[1]}"
    )


@given(
    dir_names=st.lists(
        st.text(
            alphabet=string.ascii_letters + string.digits + "_-",
            min_size=1,
            max_size=15,
        ).filter(lambda s: s.strip(" .-") != ""),
        min_size=1,
        max_size=3,
        unique_by=str.casefold,
    )
)
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_storage_isolation_offline_does_not_affect_install(db, tmp_path: Path, dir_names):
    """Adding offline folders and scanning never creates or modifies
    install_folders or install_entries rows.
    """
    # Clear both stores
    db.execute("DELETE FROM install_entries")
    db.execute("DELETE FROM install_folders")
    db.execute("DELETE FROM offline_games")
    db.execute("DELETE FROM offline_folders")
    db.commit()

    # Pre-seed an install folder with an entry to ensure it's not disturbed
    install_root = tmp_path / "install_root"
    install_root.mkdir(exist_ok=True)
    (install_root / "InstalledGameA").mkdir(exist_ok=True)
    add_folder(db, str(install_root))
    scan_all(db)

    # Snapshot the install tables before offline operations
    install_before = _snapshot_install(db)

    # Create directories and add them as offline folders
    for name in dir_names:
        offline_dir = tmp_path / f"offline_{name}"
        offline_dir.mkdir(exist_ok=True)
        # Create a subdirectory so scan finds games
        (offline_dir / "SomeOfflineGame").mkdir(exist_ok=True)
        offline_mod.add_folder(db, str(offline_dir))

    # Scan offline folders
    offline_mod.scan_all(db)

    # Snapshot the install tables after offline operations
    install_after = _snapshot_install(db)

    # Install storage must be completely unchanged
    assert install_after == install_before, (
        "Offline folder operations modified install storage:\n"
        f"  install_folders before = {install_before[0]}\n"
        f"  install_folders after  = {install_after[0]}\n"
        f"  install_entries before = {install_before[1]}\n"
        f"  install_entries after  = {install_after[1]}"
    )
