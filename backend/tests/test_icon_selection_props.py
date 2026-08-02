# Feature: install-folder-library, Property 14: Icon selection picks one deterministic winner
"""Property-based tests for icon selection.

**Validates: Requirements 3.1, 3.2, 3.3, 3.8**

Property 14: Icon selection picks one deterministic winner
- Given a set of candidate files (some valid icon names, some not),
  `select_icon_file` always returns either None (no valid candidates)
  or exactly one deterministic winner.
- Calling select_icon_file twice on the same directory yields the same result.
- The returned name follows priority rules:
  - Must be a valid icon name (case-insensitive match to ICON_NAMES)
  - Must have size > 0
  - .png preferred over .jpg
  - Case-sensitive ascending name breaks ties within same extension
"""

import uuid
from pathlib import Path

import hypothesis.strategies as st
from hypothesis import given, settings, HealthCheck

from monocle.install_folders import ICON_NAMES, select_icon_file
from tests.conftest import make_tree


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Valid icon names (case variations of Icon.png and Icon.jpg)
_valid_icon_names = st.sampled_from([
    "Icon.png", "icon.png", "ICON.PNG",
    "Icon.jpg", "icon.jpg", "ICON.JPG",
])

# Invalid names that should never be selected
_invalid_names = st.sampled_from([
    "Cover.png", "Icon.jpeg", "readme.txt",
])

# File size (0 means zero-byte, which should be excluded)
_file_size = st.integers(min_value=0, max_value=100)

# A file spec: (name, size_bytes)
_valid_file_spec = st.tuples(_valid_icon_names, _file_size)
_invalid_file_spec = st.tuples(_invalid_names, _file_size)

# Generate a mixed list of file specs
_file_specs = st.lists(
    st.one_of(_valid_file_spec, _invalid_file_spec),
    min_size=0,
    max_size=8,
)


# ---------------------------------------------------------------------------
# Property test
# ---------------------------------------------------------------------------


@given(file_specs=_file_specs)
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_icon_selection_deterministic_winner(tmp_path: Path, file_specs):
    """select_icon_file always returns None or exactly one deterministic winner
    that follows the documented priority rules.
    """
    # Deduplicate by name (case-insensitive on Windows, case-sensitive otherwise)
    # to avoid filesystem conflicts when writing files
    seen_names: set[str] = set()
    unique_specs: list[tuple[str, int]] = []
    for name, size in file_specs:
        # On case-insensitive file systems, only keep the first occurrence
        # of each lowered name to avoid OS-level name collisions
        key = name.lower()
        if key not in seen_names:
            seen_names.add(key)
            unique_specs.append((name, size))

    # Build the directory structure (unique per hypothesis example)
    entry_dir = tmp_path / uuid.uuid4().hex
    entry_dir.mkdir()
    for name, size in unique_specs:
        file_path = entry_dir / name
        file_path.write_bytes(b"x" * size)

    # Call select_icon_file twice to verify determinism
    result1 = select_icon_file(entry_dir)
    result2 = select_icon_file(entry_dir)

    assert result1 == result2, (
        f"select_icon_file is not deterministic:\n"
        f"  first call:  {result1!r}\n"
        f"  second call: {result2!r}\n"
        f"  files: {unique_specs}"
    )

    # Determine which candidates are valid: name matches ICON_NAMES
    # case-insensitively AND size > 0
    valid_candidates = [
        name for name, size in unique_specs
        if name.lower() in ICON_NAMES and size > 0
    ]

    if not valid_candidates:
        # No valid candidates → must return None
        assert result1 is None, (
            f"Expected None when no valid candidates exist, got {result1!r}\n"
            f"  files: {unique_specs}"
        )
    else:
        # Must return one of the valid candidates
        assert result1 is not None, (
            f"Expected a winner from valid candidates {valid_candidates}, got None\n"
            f"  files: {unique_specs}"
        )
        assert result1 in valid_candidates, (
            f"Winner {result1!r} is not among valid candidates {valid_candidates}\n"
            f"  files: {unique_specs}"
        )

        # Verify priority rules:
        # 1) .png preferred over .jpg
        # 2) Case-sensitive ascending name breaks ties within same extension
        def sort_key(name: str) -> tuple[int, str]:
            ext = name.lower().rsplit(".", 1)[-1]
            ext_priority = 0 if ext == "png" else 1
            return (ext_priority, name)

        expected_winner = sorted(valid_candidates, key=sort_key)[0]
        assert result1 == expected_winner, (
            f"Winner {result1!r} does not match expected {expected_winner!r}\n"
            f"  valid candidates: {valid_candidates}\n"
            f"  sorted order: {sorted(valid_candidates, key=sort_key)}\n"
            f"  files: {unique_specs}"
        )
