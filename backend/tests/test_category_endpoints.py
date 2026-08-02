"""Unit tests for FastAPI category endpoints.

Tests all success paths and error status codes (400, 404, 409, 500),
invalid request bodies and missing fields, and category_id validation
(non-numeric, negative).

Requirements satisfied: 8.10, 8.12
"""

import sqlite3
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from monocle.serve import app
from monocle.db import init_db
import monocle.categories as categories_module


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


def _create_category(client, name="Test Category"):
    """Helper to create a category and return the response."""
    return client.post("/categories", json={"name": name})


# ---------------------------------------------------------------------------
# GET /categories
# ---------------------------------------------------------------------------


class TestListCategories:
    def test_returns_200_empty_list(self, client):
        resp = client.get("/categories")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_returns_created_categories(self, client):
        _create_category(client, "Alpha")
        _create_category(client, "Beta")
        resp = client.get("/categories")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 2
        names = [c["name"] for c in body]
        assert "Alpha" in names
        assert "Beta" in names

    def test_response_includes_membership_count(self, client):
        cr = _create_category(client, "Games")
        cat_id = cr.json()["id"]
        client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "steam:123"},
        )
        resp = client.get("/categories")
        cat = next(c for c in resp.json() if c["id"] == cat_id)
        assert cat["membership_count"] == 1


# ---------------------------------------------------------------------------
# POST /categories
# ---------------------------------------------------------------------------


