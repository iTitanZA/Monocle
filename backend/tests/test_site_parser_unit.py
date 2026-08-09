"""Unit tests for monocle.site_parser – example-based tests using HTML snippets.

Validates: Requirements 8.1, 8.2, 8.5, 8.6
"""

import pytest

from monocle.site_parser import ParsedEntry, parse_fitgirl_listing


# --- Helpers ----------------------------------------------------------------

def _make_article(title: str, href: str, thumbnail: str) -> str:
    """Build a complete FitGirl-style <article> HTML snippet."""
    return (
        "<article>"
        f'  <h1 class="entry-title"><a href="{href}">{title}</a></h1>'
        '  <div class="entry-content">'
        f'    <p><img src="{thumbnail}" /></p>'
        "  </div>"
        "</article>"
    )


def _wrap_page(articles_html: str) -> str:
    """Wrap article(s) in minimal page HTML."""
    return f"<html><body>{articles_html}</body></html>"


# --- Test: known HTML snippet produces expected entries ---------------------


class TestParseKnownSnippet:
    """Parsing a known FitGirl HTML snippet produces expected entries."""

    def test_single_article(self):
        html = _wrap_page(
            _make_article(
                "Game Title",
                "https://fitgirl-repacks.site/game-slug/",
                "https://example.com/thumb.jpg",
            )
        )

        entries = parse_fitgirl_listing(html)

        assert len(entries) == 1
        assert entries[0] == ParsedEntry(
            title="Game Title",
            thumbnail_url="https://example.com/thumb.jpg",
            source_url="https://fitgirl-repacks.site/game-slug/",
        )

    def test_multiple_articles(self):
        articles = "".join(
            _make_article(
                f"Game {i}",
                f"https://fitgirl-repacks.site/game-{i}/",
                f"https://example.com/thumb-{i}.jpg",
            )
            for i in range(1, 4)
        )
        html = _wrap_page(articles)

        entries = parse_fitgirl_listing(html)

        assert len(entries) == 3
        assert entries[0].title == "Game 1"
        assert entries[1].title == "Game 2"
        assert entries[2].title == "Game 3"

    def test_preserves_dom_order(self):
        articles = (
            _make_article("First", "https://fitgirl-repacks.site/first/", "https://img.com/1.jpg")
            + _make_article("Second", "https://fitgirl-repacks.site/second/", "https://img.com/2.jpg")
        )
        html = _wrap_page(articles)

        entries = parse_fitgirl_listing(html)

        assert [e.title for e in entries] == ["First", "Second"]


# --- Test: article missing title is skipped --------------------------------


class TestMissingTitle:
    """Articles without a title element are skipped."""

    def test_no_h1_element(self):
        html = _wrap_page(
            "<article>"
            '  <div class="entry-content">'
            '    <p><img src="https://example.com/thumb.jpg" /></p>'
            "  </div>"
            "</article>"
        )

        entries = parse_fitgirl_listing(html)

        assert entries == []

    def test_h1_without_anchor(self):
        html = _wrap_page(
            "<article>"
            '  <h1 class="entry-title">No Link Here</h1>'
            '  <div class="entry-content">'
            '    <p><img src="https://example.com/thumb.jpg" /></p>'
            "  </div>"
            "</article>"
        )

        entries = parse_fitgirl_listing(html)

        assert entries == []

    def test_empty_title_text(self):
        html = _wrap_page(
            "<article>"
            '  <h1 class="entry-title"><a href="https://fitgirl-repacks.site/slug/">   </a></h1>'
            '  <div class="entry-content">'
            '    <p><img src="https://example.com/thumb.jpg" /></p>'
            "  </div>"
            "</article>"
        )

        entries = parse_fitgirl_listing(html)

        assert entries == []

    def test_valid_articles_still_parsed_around_invalid(self):
        articles = (
            _make_article("Valid Game", "https://fitgirl-repacks.site/valid/", "https://img.com/v.jpg")
            + "<article>"
            + '  <div class="entry-content"><p><img src="https://img.com/x.jpg" /></p></div>'
            + "</article>"
        )
        html = _wrap_page(articles)

        entries = parse_fitgirl_listing(html)

        assert len(entries) == 1
        assert entries[0].title == "Valid Game"


# --- Test: article missing thumbnail is skipped ----------------------------


class TestMissingThumbnail:
    """Articles without a thumbnail image are skipped."""

    def test_no_img_in_entry_content(self):
        html = _wrap_page(
            "<article>"
            '  <h1 class="entry-title"><a href="https://fitgirl-repacks.site/slug/">Game</a></h1>'
            '  <div class="entry-content">'
            "    <p>No image here</p>"
            "  </div>"
            "</article>"
        )

        entries = parse_fitgirl_listing(html)

        assert entries == []

    def test_no_entry_content_div(self):
        html = _wrap_page(
            "<article>"
            '  <h1 class="entry-title"><a href="https://fitgirl-repacks.site/slug/">Game</a></h1>'
            "</article>"
        )

        entries = parse_fitgirl_listing(html)

        assert entries == []

    def test_img_with_empty_src(self):
        html = _wrap_page(
            "<article>"
            '  <h1 class="entry-title"><a href="https://fitgirl-repacks.site/slug/">Game</a></h1>'
            '  <div class="entry-content">'
            '    <p><img src="" /></p>'
            "  </div>"
            "</article>"
        )

        entries = parse_fitgirl_listing(html)

        assert entries == []


# --- Test: article missing permalink is skipped -----------------------------


class TestMissingPermalink:
    """Articles without a permalink (href) are skipped."""

    def test_anchor_with_no_href(self):
        html = _wrap_page(
            "<article>"
            '  <h1 class="entry-title"><a>Game Title</a></h1>'
            '  <div class="entry-content">'
            '    <p><img src="https://example.com/thumb.jpg" /></p>'
            "  </div>"
            "</article>"
        )

        entries = parse_fitgirl_listing(html)

        assert entries == []

    def test_anchor_with_empty_href(self):
        html = _wrap_page(
            "<article>"
            '  <h1 class="entry-title"><a href="">Game Title</a></h1>'
            '  <div class="entry-content">'
            '    <p><img src="https://example.com/thumb.jpg" /></p>'
            "  </div>"
            "</article>"
        )

        entries = parse_fitgirl_listing(html)

        assert entries == []


# --- Test: empty HTML returns empty list ------------------------------------


class TestEmptyHtml:
    """Empty or non-parseable HTML returns an empty list."""

    def test_empty_string(self):
        assert parse_fitgirl_listing("") == []

    def test_whitespace_only(self):
        assert parse_fitgirl_listing("   \n\t  ") == []

    def test_html_with_no_articles(self):
        html = "<html><body><div>Nothing useful here</div></body></html>"

        assert parse_fitgirl_listing(html) == []

    def test_none_like_empty(self):
        # The parser handles falsy values gracefully
        assert parse_fitgirl_listing("") == []
