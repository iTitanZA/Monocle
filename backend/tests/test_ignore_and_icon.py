"""Tests for load_ignore_patterns, is_ignored, and select_icon_file."""

import os
from pathlib import Path

import pytest

from monocle.install_folders import (
    IGNORE_FILENAME,
    is_ignored,
    load_ignore_patterns,
    select_icon_file,
)
from tests.conftest import make_tree


# ---------------------------------------------------------------------------
# load_ignore_patterns
# ---------------------------------------------------------------------------


class TestLoadIgnorePatterns:
    """Tests for load_ignore_patterns."""

    def test_no_ignore_file_returns_empty_patterns_and_readable(self, tmp_path):
        patterns, readable = load_ignore_patterns(tmp_path)
        assert patterns == []
        assert readable is True

    def test_empty_ignore_file(self, tmp_path):
        (tmp_path / IGNORE_FILENAME).write_text("", encoding="utf-8")
        patterns, readable = load_ignore_patterns(tmp_path)
        assert patterns == []
        assert readable is True

    def test_blank_lines_dropped(self, tmp_path):
        content = "\n\n  \n\t\n"
        (tmp_path / IGNORE_FILENAME).write_text(content, encoding="utf-8")
        patterns, readable = load_ignore_patterns(tmp_path)
        assert patterns == []
        assert readable is True

    def test_comment_lines_dropped(self, tmp_path):
        content = "# comment\n  # indented comment\npattern1\n"
        (tmp_path / IGNORE_FILENAME).write_text(content, encoding="utf-8")
        patterns, readable = load_ignore_patterns(tmp_path)
        assert patterns == ["pattern1"]
        assert readable is True

    def test_valid_patterns_returned(self, tmp_path):
        content = "*.tmp\nbackup*\nOld Games\n"
        (tmp_path / IGNORE_FILENAME).write_text(content, encoding="utf-8")
        patterns, readable = load_ignore_patterns(tmp_path)
        assert patterns == ["*.tmp", "backup*", "Old Games"]
        assert readable is True

    def test_leading_whitespace_stripped(self, tmp_path):
        content = "  pattern1\n\tpattern2\n"
        (tmp_path / IGNORE_FILENAME).write_text(content, encoding="utf-8")
        patterns, readable = load_ignore_patterns(tmp_path)
        assert patterns == ["pattern1", "pattern2"]
        assert readable is True

    def test_unreadable_file_returns_not_readable(self, tmp_path):
        ignore_path = tmp_path / IGNORE_FILENAME
        # Write invalid UTF-8 bytes to trigger UnicodeDecodeError
        ignore_path.write_bytes(b"\xff\xfe\x00\x01\x80\x81\x82")
        patterns, readable = load_ignore_patterns(tmp_path)
        assert patterns == []
        assert readable is False


# ---------------------------------------------------------------------------
# is_ignored
# ---------------------------------------------------------------------------


class TestIsIgnored:
    """Tests for is_ignored."""

    def test_empty_patterns_never_ignores(self):
        assert is_ignored("anything", []) is False

    def test_exact_name_match_case_insensitive(self):
        assert is_ignored("GameA", ["gamea"]) is True
        assert is_ignored("gamea", ["GameA"]) is True
        assert is_ignored("GAMEA", ["gamea"]) is True

    def test_glob_pattern_star(self):
        assert is_ignored("backup_old", ["backup*"]) is True
        assert is_ignored("BACKUP_old", ["backup*"]) is True
        assert is_ignored("mybackup", ["backup*"]) is False

    def test_glob_pattern_question_mark(self):
        assert is_ignored("GameA", ["Game?"]) is True
        assert is_ignored("GameAB", ["Game?"]) is False

    def test_multiple_patterns_any_match(self):
        patterns = ["*.tmp", "backup*", "Old Games"]
        assert is_ignored("file.tmp", patterns) is True
        assert is_ignored("backup_2024", patterns) is True
        assert is_ignored("Old Games", patterns) is True
        assert is_ignored("NewGame", patterns) is False

    def test_no_match_returns_false(self):
        assert is_ignored("GameX", ["GameY", "GameZ"]) is False


# ---------------------------------------------------------------------------
# select_icon_file
# ---------------------------------------------------------------------------