class TestCreateCategory:
    def test_success_returns_201(self, client):
        resp = _create_category(client, "My Category")
        assert resp.status_code == 201
        body = resp.json()
        assert body["name"] == "My Category"
        assert "id" in body
        assert body["membership_count"] == 0

    def test_normalizes_whitespace(self, client):
        resp = _create_category(client, "  Hello   World  ")
        assert resp.status_code == 201
        assert resp.json()["name"] == "Hello World"

    def test_empty_name_returns_400(self, client):
        resp = _create_category(client, "")
        assert resp.status_code == 400
        assert "detail" in resp.json()

    def test_whitespace_only_name_returns_400(self, client):
        resp = _create_category(client, "   ")
        assert resp.status_code == 400
        assert "detail" in resp.json()

    def test_name_exceeds_64_chars_returns_400(self, client):
        long_name = "A" * 65
        resp = _create_category(client, long_name)
        assert resp.status_code == 400
        assert "detail" in resp.json()

    def test_name_exactly_64_chars_accepted(self, client):
        name = "A" * 64
        resp = _create_category(client, name)
        assert resp.status_code == 201
        assert resp.json()["name"] == name

    def test_duplicate_name_returns_409(self, client):
        _create_category(client, "Shooters")
        resp = _create_category(client, "Shooters")
        assert resp.status_code == 409
        body = resp.json()
        assert "detail" in body
        assert "already exists" in body["detail"]

    def test_case_insensitive_duplicate_returns_409(self, client):
        _create_category(client, "Action")
        resp = _create_category(client, "ACTION")
        assert resp.status_code == 409

    def test_max_256_categories_returns_400(self, client, setup_test_db):
        # Insert 256 categories directly into DB to speed up
        from monocle.db import get_connection

        conn = get_connection(setup_test_db)
        for i in range(256):
            conn.execute(
                "INSERT INTO categories (name, name_key) VALUES (?, ?)",
                (f"Cat{i}", f"cat{i}"),
            )
        conn.commit()
        conn.close()

        resp = _create_category(client, "One More")
        assert resp.status_code == 400
        assert "detail" in resp.json()

    def test_missing_name_field_returns_422(self, client):
        resp = client.post("/categories", json={})
        assert resp.status_code == 422

    def test_invalid_json_body_returns_422(self, client):
        resp = client.post(
            "/categories",
            content="not json",
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# PUT /categories/{category_id}
# ---------------------------------------------------------------------------


class TestRenameCategory:
    def test_success_returns_200(self, client):
        cr = _create_category(client, "Old Name")
        cat_id = cr.json()["id"]
        resp = client.put(f"/categories/{cat_id}", json={"name": "New Name"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == cat_id
        assert body["name"] == "New Name"

    def test_rename_to_same_key_succeeds(self, client):
        cr = _create_category(client, "Hello")
        cat_id = cr.json()["id"]
        # Same key but different casing — should succeed
        resp = client.put(f"/categories/{cat_id}", json={"name": "HELLO"})
        assert resp.status_code == 200
        assert resp.json()["name"] == "HELLO"

    def test_empty_name_returns_400(self, client):
        cr = _create_category(client, "Valid")
        cat_id = cr.json()["id"]
        resp = client.put(f"/categories/{cat_id}", json={"name": ""})
        assert resp.status_code == 400

    def test_name_too_long_returns_400(self, client):
        cr = _create_category(client, "Valid")
        cat_id = cr.json()["id"]
        resp = client.put(f"/categories/{cat_id}", json={"name": "X" * 65})
        assert resp.status_code == 400

    def test_nonexistent_id_returns_404(self, client):
        resp = client.put("/categories/99999", json={"name": "Foo"})
        assert resp.status_code == 404
        assert "detail" in resp.json()

    def test_conflict_with_other_category_returns_409(self, client):
        _create_category(client, "Alpha")
        cr = _create_category(client, "Beta")
        cat_id = cr.json()["id"]
        resp = client.put(f"/categories/{cat_id}", json={"name": "Alpha"})
        assert resp.status_code == 409
        assert "already exists" in resp.json()["detail"]

    def test_negative_id_returns_400(self, client):
        resp = client.put("/categories/-1", json={"name": "Foo"})
        assert resp.status_code == 400
        assert "not valid" in resp.json()["detail"]

    def test_zero_id_returns_400(self, client):
        resp = client.put("/categories/0", json={"name": "Foo"})
        assert resp.status_code == 400
        assert "not valid" in resp.json()["detail"]

    def test_missing_name_field_returns_422(self, client):
        cr = _create_category(client, "Valid")
        cat_id = cr.json()["id"]
        resp = client.put(f"/categories/{cat_id}", json={})
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# DELETE /categories/{category_id}
# ---------------------------------------------------------------------------


class TestDeleteCategory:
    def test_success_returns_200(self, client):
        cr = _create_category(client, "Doomed")
        cat_id = cr.json()["id"]
        resp = client.delete(f"/categories/{cat_id}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == cat_id
        assert body["deleted_memberships"] == 0

    def test_delete_with_memberships(self, client):
        cr = _create_category(client, "Has Games")
        cat_id = cr.json()["id"]
        client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "steam:1"},
        )
        client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "offline", "source_key": "/path/to/game"},
        )
        resp = client.delete(f"/categories/{cat_id}")
        assert resp.status_code == 200
        assert resp.json()["deleted_memberships"] == 2

    def test_nonexistent_id_returns_404(self, client):
        resp = client.delete("/categories/99999")
        assert resp.status_code == 404
        assert "detail" in resp.json()

    def test_double_delete_returns_404(self, client):
        cr = _create_category(client, "Gone")
        cat_id = cr.json()["id"]
        client.delete(f"/categories/{cat_id}")
        resp = client.delete(f"/categories/{cat_id}")
        assert resp.status_code == 404

    def test_negative_id_returns_400(self, client):
        resp = client.delete("/categories/-5")
        assert resp.status_code == 400
        assert "not valid" in resp.json()["detail"]

    def test_zero_id_returns_400(self, client):
        resp = client.delete("/categories/0")
        assert resp.status_code == 400
        assert "not valid" in resp.json()["detail"]

    def test_delete_failure_returns_500(self, client):
        cr = _create_category(client, "Stubborn")
        cat_id = cr.json()["id"]
        with patch.object(
            categories_module,
            "delete_category",
            side_effect=sqlite3.Error("disk I/O error"),
        ):
            resp = client.delete(f"/categories/{cat_id}")
        assert resp.status_code == 500
        assert "could not be deleted" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# GET /categories/memberships
