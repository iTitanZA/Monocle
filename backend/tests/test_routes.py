"""Route contract tests for install-folder API endpoints.

Uses FastAPI's TestClient (starlette) to assert HTTP status codes and
response payload keys for each install-folder endpoint.

Requirements satisfied: 1.5, 1.6, 1.11, 2.14, 5.9, 7.1, 7.12, 8.1, 8.4, 8.5
"""

import sqlite3
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from monocle.serve import app
from monocle.db import init_db
import monocle.install_folders as install_folders_module
import monocle.install_artwork as install_artwork_module


@pytest.fixture(autouse=True)
def setup_test_db(tmp_path):
    """Override app.state.db_path with a temp DB for each test."""
    db_path = str(tmp_path / "test.db")
    init_db(db_path)
    app.state.db_path = db_path
    yield db_path


@pytest.fixture
def client():
    """Return a TestClient for the FastAPI app."""
    return TestClient(app)


# --------------------------------------------------------------------------
# 400 - Invalid path (AC 1.5, 1.6)
# --------------------------------------------------------------------------


class TestInvalidPath:
    def test_empty_path_returns_400(self, client):
        resp = client.post("/install/folders", json={"path": ""})
        assert resp.status_code == 400
        body = resp.json()
        assert "detail" in body

    def test_whitespace_path_returns_400(self, client):
        resp = client.post("/install/folders", json={"path": "   "})
        assert resp.status_code == 400
        body = resp.json()
        assert "detail" in body


# --------------------------------------------------------------------------
# 400 - Missing IGDB credentials (AC 7.1)
# --------------------------------------------------------------------------


class TestMissingCredentials:
    def test_fetch_without_credentials_returns_400(self, client, monkeypatch):
        monkeypatch.setenv("TWITCH_CLIENT_ID", "")
        monkeypatch.setenv("TWITCH_CLIENT_SECRET", "")
        resp = client.post(
            "/install/artwork/fetch", json={"overwrite": False}
        )
        assert resp.status_code == 400
        body = resp.json()
        assert "detail" in body
        assert "TWITCH_CLIENT_ID" in body["detail"] or "credentials" in body["detail"].lower()


# --------------------------------------------------------------------------
# 404 - Unknown folder ID (AC 8.4)
# --------------------------------------------------------------------------


class TestUnknownFolderId:
    def test_delete_nonexistent_folder_returns_404(self, client):
        resp = client.delete("/install/folders/99999")
        assert resp.status_code == 404
        body = resp.json()
        assert "detail" in body


# --------------------------------------------------------------------------
# 409 - Double scan (AC 2.14)
# --------------------------------------------------------------------------


class TestDoubleScan:
    def test_concurrent_scan_returns_409(self, client):
        # Acquire the scan lock to simulate a scan in progress
        acquired = install_folders_module._scan_lock.acquire(blocking=False)
        assert acquired, "Could not acquire scan lock for test setup"
        try:
            resp = client.post("/install/scan")
            assert resp.status_code == 409
            body = resp.json()
            assert "detail" in body
            assert "already" in body["detail"].lower()
        finally:
            install_folders_module._scan_lock.release()


# --------------------------------------------------------------------------
# 409 - Double fetch (AC 5.9)
# --------------------------------------------------------------------------


class TestDoubleFetch:
    def test_concurrent_fetch_returns_409(self, client, monkeypatch):
        # Simulate a fetch already running by setting the state directly
        with install_artwork_module._fetch_lock:
            install_artwork_module._state["running"] = True

        try:
            monkeypatch.setenv("TWITCH_CLIENT_ID", "test_id")
            monkeypatch.setenv("TWITCH_CLIENT_SECRET", "test_secret")
            resp = client.post(
                "/install/artwork/fetch", json={"overwrite": False}
            )
            assert resp.status_code == 409
            body = resp.json()
            assert "detail" in body
            assert "already" in body["detail"].lower()
        finally:
            with install_artwork_module._fetch_lock:
                install_artwork_module._state["running"] = False


# --------------------------------------------------------------------------
# 500 - Injected sqlite3.Error (AC 1.11, 8.5)
# --------------------------------------------------------------------------


class TestDatabaseError:
    def test_list_folders_db_error_returns_500(self, client):
        with patch.object(
            install_folders_module,
            "list_folders",
            side_effect=sqlite3.Error("disk I/O error"),
        ):
            resp = client.get("/install/folders")
        assert resp.status_code == 500
        body = resp.json()
        assert "detail" in body
        assert "unavailable" in body["detail"].lower()


# --------------------------------------------------------------------------
# 200 - With a failure-bearing report (AC 7.12)
# --------------------------------------------------------------------------