class TestSelectIconFile:
    """Tests for select_icon_file."""

    def test_no_icon_returns_none(self, tmp_path):
        make_tree(tmp_path, {"entry": {"setup.exe": "data"}})
        assert select_icon_file(tmp_path / "entry") is None

    def test_single_icon_png(self, tmp_path):
        make_tree(tmp_path, {"entry": {"Icon.png": b"\x89PNG\r\n\x1a\ndata"}})
        assert select_icon_file(tmp_path / "entry") == "Icon.png"

    def test_single_icon_jpg(self, tmp_path):
        make_tree(tmp_path, {"entry": {"Icon.jpg": b"\xff\xd8\xffdata"}})
        assert select_icon_file(tmp_path / "entry") == "Icon.jpg"

    def test_case_insensitive_match(self, tmp_path):
        make_tree(tmp_path, {"entry": {"icon.PNG": b"\x89PNG\r\n\x1a\ndata"}})
        assert select_icon_file(tmp_path / "entry") == "icon.PNG"

    def test_icon_jpeg_not_recognized(self, tmp_path):
        """Icon.jpeg is NOT a valid icon name."""
        make_tree(tmp_path, {"entry": {"Icon.jpeg": b"\xff\xd8\xffdata"}})
        assert select_icon_file(tmp_path / "entry") is None

    def test_icon_png_bak_not_recognized(self, tmp_path):
        """Icon.png.bak is NOT a valid icon name."""
        make_tree(tmp_path, {"entry": {"Icon.png.bak": b"\x89PNG\r\n\x1a\ndata"}})
        assert select_icon_file(tmp_path / "entry") is None

    def test_cover_png_not_recognized(self, tmp_path):
        """Cover.png is NOT a valid icon name."""
        make_tree(tmp_path, {"entry": {"Cover.png": b"\x89PNG\r\n\x1a\ndata"}})
        assert select_icon_file(tmp_path / "entry") is None

    def test_zero_byte_file_not_candidate(self, tmp_path):
        """A 0-byte Icon.png is not a valid candidate (AC 3.8)."""
        make_tree(tmp_path, {"entry": {"Icon.png": b""}})
        assert select_icon_file(tmp_path / "entry") is None

    def test_directory_named_icon_not_candidate(self, tmp_path):
        """A directory named Icon.png is NOT a valid candidate (AC 3.8)."""
        make_tree(tmp_path, {"entry": {"Icon.png": {"nested": "file"}}})
        assert select_icon_file(tmp_path / "entry") is None

    def test_png_preferred_over_jpg(self, tmp_path):
        """When both exist, .png is preferred over .jpg (AC 3.2)."""
        make_tree(tmp_path, {
            "entry": {
                "Icon.png": b"\x89PNG\r\n\x1a\ndata",
                "Icon.jpg": b"\xff\xd8\xffdata",
            }
        })
        assert select_icon_file(tmp_path / "entry") == "Icon.png"

    @pytest.mark.skipif(
        os.name == "nt",
        reason="Windows filesystem is case-insensitive; cannot create two files differing only in case",
    )
    def test_case_sensitive_name_tiebreaker(self, tmp_path):
        """Among same extension, case-sensitive ascending name wins (AC 3.2)."""
        make_tree(tmp_path, {
            "entry": {
                "icon.png": b"\x89PNG\r\n\x1a\ndata",
                "Icon.png": b"\x89PNG\r\n\x1a\ndata",
            }
        })
        # 'I' < 'i' in ASCII, so "Icon.png" sorts before "icon.png"
        assert select_icon_file(tmp_path / "entry") == "Icon.png"

    def test_png_extension_priority_different_cases(self, tmp_path):
        """Among multiple .png variants on case-sensitive FS, sort by name ascending."""
        # Use different valid icon extensions to test priority without
        # needing case-sensitive filenames
        make_tree(tmp_path, {
            "entry": {
                "ICON.jpg": b"\xff\xd8\xffdata",
                "icon.png": b"\x89PNG\r\n\x1a\ndata",
            }
        })
        # .png always beats .jpg regardless of name case
        assert select_icon_file(tmp_path / "entry") == "icon.png"

    def test_empty_directory_returns_none(self, tmp_path):
        make_tree(tmp_path, {"entry": {}})
        assert select_icon_file(tmp_path / "entry") is None

    def test_oserror_propagates(self, tmp_path):
        """OSError from iterdir should propagate (AC 3.7)."""
        nonexistent = tmp_path / "does_not_exist"
        with pytest.raises(OSError):
            select_icon_file(nonexistent)

    def test_nested_icon_ignored(self, tmp_path):
        """Icons in subdirectories are ignored - only direct children count."""
        make_tree(tmp_path, {
            "entry": {
                "subdir": {
                    "Icon.png": b"\x89PNG\r\n\x1a\ndata",
                },
            }
        })
        assert select_icon_file(tmp_path / "entry") is None

    def test_preserves_actual_filename(self, tmp_path):
        """Returns the filename as it exists on disk, preserving case."""
        make_tree(tmp_path, {"entry": {"ICON.PNG": b"\x89PNG\r\n\x1a\ndata"}})
        assert select_icon_file(tmp_path / "entry") == "ICON.PNG"
