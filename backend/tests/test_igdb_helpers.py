"""Unit tests for the IGDB helper functions added for install-folder artwork."""

import os

from monocle.igdb import search_body, covers_body, cover_url, credentials_present


class TestSearchBody:
    def test_default_limit(self):
        result = search_body("Dark Souls")
        assert result == 'search "Dark Souls"; fields id,name,cover; limit 10;'

    def test_custom_limit(self):
        result = search_body("test", limit=5)
        assert result == 'search "test"; fields id,name,cover; limit 5;'

    def test_escapes_double_quotes(self):
        result = search_body('He said "hello"')
        assert result == 'search "He said \\"hello\\""; fields id,name,cover; limit 10;'

    def test_empty_query(self):
        result = search_body("")
        assert result == 'search ""; fields id,name,cover; limit 10;'


class TestCoversBody:
    def test_basic(self):
        assert covers_body(123) == "where game = 123; fields image_id,width,height;"

    def test_large_id(self):
        assert covers_body(999999) == "where game = 999999; fields image_id,width,height;"


class TestCoverUrl:
    def test_width_at_1080p(self):
        url = cover_url("abc123", 1920)
        assert url == "https://images.igdb.com/igdb/image/upload/t_1080p/abc123.jpg"

    def test_width_above_1080p(self):
        url = cover_url("abc123", 2500)
        assert url == "https://images.igdb.com/igdb/image/upload/t_1080p/abc123.jpg"

    def test_width_at_720p(self):
        url = cover_url("abc123", 1280)
        assert url == "https://images.igdb.com/igdb/image/upload/t_720p/abc123.jpg"

    def test_width_between_720p_and_1080p(self):
        url = cover_url("abc123", 1500)
        assert url == "https://images.igdb.com/igdb/image/upload/t_720p/abc123.jpg"

    def test_width_at_cover_big(self):
        url = cover_url("abc123", 264)
        assert url == "https://images.igdb.com/igdb/image/upload/t_cover_big/abc123.jpg"

    def test_width_between_cover_big_and_720p(self):
        url = cover_url("abc123", 500)
        assert url == "https://images.igdb.com/igdb/image/upload/t_cover_big/abc123.jpg"

    def test_width_below_cover_big_floors_to_cover_big(self):
        url = cover_url("abc123", 100)
        assert url == "https://images.igdb.com/igdb/image/upload/t_cover_big/abc123.jpg"

    def test_width_zero_floors_to_cover_big(self):
        url = cover_url("abc123", 0)
        assert url == "https://images.igdb.com/igdb/image/upload/t_cover_big/abc123.jpg"


class TestCredentialsPresent:
    def setup_method(self):
        """Clear relevant env vars before each test."""
        os.environ.pop("TWITCH_CLIENT_ID", None)
        os.environ.pop("TWITCH_CLIENT_SECRET", None)

    def teardown_method(self):
        """Clean up env vars after each test."""
        os.environ.pop("TWITCH_CLIENT_ID", None)
        os.environ.pop("TWITCH_CLIENT_SECRET", None)

    def test_both_missing(self):
        assert credentials_present() is False

    def test_only_id_present(self):
        os.environ["TWITCH_CLIENT_ID"] = "some_id"
        assert credentials_present() is False

    def test_only_secret_present(self):
        os.environ["TWITCH_CLIENT_SECRET"] = "some_secret"
        assert credentials_present() is False

    def test_both_present(self):
        os.environ["TWITCH_CLIENT_ID"] = "some_id"
        os.environ["TWITCH_CLIENT_SECRET"] = "some_secret"
        assert credentials_present() is True

    def test_id_whitespace_only(self):
        os.environ["TWITCH_CLIENT_ID"] = "   "
        os.environ["TWITCH_CLIENT_SECRET"] = "some_secret"
        assert credentials_present() is False

    def test_secret_whitespace_only(self):
        os.environ["TWITCH_CLIENT_ID"] = "some_id"
        os.environ["TWITCH_CLIENT_SECRET"] = "  \t  "
        assert credentials_present() is False

    def test_both_whitespace_only(self):
        os.environ["TWITCH_CLIENT_ID"] = "   "
        os.environ["TWITCH_CLIENT_SECRET"] = "   "
        assert credentials_present() is False