class TestSuccessWithFailures:
    def test_fetch_report_with_failures_returns_200(self, client, monkeypatch):
        """A fetch run that completes with failures still returns 200."""
        mock_report = install_artwork_module.FetchReport(
            updated=1,
            overwritten=0,
            skipped=2,
            failed=1,
            total=4,
            entries=[
                install_artwork_module.EntryOutcome(
                    id=1, title="Game A", status="updated"
                ),
                install_artwork_module.EntryOutcome(
                    id=2, title="Game B", status="skipped"
                ),
                install_artwork_module.EntryOutcome(
                    id=3, title="Game C", status="skipped"
                ),
                install_artwork_module.EntryOutcome(
                    id=4,
                    title="Game D",
                    status="failed",
                    reason="no match found",
                ),
            ],
            rescan_ok=True,
            rescan_error=None,
        )

        monkeypatch.setenv("TWITCH_CLIENT_ID", "test_id")
        monkeypatch.setenv("TWITCH_CLIENT_SECRET", "test_secret")
        with patch.object(
            install_artwork_module,
            "run_fetch",
            return_value=mock_report,
        ):
            resp = client.post(
                "/install/artwork/fetch", json={"overwrite": False}
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["updated"] == 1
        assert body["overwritten"] == 0
        assert body["skipped"] == 2
        assert body["failed"] == 1
        assert body["total"] == 4
        assert "entries" in body
        assert len(body["entries"]) == 4
        assert body["rescan_ok"] is True
        assert body["rescan_error"] is None

        # Verify each entry has the expected keys
        for entry in body["entries"]:
            assert "id" in entry
            assert "title" in entry
            assert "status" in entry
            assert "reason" in entry


# --------------------------------------------------------------------------
# 200 - List folders (AC 8.1)
# --------------------------------------------------------------------------


class TestListFolders:
    def test_list_folders_returns_200_with_list(self, client):
        resp = client.get("/install/folders")
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)


# --------------------------------------------------------------------------
# 200 - List entries (AC 8.1)
# --------------------------------------------------------------------------


class TestListEntries:
    def test_list_entries_returns_200_with_list(self, client):
        resp = client.get("/install/entries")
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)


# --------------------------------------------------------------------------
# 200 - Artwork progress (AC 5.5)
# --------------------------------------------------------------------------


class TestArtworkProgress:
    def test_progress_returns_200_with_expected_keys(self, client):
        resp = client.get("/install/artwork/progress")
        assert resp.status_code == 200
        body = resp.json()
        assert "running" in body
        assert "completed" in body
        assert "total" in body
        assert isinstance(body["running"], bool)
        assert isinstance(body["completed"], int)
        assert isinstance(body["total"], int)


# --------------------------------------------------------------------------
# 200 - Scan actually runs in a worker thread and persists entries
#
# Regression: the scan/fetch routes used to create the SQLite connection on
# the event-loop thread and hand it to asyncio.to_thread, which trips
# sqlite3's check_same_thread guard.  The scan then rolled back and returned
# scanned=0 with an error instead of recording any entries.
# --------------------------------------------------------------------------


class TestScanRunsInWorkerThread:
    def test_scan_persists_entries_and_reports_no_error(self, client, tmp_path):
        install_root = tmp_path / "installs"
        install_root.mkdir()
        (install_root / "GameA").mkdir()
        (install_root / "GameB").mkdir()
        (install_root / "GameA" / "Icon.png").write_bytes(
            b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        )

        add = client.post("/install/folders", json={"path": str(install_root)})
        assert add.status_code == 200

        scan = client.post("/install/scan")
        assert scan.status_code == 200
        body = scan.json()
        assert body["error"] is None, f"scan reported an error: {body['error']}"
        assert body["scanned"] == 2
        assert body["skipped_folders"] == []

        entries = client.get("/install/entries")
        assert entries.status_code == 200
        listed = entries.json()
        assert len(listed) == 2
        by_title = {e["title"]: e for e in listed}
        assert by_title["GameA"]["icon_file"] == "Icon.png"
        assert by_title["GameB"]["icon_file"] is None

    def test_artwork_fetch_runs_in_worker_thread(self, client, tmp_path, monkeypatch):
        """The fetch route must not hand an event-loop connection to a thread."""
        install_root = tmp_path / "installs2"
        install_root.mkdir()
        (install_root / "GameC").mkdir()

        client.post("/install/folders", json={"path": str(install_root)})
        client.post("/install/scan")

        monkeypatch.setenv("TWITCH_CLIENT_ID", "test_id")
        monkeypatch.setenv("TWITCH_CLIENT_SECRET", "test_secret")

        # Every entry fails cleanly (no IGDB matches); what matters is that the
        # run completes rather than dying on a cross-thread connection.
        def _no_matches(endpoint, body, timeout=15):
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = []
            return resp

        with patch.object(install_artwork_module.igdb, "post_raw", side_effect=_no_matches), \
             patch.object(install_artwork_module._limiter, "acquire"):
            resp = client.post("/install/artwork/fetch", json={"overwrite": False})

        assert resp.status_code == 200
        report = resp.json()
        assert report["total"] == 1
        assert report["updated"] + report["overwritten"] + report["skipped"] + report["failed"] == 1
