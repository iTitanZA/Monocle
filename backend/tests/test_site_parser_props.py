# Feature: marketplace-sites, Property 8: Parser extracts only complete entries
# Feature: marketplace-sites, Property 9: Parser preserves article order
# Feature: marketplace-sites, Property 10: Cache round-trip preserves entry data
"""Property-based tests for the site listing page parser.

**Validates: Requirements 8.1, 8.2, 8.3, 8.4**
"""

import sqlite3
import string
from datetime import datetime, timezone
from pathlib import Path

import hypothesis.strategies as st
from hypothesis import given, settings

from monocle.site_parser import parse_fitgirl_listing
from monocle.site_cache import insert_entries, get_entries


_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def _fresh_db() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite database seeded from schema.sql."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    return conn


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Safe text for HTML content (avoids characters that would break HTML structure)
_safe_text_chars = st.characters(
    whitelist_categories=("L", "N", "P", "Z"),
    blacklist_characters="<>&\"'\x00",
)

_title_st = st.text(
    alphabet=_safe_text_chars,
    min_size=1,
    max_size=100,
).filter(lambda s: s.strip() != "")

_url_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "/-._~",
    min_size=1,
    max_size=200,
).map(lambda s: "https://example.com/" + s)


@st.composite
def _article_html(draw, complete: bool | None = None):
    """Generate a single <article> HTML element.

    If complete is True, all three fields are present.
    If complete is False, at least one field is missing.
    If complete is None, randomly choose.
    """
    if complete is None:
        complete = draw(st.booleans())

    title = draw(_title_st)
    thumb_url = draw(_url_st)
    source_url = draw(_url_st)

    if complete:
        has_title = True
        has_thumb = True
        has_source = True
    else:
        # At least one field must be missing
        has_title = draw(st.booleans())
        has_thumb = draw(st.booleans())
        has_source = draw(st.booleans())
        # Ensure at least one is missing
        if has_title and has_thumb and has_source:
            field_to_drop = draw(st.sampled_from(["title", "thumb", "source"]))
            if field_to_drop == "title":
                has_title = False
            elif field_to_drop == "thumb":
                has_thumb = False
            else:
                has_source = False

    # Build article HTML
    parts = ["<article>"]

    if has_title and has_source:
        parts.append(
            f'<h1 class="entry-title"><a href="{source_url}">{title}</a></h1>'
        )
    elif has_title and not has_source:
        # Title present but no href
        parts.append(f'<h1 class="entry-title"><a>{title}</a></h1>')
    elif not has_title and has_source:
        # Source URL present but empty title
        parts.append(f'<h1 class="entry-title"><a href="{source_url}"></a></h1>')
    # else: no entry-title element at all

    if has_thumb:
        parts.append(f'<div class="entry-content"><img src="{thumb_url}"/></div>')

    parts.append("</article>")

    article_html = "\n".join(parts)

    # Return metadata about completeness along with the HTML
    is_complete = has_title and has_thumb and has_source
    # The parser uses get_text(strip=True), so expected title is stripped
    return {
        "html": article_html,
        "complete": is_complete,
        "title": title.strip() if is_complete else None,
        "thumbnail_url": thumb_url if is_complete else None,
        "source_url": source_url if is_complete else None,
    }


@st.composite
def _articles_list(draw, min_articles=0, max_articles=10):
    """Generate a list of article dicts (with html and metadata)."""
    count = draw(st.integers(min_value=min_articles, max_value=max_articles))
    articles = [draw(_article_html()) for _ in range(count)]
    return articles


@st.composite
def _complete_articles_list(draw, min_articles=2, max_articles=8):
    """Generate a list of complete articles (all fields present)."""
    count = draw(st.integers(min_value=min_articles, max_value=max_articles))
    articles = [draw(_article_html(complete=True)) for _ in range(count)]
    return articles


# ---------------------------------------------------------------------------
# Property 8: Parser extracts only complete entries
# ---------------------------------------------------------------------------


# Feature: marketplace-sites, Property 8: Parser extracts only complete entries
@settings(max_examples=100)
@given(articles=_articles_list(min_articles=0, max_articles=10))
def test_parser_extracts_only_complete_entries(articles):
    """For any HTML with <article> elements, the parser returns entries only for
    articles with all three required fields (title, thumbnail_url, source_url as
    non-empty strings), and omits articles missing any field. Count of returned
    entries equals count of articles with all three fields present.

    **Validates: Requirements 8.1, 8.2**
    """
    # Build full HTML document from articles
    html_body = "\n".join(a["html"] for a in articles)
    html = f"<html><body>{html_body}</body></html>"

    # Parse
    entries = parse_fitgirl_listing(html)

    # Count how many articles are complete
    expected_count = sum(1 for a in articles if a["complete"])

    # The parser should return exactly the number of complete articles
    assert len(entries) == expected_count, (
        f"Expected {expected_count} entries from {len(articles)} articles, "
        f"got {len(entries)}.\n"
        f"  Complete articles: {[i for i, a in enumerate(articles) if a['complete']]}\n"
        f"  Incomplete articles: {[i for i, a in enumerate(articles) if not a['complete']]}"
    )

    # Each returned entry must have non-empty title, thumbnail_url, source_url
    for i, entry in enumerate(entries):
        assert entry.title and entry.title.strip(), (
            f"Entry {i} has empty title: {entry.title!r}"
        )
        assert entry.thumbnail_url and entry.thumbnail_url.strip(), (
            f"Entry {i} has empty thumbnail_url: {entry.thumbnail_url!r}"
        )
        assert entry.source_url and entry.source_url.strip(), (
            f"Entry {i} has empty source_url: {entry.source_url!r}"
        )


