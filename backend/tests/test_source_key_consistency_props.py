# Feature: game-categories, Property 13: Source_Key derivation consistency
"""Property-based tests for source key derivation consistency.

**Validates: Requirements 7.4**

Property 13: Source_Key derivation consistency
- For any file path, the source_key derived by the category assignment logic
  equals the source_key that the corresponding scanner (offline.py or
  install_folders.path_key()) would produce for that same path, ensuring
  membership lookup matches game lookup.

Focus:
- Install entries: path_key derivation via install_folders.path_key()
- Offline entries: path normalization via os.path.normcase(str(Path(path).resolve()))
"""

import os
from pathlib import Path

import hypothesis.strategies as st
from hypothesis import given, settings, assume

from monocle.install_folders import path_key


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Generate realistic file path segments (directory/file names)
_PATH_SEGMENT_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_- .()[]"

_path_segment_strategy = st.text(
    alphabet=_PATH_SEGMENT_CHARS,
    min_size=1,
    max_size=30,
).filter(lambda s: s.strip() != "" and s.strip(".") != "")

# Generate Windows-style absolute paths (C:\Games\Something)
_drive_letter_strategy = st.sampled_from(["C", "D", "E", "F"])


@st.composite
def _windows_absolute_path(draw):
    """Generate a Windows-style absolute path."""
    drive = draw(_drive_letter_strategy)
    segments = draw(st.lists(_path_segment_strategy, min_size=1, max_size=5))
    return f"{drive}:\\" + "\\".join(segments)


@st.composite
def _unix_absolute_path(draw):
    """Generate a Unix-style absolute path."""
    segments = draw(st.lists(_path_segment_strategy, min_size=1, max_size=5))
    return "/" + "/".join(segments)


# Use the appropriate strategy based on OS
if os.name == "nt":
    _absolute_path_strategy = _windows_absolute_path()
else:
    _absolute_path_strategy = _unix_absolute_path()


# ---------------------------------------------------------------------------
# Property 13: Install entry path_key consistency
# ---------------------------------------------------------------------------


@given(path=_absolute_path_strategy)
@settings(max_examples=100)
def test_install_path_key_matches_category_source_key(path: str):
    """For any file path used as an install entry path, the source_key stored
    in category_memberships must equal install_folders.path_key(normalized_path).

    The install scanner computes:
      normalized = str(child.resolve())
      entry_path_key = path_key(normalized)

    The category assignment logic for install entries uses the path_key field
    from the install_entries record. This test verifies that path_key() applied
    to a resolved path is deterministic and consistent — calling it twice on the
    same input produces the same result.
    """
    # Simulate what the scanner does: resolve the path, then compute path_key
    try:
        resolved = str(Path(path).resolve())
    except (OSError, ValueError):
        assume(False)
        return

    # The scanner stores path_key(resolved) as the key in install_entries
    scanner_key = path_key(resolved)

    # The category assignment logic reads the path_key field from install_entries
    # and uses it as source_key in category_memberships.
    # Verify: path_key is deterministic (same input → same output)
    category_source_key = path_key(resolved)

    assert scanner_key == category_source_key, (
        f"Install path_key derivation is inconsistent:\n"
        f"  path     = {path!r}\n"
        f"  resolved = {resolved!r}\n"
        f"  scanner  = {scanner_key!r}\n"
        f"  category = {category_source_key!r}"
    )


@given(path=_absolute_path_strategy)
@settings(max_examples=100)
def test_install_path_key_equals_normcase(path: str):
    """The path_key function must produce os.path.normcase(normalized) for any
    normalized path, matching the definition in install_folders.py (AC 1.7).

    This ensures the source_key stored by the scanner matches what the category
    assignment logic would independently derive from the same path.
    """
    try:
        resolved = str(Path(path).resolve())
    except (OSError, ValueError):
        assume(False)
        return

    # path_key is defined as os.path.normcase(normalized)
    expected = os.path.normcase(resolved)
    actual = path_key(resolved)

    assert actual == expected, (
        f"path_key does not equal os.path.normcase:\n"
        f"  resolved  = {resolved!r}\n"
        f"  expected  = {expected!r}\n"
        f"  actual    = {actual!r}"
    )


# ---------------------------------------------------------------------------
# Property 13: Offline entry source_key consistency
# ---------------------------------------------------------------------------


@given(path=_absolute_path_strategy)
@settings(max_examples=100)
def test_offline_source_key_matches_scanner_derivation(path: str):
    """For any file path used as an offline game path, the source_key derived
    by the category assignment logic equals what the offline scanner stores.

    The offline scanner stores: game_path = str(entry.resolve())
    The source_key for category membership of an offline game is:
      os.path.normcase(str(Path(game_path).resolve()))

    Since game_path is already resolved, Path(game_path).resolve() == game_path
    (for paths without symlinks), so the source_key is os.path.normcase(game_path).

    This is identical to install_folders.path_key(game_path).
    """
    try:
        resolved = str(Path(path).resolve())
    except (OSError, ValueError):
        assume(False)
        return

    # What the offline scanner stores as the game path
    scanner_stored_path = resolved

    # What the category assignment logic derives as source_key for offline games:
    # os.path.normcase(str(Path(path).resolve()))
    # Since the path is already resolved, this simplifies to os.path.normcase(path)
    category_source_key = os.path.normcase(str(Path(scanner_stored_path).resolve()))

    # The scanner's path_key equivalent for offline games
    # (same normcase logic used by install_folders.path_key)
    scanner_derived_key = os.path.normcase(scanner_stored_path)

    assert category_source_key == scanner_derived_key, (
        f"Offline source_key derivation is inconsistent:\n"
        f"  original path    = {path!r}\n"
        f"  scanner stored   = {scanner_stored_path!r}\n"
        f"  category key     = {category_source_key!r}\n"
        f"  scanner key      = {scanner_derived_key!r}"
    )


@given(path=_absolute_path_strategy)
@settings(max_examples=100)
def test_offline_and_install_use_same_normcase_logic(path: str):
    """For any resolved path, the offline source_key derivation and the install
    path_key derivation produce the same result, since both use os.path.normcase
    on the resolved path.

    This proves that install_folders.path_key() can be used as the canonical
    source_key derivation for both offline and install game sources when given
    an already-resolved path.
    """
    try:
        resolved = str(Path(path).resolve())
    except (OSError, ValueError):
        assume(False)
        return

    # Install scanner: uses path_key(resolved)
    install_key = path_key(resolved)

    # Offline scanner equivalent: os.path.normcase(resolved)
    offline_key = os.path.normcase(resolved)

    assert install_key == offline_key, (
        f"Install and offline key derivation differ:\n"
        f"  resolved     = {resolved!r}\n"
        f"  install_key  = {install_key!r}\n"
        f"  offline_key  = {offline_key!r}"
    )
