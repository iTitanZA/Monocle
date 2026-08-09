# Feature: marketplace-sites, Property 2: Site registry initialization is idempotent
# Feature: marketplace-sites, Property 11: Site identifier uniqueness
# Feature: marketplace-sites, Property 12: Site config validation rejects invalid configs
# Feature: marketplace-sites, Property 13: Pagination URL construction
# Feature: marketplace-sites, Property 14: Active status filtering
"""Property-based tests for the marketplace site registry.

**Validates: Requirements 2.2, 9.1, 9.2, 9.4, 9.5, 9.6**
"""

import sqlite3
import string
from pathlib import Path

import hypothesis.strategies as st
from hypothesis import given, settings

from monocle.marketplace_sites import (
    add_site,
    build_page_url,
    list_sites,
    seed_default_sites,
    validate_site_config,
)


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

# Valid site_id: 1-64 chars, lowercase alphanumeric + hyphens
_valid_site_id_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "-",
    min_size=1,
    max_size=64,
).filter(lambda s: s.strip() != "")

# Valid display_name: 1-128 chars
_valid_display_name_st = st.text(
    alphabet=string.ascii_letters + string.digits + " -_",
    min_size=1,
    max_size=128,
)

# Valid URL: 1-2048 chars, starts with https://
_valid_url_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "/-._~:?#@!$&'()*+,;=",
    min_size=1,
    max_size=200,
).map(lambda s: "https://example.com/" + s)

# Valid pagination pattern: contains {page}
_valid_pagination_st = st.text(
    alphabet=string.ascii_lowercase + string.digits + "/-._~:",
    min_size=1,
    max_size=100,
).map(lambda s: "https://example.com/" + s + "/{page}/")


# ---------------------------------------------------------------------------
# Property 2: Site registry initialization is idempotent
# ---------------------------------------------------------------------------