# ---------------------------------------------------------------------------
# Property 9: Parser preserves article order
# ---------------------------------------------------------------------------


# Feature: marketplace-sites, Property 9: Parser preserves article order
@settings(max_examples=100)
@given(articles=_complete_articles_list(min_articles=2, max_articles=8))
def test_parser_preserves_article_order(articles):
    """For any HTML with multiple articles with valid entries, the order of output
    entries matches DOM order of their source <article> elements.

    **Validates: Requirements 8.3**
    """
    # Build HTML from complete articles
    html_body = "\n".join(a["html"] for a in articles)
    html = f"<html><body>{html_body}</body></html>"

    # Parse
    entries = parse_fitgirl_listing(html)

    # All articles are complete, so we expect all to be returned
    assert len(entries) == len(articles), (
        f"Expected {len(articles)} entries, got {len(entries)}"
    )

    # Check that the order of titles matches DOM order
    for i, (entry, article) in enumerate(zip(entries, articles)):
        assert entry.title == article["title"], (
            f"Entry {i} title mismatch. Expected {article['title']!r}, "
            f"got {entry.title!r}"
        )
        assert entry.source_url == article["source_url"], (
            f"Entry {i} source_url mismatch. Expected {article['source_url']!r}, "
            f"got {entry.source_url!r}"
        )
        assert entry.thumbnail_url == article["thumbnail_url"], (
            f"Entry {i} thumbnail_url mismatch. Expected {article['thumbnail_url']!r}, "
            f"got {entry.thumbnail_url!r}"
        )


# ---------------------------------------------------------------------------
# Property 10: Cache round-trip preserves entry data
# ---------------------------------------------------------------------------

# Strategy for valid cache entry data
_cache_title_st = st.text(
    alphabet=st.characters(
        whitelist_categories=("L", "N", "P", "Z"),
        blacklist_characters="\x00",
    ),
    min_size=1,
    max_size=512,
).filter(lambda s: s.strip() != "")

_cache_url_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "/-._~:?#@!$&'()*+,;=%",
    min_size=1,
    max_size=200,
).map(lambda s: "https://example.com/" + s)

_slug_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "-",
    min_size=1,
    max_size=100,
)


# Feature: marketplace-sites, Property 10: Cache round-trip preserves entry data
@settings(max_examples=100)
@given(
    title=_cache_title_st,
    thumbnail_url=_cache_url_st,
    source_url=_cache_url_st,
    slug=_slug_st,
)
def test_cache_round_trip_preserves_entry_data(title, thumbnail_url, source_url, slug):
    """For any valid entry with title <= 512 chars, thumbnail_url <= 2048 chars,
    and source_url <= 2048 chars, inserting into site_cache and reading back
    produces identical field values.

    **Validates: Requirements 8.4**
    """
    conn = _fresh_db()
    try:
        base_timestamp = datetime.now(timezone.utc).isoformat()

        entry = {
            "title": title,
            "thumbnail_url": thumbnail_url,
            "source_url": source_url,
            "slug": slug,
        }

        # Insert the entry
        inserted = insert_entries(conn, "fitgirl", [entry], base_timestamp)
        assert inserted == 1, f"Expected 1 inserted, got {inserted}"

        # Read it back
        result = get_entries(conn, "fitgirl", page=1, page_size=1)
        assert result["total"] == 1, f"Expected total=1, got {result['total']}"
        assert len(result["entries"]) == 1, (
            f"Expected 1 entry, got {len(result['entries'])}"
        )

        read_entry = result["entries"][0]

        # Verify field values are identical
        assert read_entry["title"] == title, (
            f"Title mismatch.\n  Written: {title!r}\n  Read: {read_entry['title']!r}"
        )
        assert read_entry["thumbnail_url"] == thumbnail_url, (
            f"Thumbnail URL mismatch.\n"
            f"  Written: {thumbnail_url!r}\n"
            f"  Read: {read_entry['thumbnail_url']!r}"
        )
        assert read_entry["source_url"] == source_url, (
            f"Source URL mismatch.\n"
            f"  Written: {source_url!r}\n"
            f"  Read: {read_entry['source_url']!r}"
        )
    finally:
        conn.close()