# ---------------------------------------------------------------------------


class TestListMemberships:
    def test_returns_200_empty(self, client):
        resp = client.get("/categories/memberships")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_returns_membership_records(self, client):
        cr = _create_category(client, "Favorites")
        cat_id = cr.json()["id"]
        client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "steam:42"},
        )
        resp = client.get("/categories/memberships")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 1
        assert body[0]["category_id"] == cat_id
        assert body[0]["game_source"] == "launcher"
        assert body[0]["source_key"] == "steam:42"


# ---------------------------------------------------------------------------
# POST /categories/{id}/games
# ---------------------------------------------------------------------------


class TestAssignGame:
    def test_success_returns_200(self, client):
        cr = _create_category(client, "RPG")
        cat_id = cr.json()["id"]
        resp = client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "steam:100"},
        )
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

    def test_idempotent_assign(self, client):
        cr = _create_category(client, "RPG")
        cat_id = cr.json()["id"]
        body = {"game_source": "launcher", "source_key": "steam:100"}
        client.post(f"/categories/{cat_id}/games", json=body)
        resp = client.post(f"/categories/{cat_id}/games", json=body)
        assert resp.status_code == 200

    def test_nonexistent_category_returns_404(self, client):
        resp = client.post(
            "/categories/99999/games",
            json={"game_source": "launcher", "source_key": "steam:1"},
        )
        assert resp.status_code == 404

    def test_invalid_game_source_returns_400(self, client):
        cr = _create_category(client, "Test")
        cat_id = cr.json()["id"]
        resp = client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "invalid_source", "source_key": "key1"},
        )
        assert resp.status_code == 400
        assert "game_source" in resp.json()["detail"].lower()

    def test_empty_source_key_returns_400(self, client):
        cr = _create_category(client, "Test")
        cat_id = cr.json()["id"]
        resp = client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": ""},
        )
        assert resp.status_code == 400
        assert "source_key" in resp.json()["detail"]

    def test_whitespace_only_source_key_returns_400(self, client):
        cr = _create_category(client, "Test")
        cat_id = cr.json()["id"]
        resp = client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "   "},
        )
        assert resp.status_code == 400

    def test_source_key_too_long_returns_400(self, client):
        cr = _create_category(client, "Test")
        cat_id = cr.json()["id"]
        resp = client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "x" * 1025},
        )
        assert resp.status_code == 400
        assert "1024" in resp.json()["detail"]

    def test_negative_category_id_returns_400(self, client):
        resp = client.post(
            "/categories/-1/games",
            json={"game_source": "launcher", "source_key": "steam:1"},
        )
        assert resp.status_code == 400
        assert "not valid" in resp.json()["detail"]

    def test_zero_category_id_returns_400(self, client):
        resp = client.post(
            "/categories/0/games",
            json={"game_source": "launcher", "source_key": "steam:1"},
        )
        assert resp.status_code == 400
        assert "not valid" in resp.json()["detail"]

    def test_missing_fields_returns_422(self, client):
        cr = _create_category(client, "Test")
        cat_id = cr.json()["id"]
        resp = client.post(f"/categories/{cat_id}/games", json={})
        assert resp.status_code == 422

    def test_all_valid_game_sources(self, client):
        cr = _create_category(client, "All Sources")
        cat_id = cr.json()["id"]
        for source in ("launcher", "offline", "install"):
            resp = client.post(
                f"/categories/{cat_id}/games",
                json={"game_source": source, "source_key": f"key-{source}"},
            )
            assert resp.status_code == 200


# ---------------------------------------------------------------------------
# DELETE /categories/{id}/games
# ---------------------------------------------------------------------------