# Feature: marketplace-sites, Property 2: Site registry initialization is idempotent
@settings(max_examples=100)
@given(st.integers(min_value=2, max_value=5))
def test_seed_default_sites_idempotent(call_count):
    """Calling seed_default_sites multiple times leaves the FitGirl config
    byte-for-byte unchanged — row count, field values, and timestamps remain
    identical before and after additional calls.

    **Validates: Requirements 2.2**
    """
    conn = _fresh_db()
    try:
        # The schema already seeds fitgirl via INSERT OR IGNORE in schema.sql.
        # Call seed_default_sites the first time to get baseline.
        seed_default_sites(conn)

        # Capture the state after first explicit seed
        row_first = conn.execute(
            "SELECT * FROM marketplace_sites WHERE site_id = 'fitgirl'"
        ).fetchone()
        assert row_first is not None, "FitGirl config should exist after first seed"
        first_values = dict(row_first)

        total_first = conn.execute(
            "SELECT COUNT(*) as cnt FROM marketplace_sites"
        ).fetchone()["cnt"]

        # Call seed_default_sites additional times
        for _ in range(call_count - 1):
            seed_default_sites(conn)

        # Capture state after repeated calls
        row_after = conn.execute(
            "SELECT * FROM marketplace_sites WHERE site_id = 'fitgirl'"
        ).fetchone()
        after_values = dict(row_after)

        total_after = conn.execute(
            "SELECT COUNT(*) as cnt FROM marketplace_sites"
        ).fetchone()["cnt"]

        # Assertions
        assert first_values == after_values, (
            f"FitGirl config changed after repeated seeding.\n"
            f"  First: {first_values}\n"
            f"  After: {after_values}"
        )
        assert total_first == total_after, (
            f"Row count changed after repeated seeding: {total_first} -> {total_after}"
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Property 11: Site identifier uniqueness
# ---------------------------------------------------------------------------


# Feature: marketplace-sites, Property 11: Site identifier uniqueness
@settings(max_examples=100)
@given(
    site_id=_valid_site_id_st,
    display_name=_valid_display_name_st,
    base_url=_valid_url_st,
    listing_start_url=_valid_url_st,
    pagination_pattern=_valid_pagination_st,
)
def test_site_identifier_uniqueness(
    site_id, display_name, base_url, listing_start_url, pagination_pattern
):
    """Adding a site with the same site_id twice raises ValueError on the
    second attempt, enforcing uniqueness.

    **Validates: Requirements 9.1**
    """
    conn = _fresh_db()
    try:
        # Skip if the generated site_id clashes with the seeded 'fitgirl'
        if site_id == "fitgirl":
            # The fitgirl site already exists from schema seed, so adding it
            # should raise ValueError immediately.
            try:
                add_site(conn, site_id, display_name, base_url, listing_start_url, pagination_pattern)
                assert False, "Expected ValueError for duplicate 'fitgirl' site_id"
            except ValueError:
                pass
            return

        # First add should succeed
        add_site(conn, site_id, display_name, base_url, listing_start_url, pagination_pattern)

        # Second add with same site_id should raise ValueError
        try:
            add_site(conn, site_id, display_name, base_url, listing_start_url, pagination_pattern)
            assert False, f"Expected ValueError for duplicate site_id '{site_id}'"
        except ValueError as e:
            assert "already exists" in str(e).lower() or "unique" in str(e).lower() or site_id in str(e), (
                f"ValueError message should mention uniqueness, got: {e}"
            )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Property 12: Site config validation rejects invalid configs
# ---------------------------------------------------------------------------


# Strategy for generating invalid configs
@st.composite
def _invalid_config(draw):
    """Generate a site config that violates at least one constraint."""
    # Choose which field(s) to make invalid
    invalid_field = draw(st.sampled_from([
        "site_id_empty",
        "site_id_too_long",
        "display_name_empty",
        "display_name_too_long",
        "base_url_empty",
        "base_url_too_long",
        "listing_start_url_empty",
        "listing_start_url_too_long",
        "pagination_pattern_empty",
        "pagination_pattern_too_long",
        "pagination_pattern_no_placeholder",
    ]))

    # Start with valid defaults
    site_id = draw(st.text(
        alphabet=string.ascii_lowercase + string.digits,
        min_size=1,
        max_size=30,
    )) or "default"
    display_name = draw(st.text(
        alphabet=string.ascii_letters + " ",
        min_size=1,
        max_size=50,
    )) or "Default"
    base_url = "https://example.com"
    listing_start_url = "https://example.com/start"
    pagination_pattern = "https://example.com/page/{page}/"

    # Make the chosen field invalid
    if invalid_field == "site_id_empty":
        site_id = ""
    elif invalid_field == "site_id_too_long":
        site_id = "x" * 65
    elif invalid_field == "display_name_empty":
        display_name = ""
    elif invalid_field == "display_name_too_long":
        display_name = "x" * 129
    elif invalid_field == "base_url_empty":
        base_url = ""
    elif invalid_field == "base_url_too_long":
        base_url = "x" * 2049
    elif invalid_field == "listing_start_url_empty":
        listing_start_url = ""
    elif invalid_field == "listing_start_url_too_long":
        listing_start_url = "x" * 2049
    elif invalid_field == "pagination_pattern_empty":
        pagination_pattern = ""
    elif invalid_field == "pagination_pattern_too_long":
        pagination_pattern = "x" * 2049
    elif invalid_field == "pagination_pattern_no_placeholder":
        # Valid length but no {page} placeholder
        pagination_pattern = "https://example.com/page/1/"

    return (site_id, display_name, base_url, listing_start_url, pagination_pattern)


# Feature: marketplace-sites, Property 12: Site config validation rejects invalid configs
@settings(max_examples=100)
@given(config=_invalid_config())
def test_validate_site_config_rejects_invalid(config):
    """validate_site_config returns a non-empty error list for configs with
    empty fields, fields exceeding max length, or missing {page} placeholder.

    **Validates: Requirements 9.2, 9.5**
    """
    site_id, display_name, base_url, listing_start_url, pagination_pattern = config

    errors = validate_site_config(
        site_id, display_name, base_url, listing_start_url, pagination_pattern
    )

    assert len(errors) > 0, (
        f"Expected validation errors for invalid config, got none.\n"
        f"  site_id={site_id!r} (len={len(site_id)})\n"
        f"  display_name={display_name!r} (len={len(display_name)})\n"
        f"  base_url={base_url!r} (len={len(base_url)})\n"
        f"  listing_start_url={listing_start_url!r} (len={len(listing_start_url)})\n"
        f"  pagination_pattern={pagination_pattern!r} (len={len(pagination_pattern)})"
    )


# ---------------------------------------------------------------------------
# Property 13: Pagination URL construction
# ---------------------------------------------------------------------------


# Feature: marketplace-sites, Property 13: Pagination URL construction
@settings(max_examples=100)
@given(
    prefix=st.text(
        alphabet=string.ascii_lowercase + string.digits + "/-._~:",
        min_size=0,
        max_size=50,
    ),
    suffix=st.text(
        alphabet=string.ascii_lowercase + string.digits + "/-._~:",
        min_size=0,
        max_size=50,
    ),
    extra_occurrences=st.integers(min_value=0, max_value=3),
    page_number=st.integers(min_value=1, max_value=10000),
)
def test_build_page_url_replaces_placeholder(
    prefix, suffix, extra_occurrences, page_number
):
    """build_page_url replaces all {page} occurrences with the decimal page
    number and no literal {page} remains in the result.

    **Validates: Requirements 9.4**
    """
    # Build a pattern with at least one {page} and possibly more
    pattern = prefix + "{page}" + suffix
    for _ in range(extra_occurrences):
        pattern += "/{page}"

    result = build_page_url(pattern, page_number)

    # No {page} literal should remain
    assert "{page}" not in result, (
        f"Literal '{{page}}' remains in result.\n"
        f"  Pattern: {pattern!r}\n"
        f"  Page: {page_number}\n"
        f"  Result: {result!r}"
    )

    # The page number string should appear in the result
    page_str = str(page_number)
    assert page_str in result, (
        f"Page number {page_number} not found in result.\n"
        f"  Pattern: {pattern!r}\n"
        f"  Result: {result!r}"
    )

    # The number of occurrences of page_str should be at least
    # the number of {page} placeholders that were in the pattern
    placeholder_count = pattern.count("{page}")
    # Each {page} becomes page_str, so we expect at least that many
    # (could be more if page_str happens to appear in prefix/suffix)
    assert result.count(page_str) >= placeholder_count, (
        f"Expected at least {placeholder_count} occurrences of '{page_str}', "
        f"got {result.count(page_str)}.\n"
        f"  Pattern: {pattern!r}\n"
        f"  Result: {result!r}"
    )


# ---------------------------------------------------------------------------
# Property 14: Active status filtering
# ---------------------------------------------------------------------------


@st.composite
def _site_configs_with_mixed_status(draw):
    """Generate a list of site configs with mixed active/disabled status."""
    count = draw(st.integers(min_value=1, max_value=8))
    configs = []
    used_ids = {"fitgirl"}  # Reserve fitgirl since it's seeded

    for i in range(count):
        # Generate a unique site_id
        site_id = draw(st.text(
            alphabet=string.ascii_lowercase + string.digits,
            min_size=3,
            max_size=20,
        ).filter(lambda s: s not in used_ids and len(s) >= 3))
        used_ids.add(site_id)

        active = draw(st.booleans())
        configs.append({
            "site_id": site_id,
            "display_name": f"Site {site_id}",
            "base_url": f"https://{site_id}.example.com",
            "listing_start_url": f"https://{site_id}.example.com/start",
            "pagination_pattern": f"https://{site_id}.example.com/page/{{page}}/",
            "active": active,
        })

    return configs


# Feature: marketplace-sites, Property 14: Active status filtering
@settings(max_examples=100)
@given(configs=_site_configs_with_mixed_status())
def test_active_status_filtering(configs):
    """list_sites(active_only=True) returns only sites where active is true,
    and the returned list contains zero configurations with active set to false.

    **Validates: Requirements 9.6**
    """
    conn = _fresh_db()
    try:
        # Insert sites with mixed active status
        for cfg in configs:
            conn.execute(
                """
                INSERT OR IGNORE INTO marketplace_sites
                    (site_id, display_name, base_url, listing_start_url,
                     pagination_pattern, active)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    cfg["site_id"],
                    cfg["display_name"],
                    cfg["base_url"],
                    cfg["listing_start_url"],
                    cfg["pagination_pattern"],
                    1 if cfg["active"] else 0,
                ),
            )
        conn.commit()

        # Query with active_only=True
        active_sites = list_sites(conn, active_only=True)

        # All returned sites must have active=True
        for site in active_sites:
            assert site["active"] is True, (
                f"list_sites(active_only=True) returned inactive site: {site['site_id']}"
            )

        # No inactive site should appear in the result
        active_ids = {site["site_id"] for site in active_sites}
        for cfg in configs:
            if not cfg["active"]:
                assert cfg["site_id"] not in active_ids, (
                    f"Inactive site '{cfg['site_id']}' appeared in active_only results"
                )

        # All active sites (including seeded fitgirl) should appear
        expected_active_ids = {cfg["site_id"] for cfg in configs if cfg["active"]}
        expected_active_ids.add("fitgirl")  # Always seeded as active

        for expected_id in expected_active_ids:
            assert expected_id in active_ids, (
                f"Active site '{expected_id}' missing from active_only results.\n"
                f"  Expected: {sorted(expected_active_ids)}\n"
                f"  Got: {sorted(active_ids)}"
            )
    finally:
        conn.close()
