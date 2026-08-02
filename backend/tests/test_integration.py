"""Integration tests for the install-folder-library feature.

- TestFolderLifecycle: End-to-end folder lifecycle (Requirements 1.8, 1.9, 2.1, 3.1, 8.1)
- TestIGDBLiveSearch: Opt-in IGDB live search (Requirements 6.1, 6.2, 6.3)
"""

import os
from pathlib import Path

import pytest

from monocle import igdb
from monocle.install_folders import add_folder, list_entries, list_folders, remove_folder, scan_all


class TestFolderLifecycle:
    """Full lifecycle: add folder, scan, list entries, remove, verify cleanup."""

    def test_add_scan_list_remove_lifecycle(self, db, tmp_path: Path):
        """Add a temp folder with two entries (one with Icon.png), scan,
        list entries, remove the folder, assert entries are gone and the
        temp directory is untouched on disk.
        """
        # 1. Create a temp directory with two subdirectories:
        #    "GameA" (with Icon.png) and "GameB" (without)
        game_a = tmp_path / "GameA"
        game_a.mkdir()
        icon_file = game_a / "Icon.png"
        icon_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)

        game_b = tmp_path / "GameB"
        game_b.mkdir()

        # 2. Add the folder (AC 1.3, 8.1)
        folder = add_folder(db, str(tmp_path))
        assert folder["id"] is not None
        assert folder["path"] == str(tmp_path.resolve())
        assert folder["added_at"] is not None

        # Verify the folder appears in the list (AC 8.1)
        folders = list_folders(db)
        assert len(folders) == 1
        assert folders[0]["path"] == folder["path"]

        # 3. Scan (AC 2.1, 3.1)
        result = scan_all(db)
        assert result.error is None
        assert result.scanned == 2

        # 4. List entries and verify (AC 3.1, 8.1)
        entries = list_entries(db)
        assert len(entries) == 2

        # Entries are ordered by title COLLATE NOCASE, so GameA first
        entries_by_title = {e["title"]: e for e in entries}

        assert "GameA" in entries_by_title
        assert "GameB" in entries_by_title

        # GameA has Icon.png detected
        assert entries_by_title["GameA"]["icon_file"] == "Icon.png"
        # GameB has no icon
        assert entries_by_title["GameB"]["icon_file"] is None

        # Verify each entry has the expected fields (AC 8.1)
        for entry in entries:
            assert "id" in entry
            assert "title" in entry
            assert "path" in entry
            assert "icon_file" in entry
            assert "updated_at" in entry
            assert "folder_id" in entry
            assert "folder_path" in entry
            assert entry["folder_id"] == folder["id"]
            assert entry["folder_path"] == folder["path"]

        # 5. Remove the folder (AC 1.8)
        removed = remove_folder(db, folder["id"])
        assert removed is True

        # 6. Verify: no entries in install_entries, no folders in install_folders (AC 1.8)
        entries_after = list_entries(db)
        assert len(entries_after) == 0

        folders_after = list_folders(db)
        assert len(folders_after) == 0

        # Also verify directly via SQL that no rows remain
        entry_count = db.execute("SELECT COUNT(*) FROM install_entries").fetchone()[0]
        assert entry_count == 0

        folder_count = db.execute("SELECT COUNT(*) FROM install_folders").fetchone()[0]
        assert folder_count == 0

        # 7. Verify: temp directory and its contents are still on disk (AC 1.9)
        assert tmp_path.exists()
        assert game_a.exists()
        assert game_b.exists()
        assert icon_file.exists()
        assert icon_file.read_bytes() == b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


_IGDB_SKIP_REASON = "IGDB credentials not configured"
_has_igdb_credentials = bool(
    os.environ.get("TWITCH_CLIENT_ID") and os.environ.get("TWITCH_CLIENT_SECRET")
)


@pytest.mark.skipif(not _has_igdb_credentials, reason=_IGDB_SKIP_REASON)
class TestIGDBLiveSearch:
    """Opt-in live IGDB integration test.

    Validates Requirements 6.1, 6.2, 6.3 by performing a real IGDB search
    and cover fetch, asserting the response shapes that select_match and
    select_cover depend on.
    """

    def test_search_and_cover_shape(self):
        """Search for a well-known title and verify the response shapes."""
        # Step 1: Search IGDB for a known title
        search_resp = igdb.post_raw("games", igdb.search_body("dark souls"))
        assert search_resp.status_code == 200

        matches = search_resp.json()
        assert isinstance(matches, list)
        assert len(matches) > 0, "Expected at least one match for 'dark souls'"

        # Step 2: Each match must have the fields select_match depends on
        for match in matches:
            assert isinstance(match, dict)
            assert "id" in match, "Match missing 'id' field"
            assert "name" in match, "Match missing 'name' field"
            assert isinstance(match["id"], int)
            assert isinstance(match["name"], str)

        # Step 3: If the first match has a cover, fetch covers and verify shape
        first_match = matches[0]
        if first_match.get("cover") is not None:
            game_id = first_match["id"]
            covers_resp = igdb.post_raw("covers", igdb.covers_body(game_id))
            assert covers_resp.status_code == 200

            covers = covers_resp.json()
            assert isinstance(covers, list)
            assert len(covers) > 0, f"Expected covers for game {game_id}"

            # Each cover must have the fields select_cover depends on
            for cover in covers:
                assert isinstance(cover, dict)
                assert "image_id" in cover, "Cover missing 'image_id' field"
                assert "width" in cover, "Cover missing 'width' field"
                assert "height" in cover, "Cover missing 'height' field"
                assert isinstance(cover["image_id"], str)
                assert isinstance(cover["width"], int)
                assert isinstance(cover["height"], int)