class TestUnassignGame:
    def test_success_returns_200(self, client):
        cr = _create_category(client, "RPG")
        cat_id = cr.json()["id"]
        client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "steam:200"},
        )
        resp = client.request(
            "DELETE",
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "steam:200"},
        )
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
        assert resp.json()["message"] == "removed"

    def test_unassign_nonexistent_membership_returns_200(self, client):
        cr = _create_category(client, "RPG")
        cat_id = cr.json()["id"]
        resp = client.request(
            "DELETE",
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "never_assigned"},
        )
        assert resp.status_code == 200
        assert resp.json()["message"] == "not_found"

    def test_nonexistent_category_returns_404(self, client):
        resp = client.request(
            "DELETE",
            "/categories/99999/games",
            json={"game_source": "launcher", "source_key": "steam:1"},
        )
        assert resp.status_code == 404

    def test_invalid_game_source_returns_400(self, client):
        cr = _create_category(client, "Test")
        cat_id = cr.json()["id"]
        resp = client.request(
            "DELETE",
            f"/categories/{cat_id}/games",
            json={"game_source": "bad", "source_key": "key1"},
        )
        assert resp.status_code == 400

    def test_empty_source_key_returns_400(self, client):
        cr = _create_category(client, "Test")
        cat_id = cr.json()["id"]
        resp = client.request(
            "DELETE",
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": ""},
        )
        assert resp.status_code == 400

    def test_negative_category_id_returns_400(self, client):
        resp = client.request(
            "DELETE",
            "/categories/-1/games",
            json={"game_source": "launcher", "source_key": "steam:1"},
        )
        assert resp.status_code == 400
        assert "not valid" in resp.json()["detail"]

    def test_zero_category_id_returns_400(self, client):
        resp = client.request(
            "DELETE",
            "/categories/0/games",
            json={"game_source": "launcher", "source_key": "steam:1"},
        )
        assert resp.status_code == 400

    def test_missing_fields_returns_422(self, client):
        cr = _create_category(client, "Test")
        cat_id = cr.json()["id"]
        resp = client.request(
            "DELETE", f"/categories/{cat_id}/games", json={}
        )
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# POST /categories/purge
# ---------------------------------------------------------------------------


class TestPurgeOrphans:
    def test_no_orphans_returns_zero(self, client):
        resp = client.post("/categories/purge", json={"active_refs": []})
        assert resp.status_code == 200
        assert resp.json()["purged"] == 0

    def test_purges_orphaned_memberships(self, client):
        cr = _create_category(client, "Purge Test")
        cat_id = cr.json()["id"]
        client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "steam:alive"},
        )
        client.post(
            f"/categories/{cat_id}/games",
            json={"game_source": "launcher", "source_key": "steam:dead"},
        )
        # Only steam:alive is active
        resp = client.post(
            "/categories/purge",
            json={"active_refs": [["launcher", "steam:alive"]]},
        )
        assert resp.status_code == 200
        assert resp.json()["purged"] == 1

    def test_missing_active_refs_returns_422(self, client):
        resp = client.post("/categories/purge", json={})
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# category_id validation - non-numeric path parameter
# ---------------------------------------------------------------------------


class TestNonNumericCategoryId:
    """FastAPI should return 422 for path parameters that aren't valid integers."""

    def test_rename_non_numeric_id(self, client):
        resp = client.put("/categories/abc", json={"name": "Foo"})
        assert resp.status_code == 422

    def test_delete_non_numeric_id(self, client):
        resp = client.delete("/categories/abc")
        assert resp.status_code == 422

    def test_assign_non_numeric_id(self, client):
        resp = client.post(
            "/categories/abc/games",
            json={"game_source": "launcher", "source_key": "k"},
        )
        assert resp.status_code == 422

    def test_unassign_non_numeric_id(self, client):
        resp = client.request(
            "DELETE",
            "/categories/abc/games",
            json={"game_source": "launcher", "source_key": "k"},
        )
        assert resp.status_code == 422
