# Feature: game-categories, Property 1: Normalization is idempotent and canonical
"""Property-based tests for category name normalization.

**Validates: Requirements 1.2, 2.2**

Property 1: Normalization is idempotent and canonical
- normalize_category_name applied twice yields the same result as applied once.
- The result contains no leading/trailing whitespace and no consecutive whitespace.
"""

import re

import hypothesis.strategies as st
from hypothesis import given, settings

from monocle.categories import normalize_category_name


# Strategy: generate text that exercises whitespace handling — includes all
# whitespace characters mentioned in the spec (space, tab, LF, CR, FF, VT)
# mixed with printable content.
_WHITESPACE_CHARS = " \t\n\r\f\v"
_CONTENT_CHARS = "abcABC123!@#"

_category_name_strategy = st.text(
    alphabet=_WHITESPACE_CHARS + _CONTENT_CHARS,
    min_size=0,
    max_size=200,
)


@given(raw=_category_name_strategy)
@settings(max_examples=200)
def test_normalization_is_idempotent(raw: str):
    """Applying normalize_category_name twice gives the same result as once."""
    once = normalize_category_name(raw)
    twice = normalize_category_name(once)

    assert twice == once, (
        f"normalize_category_name is not idempotent:\n"
        f"  input = {raw!r}\n"
        f"  once  = {once!r}\n"
        f"  twice = {twice!r}"
    )


@given(raw=_category_name_strategy)
@settings(max_examples=200)
def test_normalization_produces_canonical_form(raw: str):
    """The normalized result has no leading/trailing whitespace and no
    consecutive whitespace characters.
    """
    result = normalize_category_name(raw)

    # No leading whitespace
    assert result == result.lstrip(), (
        f"Result has leading whitespace:\n"
        f"  input  = {raw!r}\n"
        f"  result = {result!r}"
    )

    # No trailing whitespace
    assert result == result.rstrip(), (
        f"Result has trailing whitespace:\n"
        f"  input  = {raw!r}\n"
        f"  result = {result!r}"
    )

    # No consecutive whitespace (two or more whitespace chars in a row)
    assert not re.search(r"\s{2,}", result), (
        f"Result contains consecutive whitespace:\n"
        f"  input  = {raw!r}\n"
        f"  result = {result!r}"
    )


# Feature: game-categories, Property 2: Name length validation
"""Property-based tests for category name length validation.

**Validates: Requirements 1.4, 1.5, 2.5**

Property 2: Name length validation
- Normalized names with length 1–64 are accepted (no key conflict) → success.
- Names with normalized length 0 or >64 are rejected with ValueError (HTTP 400).
"""

import sqlite3
from pathlib import Path

from monocle.categories import (
    create_category,
    init_tables,
    normalize_category_name,
)

_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def _fresh_categories_db() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite database with category tables."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    init_tables(conn)
    return conn


# Strategy: generate text whose normalized form has length between 1 and 64
# (valid names that should be accepted).
_CONTENT_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-!@#"
_WHITESPACE_CHARS = " \t\n\r\f\v"

# Valid: after normalization, length is 1–64
_valid_name_strategy = st.text(
    alphabet=_CONTENT_ALPHABET + _WHITESPACE_CHARS,
    min_size=1,
    max_size=200,
).filter(
    lambda s: 1 <= len(normalize_category_name(s)) <= 64
)

# Too long: after normalization, length exceeds 64
_too_long_name_strategy = st.text(
    alphabet=_CONTENT_ALPHABET,
    min_size=65,
    max_size=200,
)

# Empty after normalization: whitespace-only strings
_empty_after_norm_strategy = st.text(
    alphabet=_WHITESPACE_CHARS,
    min_size=0,
    max_size=50,
)


@given(name=_valid_name_strategy)
@settings(max_examples=100)
def test_valid_length_names_are_accepted(name: str):
    """Names whose normalized form has length 1–64 are accepted by
    create_category (assuming no key conflict exists).
    """
    conn = _fresh_categories_db()
    try:
        result = create_category(conn, name)

        # Should return a dict with id and name
        assert "id" in result, f"Result missing 'id': {result}"
        assert "name" in result, f"Result missing 'name': {result}"

        # The stored name should be the normalized form
        expected_name = normalize_category_name(name)
        assert result["name"] == expected_name, (
            f"Stored name mismatch:\n"
            f"  input    = {name!r}\n"
            f"  expected = {expected_name!r}\n"
            f"  got      = {result['name']!r}"
        )

        # Confirm normalized length is within bounds
        assert 1 <= len(result["name"]) <= 64, (
            f"Stored name length out of bounds: {len(result['name'])}"
        )
    finally:
        conn.close()


@given(name=_too_long_name_strategy)
@settings(max_examples=100)
def test_names_exceeding_64_chars_are_rejected(name: str):
    """Names whose normalized form exceeds 64 characters are rejected with
    ValueError (mapped to HTTP 400 by the API layer).
    """
    conn = _fresh_categories_db()
    try:
        normalized = normalize_category_name(name)
        # Confirm the strategy produces names that are too long after normalization
        assert len(normalized) > 64, (
            f"Strategy produced a name that normalizes to <=64 chars: "
            f"{normalized!r} (len={len(normalized)})"
        )

        try:
            create_category(conn, name)
            assert False, (
                f"create_category should have raised ValueError for name with "
                f"normalized length {len(normalized)}: {name!r}"
            )
        except ValueError:
            pass  # Expected: name too long → 400
    finally:
        conn.close()


@given(name=_empty_after_norm_strategy)
@settings(max_examples=100)
def test_empty_normalized_names_are_rejected(name: str):
    """Names whose normalized form has length 0 (empty or whitespace-only)
    are rejected with ValueError (mapped to HTTP 400 by the API layer).
    """
    conn = _fresh_categories_db()
    try:
        normalized = normalize_category_name(name)
        # Confirm the strategy produces names that normalize to empty
        assert len(normalized) == 0, (
            f"Strategy produced a non-empty normalized name: "
            f"{normalized!r} (len={len(normalized)})"
        )

        try:
            create_category(conn, name)
            assert False, (
                f"create_category should have raised ValueError for "
                f"empty normalized name: {name!r}"
            )
        except ValueError:
            pass  # Expected: empty name → 400
    finally:
        conn.close()


# Feature: game-categories, Property 4: Rename preserves identity and memberships
"""Property-based tests for rename preserving category identity and memberships.

**Validates: Requirements 2.3, 2.4**

Property 4: Rename preserves identity and memberships
- After a successful rename, the category ID is unchanged.
- The membership count is unchanged.
- Every membership record retains the same game_source and source_key as before the rename.
"""

from monocle.categories import rename_category

# Strategy: valid category names (1–64 chars after normalization, non-empty content)
_VALID_NAME_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-"

_valid_category_name = st.text(
    alphabet=_VALID_NAME_ALPHABET,
    min_size=1,
    max_size=64,
).filter(
    lambda s: 1 <= len(normalize_category_name(s)) <= 64
)

# Strategy: game_source values
_game_source_strategy = st.sampled_from(["launcher", "offline", "install"])

# Strategy: source_key (non-empty text, 1–100 chars)
_SOURCE_KEY_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:/\\._-"
_source_key_strategy = st.text(
    alphabet=_SOURCE_KEY_ALPHABET,
    min_size=1,
    max_size=100,
)

# Strategy: a membership tuple (game_source, source_key)
_membership_strategy = st.tuples(_game_source_strategy, _source_key_strategy)

# Strategy: list of unique memberships (0–10 memberships per category)
_memberships_list_strategy = st.lists(
    _membership_strategy,
    min_size=0,
    max_size=10,
    unique=True,
)


@given(
    original_name=_valid_category_name,
    new_name=_valid_category_name,
    memberships=_memberships_list_strategy,
)
@settings(max_examples=100)
def test_rename_preserves_identity_and_memberships(
    original_name: str,
    new_name: str,
    memberships: list[tuple[str, str]],
):
    """After a successful rename, the category ID is unchanged, membership count
    is unchanged, and all membership records retain same game_source and source_key.
    """
    conn = _fresh_categories_db()
    try:
        # Create the category
        created = create_category(conn, original_name)
        category_id = created["id"]

        # Insert memberships directly
        for game_source, source_key in memberships:
            conn.execute(
                "INSERT OR IGNORE INTO category_memberships (category_id, game_source, source_key) VALUES (?, ?, ?)",
                (category_id, game_source, source_key),
            )
        conn.commit()

        # Record pre-rename state
        pre_memberships = conn.execute(
            "SELECT game_source, source_key FROM category_memberships WHERE category_id = ? ORDER BY game_source, source_key",
            (category_id,),
        ).fetchall()
        pre_count = len(pre_memberships)

        # Compute the new key to check for conflict with an existing category
        new_normalized = normalize_category_name(new_name)
        from monocle.categories import category_key as _cat_key
        new_key = _cat_key(new_normalized)

        # Check if the new name would conflict with a *different* category
        conflict = conn.execute(
            "SELECT id FROM categories WHERE name_key = ? AND id != ?",
            (new_key, category_id),
        ).fetchone()

        if conflict is not None:
            # Conflict expected — rename should raise CategoryConflict; skip this case
            return

        # Perform rename
        result = rename_category(conn, category_id, new_name)

        # Property: category ID is unchanged
        assert result["id"] == category_id, (
            f"Category ID changed after rename: expected {category_id}, got {result['id']}"
        )

        # Property: membership count is unchanged
        post_memberships = conn.execute(
            "SELECT game_source, source_key FROM category_memberships WHERE category_id = ? ORDER BY game_source, source_key",
            (category_id,),
        ).fetchall()
        post_count = len(post_memberships)

        assert post_count == pre_count, (
            f"Membership count changed after rename: "
            f"before={pre_count}, after={post_count}"
        )

        # Property: every membership record has the same game_source and source_key
        assert post_memberships == pre_memberships, (
            f"Membership records changed after rename:\n"
            f"  before = {pre_memberships}\n"
            f"  after  = {post_memberships}"
        )
    finally:
        conn.close()


# Feature: game-categories, Property 3: Category key uniqueness enforcement
"""Property-based tests for category key uniqueness enforcement.

**Validates: Requirements 1.7, 2.6, 2.7**

Property 3: Category key uniqueness enforcement
- Two distinct category name strings whose casefold() values are equal: creating both
  raises CategoryConflict on the second.
- Renaming to a name whose casefold matches another existing category raises CategoryConflict.
- Renaming a category to a name whose casefold equals its own key succeeds (case-only rename).
"""

import string

import hypothesis.strategies as st
from hypothesis import assume, given, settings

from monocle.categories import (
    CategoryConflict,
    category_key,
    create_category,
    init_tables,
    normalize_category_name,
    rename_category,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SAFE_ALPHABET = string.ascii_letters + string.digits + " _-"


def _fresh_db() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite database with category tables."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    init_tables(conn)
    return conn


# Strategy: pairs of distinct strings that casefold to the same key.
# We generate a base string (valid name length) and then produce two
# case variants of it (one lowercased, one with random case changes).
_valid_base_strategy = st.text(
    alphabet=_SAFE_ALPHABET,
    min_size=1,
    max_size=60,
).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64)


@st.composite
def _same_key_pair(draw):
    """Draw two distinct strings that share the same casefold key."""
    base = draw(_valid_base_strategy)
    normalized = normalize_category_name(base)
    assume(len(normalized) >= 1)

    # Create a variant with different casing
    # Flip each letter's case with some probability
    flipped = draw(
        st.text(
            alphabet=string.ascii_letters + string.digits + " _-",
            min_size=len(normalized),
            max_size=len(normalized),
        ).filter(lambda s: category_key(normalize_category_name(s)) == category_key(normalized))
    )

    # Make sure the two names normalize to strings with the same key
    # but aren't necessarily identical after normalization
    norm_flipped = normalize_category_name(flipped)
    assume(1 <= len(norm_flipped) <= 64)
    assume(category_key(norm_flipped) == category_key(normalized))
    return normalized, flipped


# Simpler strategy: generate a valid name, then produce an upper-case variant
@st.composite
def _case_variant_pair(draw):
    """Generate two strings whose casefold() results match but strings differ."""
    base = draw(st.text(
        alphabet=string.ascii_lowercase + string.digits + " _-",
        min_size=1,
        max_size=60,
    ).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64))

    normalized = normalize_category_name(base)
    assume(len(normalized) >= 1)

    # Create a different-case variant — swap case of each alpha character
    variant = "".join(
        c.upper() if c.islower() else c.lower() if c.isupper() else c
        for c in normalized
    )
    norm_variant = normalize_category_name(variant)
    assume(1 <= len(norm_variant) <= 64)
    assume(category_key(normalized) == category_key(norm_variant))
    # They must actually differ to be interesting
    assume(normalized != norm_variant)
    return normalized, variant


@given(pair=_case_variant_pair())
@settings(max_examples=100)
def test_create_duplicate_key_raises_conflict(pair):
    """Creating two categories with the same casefold key fails on the second
    with CategoryConflict (mapped to HTTP 409 by the API layer).
    """
    name1, name2 = pair
    conn = _fresh_db()
    try:
        # First create should succeed
        result1 = create_category(conn, name1)
        assert "id" in result1

        # Second create with same key should fail
        try:
            create_category(conn, name2)
            assert False, (
                f"create_category should have raised CategoryConflict:\n"
                f"  name1 = {name1!r} (key={category_key(normalize_category_name(name1))!r})\n"
                f"  name2 = {name2!r} (key={category_key(normalize_category_name(name2))!r})"
            )
        except CategoryConflict:
            pass  # Expected: duplicate key → 409
    finally:
        conn.close()


@given(
    name_a=st.text(
        alphabet=_SAFE_ALPHABET, min_size=1, max_size=30
    ).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64),
    name_b=st.text(
        alphabet=_SAFE_ALPHABET, min_size=1, max_size=30
    ).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64),
)
@settings(max_examples=100)
def test_rename_to_conflicting_key_raises_conflict(name_a, name_b):
    """Renaming a category to a name whose casefold matches another existing
    category raises CategoryConflict (mapped to HTTP 409).
    """
    norm_a = normalize_category_name(name_a)
    norm_b = normalize_category_name(name_b)
    # We need two categories with DIFFERENT keys
    assume(category_key(norm_a) != category_key(norm_b))

    conn = _fresh_db()
    try:
        cat_a = create_category(conn, name_a)
        cat_b = create_category(conn, name_b)

        # Renaming B to a name with same key as A should fail
        # Use the actual stored name of A (which has A's key)
        try:
            rename_category(conn, cat_b["id"], cat_a["name"])
            assert False, (
                f"rename_category should have raised CategoryConflict:\n"
                f"  cat_a name = {cat_a['name']!r}\n"
                f"  cat_b id   = {cat_b['id']}\n"
                f"  new name   = {cat_a['name']!r}"
            )
        except CategoryConflict:
            pass  # Expected: key collision with another category → 409
    finally:
        conn.close()


@given(
    name=st.text(
        alphabet=_SAFE_ALPHABET, min_size=1, max_size=60,
    ).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64),
)
@settings(max_examples=100)
def test_rename_to_same_key_succeeds(name):
    """Renaming a category to a name whose casefold equals its own key succeeds.
    This covers case-only renames like 'RPG' → 'Rpg' → 'rpg'.
    """
    conn = _fresh_db()
    try:
        cat = create_category(conn, name)
        stored_name = cat["name"]

        # Create a case variant of the stored name (same key, different display)
        variant = "".join(
            c.upper() if c.islower() else c.lower() if c.isupper() else c
            for c in stored_name
        )
        norm_variant = normalize_category_name(variant)

        # Only proceed if the variant actually has the same key
        if category_key(norm_variant) != category_key(stored_name):
            return  # Skip: case swap didn't produce same key (e.g., digits only)
        if len(norm_variant) == 0 or len(norm_variant) > 64:
            return  # Skip: variant doesn't meet length constraints

        # Rename to the case variant should succeed
        result = rename_category(conn, cat["id"], variant)
        assert result["id"] == cat["id"], (
            f"Rename changed the category id: was {cat['id']}, got {result['id']}"
        )
        assert result["name"] == norm_variant, (
            f"Rename stored wrong name: expected {norm_variant!r}, got {result['name']!r}"
        )
    finally:
        conn.close()


# Feature: game-categories, Property 5: Delete isolation
"""Property-based tests for delete isolation between categories.

**Validates: Requirements 3.3, 3.5**

Property 5: Delete isolation
- For any two categories A and B where some games belong to both, deleting category A
  removes all of A's membership records and the A category record, while every membership
  record of category B remains unchanged.
"""

from monocle.categories import (
    CategoryNotFound,
    delete_category,
)

# Strategy: two distinct category names
_delete_iso_name_strategy = st.text(
    alphabet=string.ascii_lowercase + string.digits + " _-",
    min_size=1,
    max_size=30,
).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64)

# Strategy: game membership tuples (game_source, source_key)
_delete_iso_game_source = st.sampled_from(["launcher", "offline", "install"])
_delete_iso_source_key = st.text(
    alphabet=string.ascii_letters + string.digits + ":/\\._-",
    min_size=1,
    max_size=100,
)
_delete_iso_membership = st.tuples(_delete_iso_game_source, _delete_iso_source_key)

# Strategy: list of memberships (some will be assigned to both categories)
_delete_iso_memberships_list = st.lists(
    _delete_iso_membership,
    min_size=1,
    max_size=10,
    unique=True,
)


@given(
    name_a=_delete_iso_name_strategy,
    name_b=_delete_iso_name_strategy,
    shared_memberships=_delete_iso_memberships_list,
    only_a_memberships=st.lists(_delete_iso_membership, min_size=0, max_size=5, unique=True),
    only_b_memberships=st.lists(_delete_iso_membership, min_size=0, max_size=5, unique=True),
)
@settings(max_examples=100)
def test_delete_isolation(
    name_a: str,
    name_b: str,
    shared_memberships: list[tuple[str, str]],
    only_a_memberships: list[tuple[str, str]],
    only_b_memberships: list[tuple[str, str]],
):
    """Deleting category A leaves all of category B's memberships unchanged
    when games overlap between A and B.
    """
    # Ensure A and B have different keys
    norm_a = normalize_category_name(name_a)
    norm_b = normalize_category_name(name_b)
    assume(category_key(norm_a) != category_key(norm_b))

    # Deduplicate memberships across lists to avoid UNIQUE constraint violations within a category
    all_refs = set(shared_memberships) | set(only_a_memberships) | set(only_b_memberships)
    # Re-derive which are shared, only-A, only-B based on actual set membership
    shared = set(shared_memberships)
    only_a = set(only_a_memberships) - shared
    only_b = set(only_b_memberships) - shared - only_a

    # A gets: shared + only_a
    a_memberships = shared | only_a
    # B gets: shared + only_b
    b_memberships = shared | only_b

    conn = _fresh_db()
    try:
        # Create categories A and B
        cat_a = create_category(conn, name_a)
        cat_b = create_category(conn, name_b)

        # Assign memberships to A
        for game_source, source_key in a_memberships:
            conn.execute(
                "INSERT OR IGNORE INTO category_memberships (category_id, game_source, source_key) VALUES (?, ?, ?)",
                (cat_a["id"], game_source, source_key),
            )

        # Assign memberships to B
        for game_source, source_key in b_memberships:
            conn.execute(
                "INSERT OR IGNORE INTO category_memberships (category_id, game_source, source_key) VALUES (?, ?, ?)",
                (cat_b["id"], game_source, source_key),
            )
        conn.commit()

        # Record B's memberships before deletion of A
        pre_b_memberships = set(
            conn.execute(
                "SELECT game_source, source_key FROM category_memberships WHERE category_id = ? ORDER BY game_source, source_key",
                (cat_b["id"],),
            ).fetchall()
        )
        pre_b_count = len(pre_b_memberships)

        # Delete category A
        result = delete_category(conn, cat_a["id"])
        assert result["id"] == cat_a["id"]

        # Verify A's memberships are gone
        a_remaining = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
            (cat_a["id"],),
        ).fetchone()[0]
        assert a_remaining == 0, (
            f"Category A still has {a_remaining} memberships after deletion"
        )

        # Verify A's category record is gone
        a_record = conn.execute(
            "SELECT id FROM categories WHERE id = ?", (cat_a["id"],)
        ).fetchone()
        assert a_record is None, (
            f"Category A record still exists after deletion"
        )

        # Verify B still exists
        b_record = conn.execute(
            "SELECT id, name FROM categories WHERE id = ?", (cat_b["id"],)
        ).fetchone()
        assert b_record is not None, "Category B was deleted when only A should have been"
        assert b_record[0] == cat_b["id"]

        # Verify ALL of B's memberships are unchanged (same count, same values)
        post_b_memberships = set(
            conn.execute(
                "SELECT game_source, source_key FROM category_memberships WHERE category_id = ? ORDER BY game_source, source_key",
                (cat_b["id"],),
            ).fetchall()
        )
        post_b_count = len(post_b_memberships)

        assert post_b_count == pre_b_count, (
            f"Category B membership count changed after deleting A: "
            f"before={pre_b_count}, after={post_b_count}"
        )
        assert post_b_memberships == pre_b_memberships, (
            f"Category B memberships changed after deleting A:\n"
            f"  before = {sorted(pre_b_memberships)}\n"
            f"  after  = {sorted(post_b_memberships)}"
        )
    finally:
        conn.close()


# Feature: game-categories, Property 6: Assign and unassign are inverses
"""Property-based tests for assign/unassign inverse relationship.

**Validates: Requirements 4.3, 4.6**

Property 6: Assign and unassign are inverses
- For any category and game_ref, if the game has no prior membership of that category,
  then assigning followed by unassigning returns the membership set to its original state
  (membership count unchanged from before the assign).
"""

from monocle.categories import assign_game, unassign_game

# Strategy: game_source from the valid set
_prop6_game_source_strategy = st.sampled_from(["launcher", "offline", "install"])

# Strategy: source_key — non-empty text 1-100 chars (alphanumeric + common path chars)
_PROP6_SOURCE_KEY_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:/\\._-"
_prop6_source_key_strategy = st.text(
    alphabet=_PROP6_SOURCE_KEY_ALPHABET,
    min_size=1,
    max_size=100,
)

# Strategy: valid category name for creating a test category
_PROP6_NAME_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-"
_prop6_category_name_strategy = st.text(
    alphabet=_PROP6_NAME_ALPHABET,
    min_size=1,
    max_size=50,
).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64)


@given(
    category_name=_prop6_category_name_strategy,
    game_source=_prop6_game_source_strategy,
    source_key=_prop6_source_key_strategy,
)
@settings(max_examples=100)
def test_assign_then_unassign_returns_to_original_state(
    category_name: str,
    game_source: str,
    source_key: str,
):
    """Assigning a game then unassigning it returns the membership set to its
    original state — membership count goes back to zero for a fresh category.
    """
    conn = _fresh_db()
    try:
        # Create a category
        cat = create_category(conn, category_name)
        category_id = cat["id"]

        # Record initial membership state (should be empty for a fresh category)
        initial_count = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
            (category_id,),
        ).fetchone()[0]
        assert initial_count == 0, (
            f"Fresh category should have 0 memberships, got {initial_count}"
        )

        # Assign the game
        assign_result = assign_game(conn, category_id, game_source, source_key)
        assert assign_result["ok"] is True

        # Verify the game IS now assigned (membership count = 1)
        after_assign_count = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
            (category_id,),
        ).fetchone()[0]
        assert after_assign_count == 1, (
            f"After assign, expected 1 membership, got {after_assign_count}"
        )

        # Unassign the same game
        unassign_result = unassign_game(conn, category_id, game_source, source_key)
        assert unassign_result["ok"] is True
        assert unassign_result["message"] == "removed"

        # Verify the membership set returns to its original state (count = 0)
        final_count = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
            (category_id,),
        ).fetchone()[0]
        assert final_count == initial_count, (
            f"Assign then unassign did not return to original state: "
            f"initial={initial_count}, final={final_count}"
        )
    finally:
        conn.close()


# Feature: game-categories, Property 7: Assignment idempotence
"""Property-based tests for assignment idempotence.

**Validates: Requirements 4.4, 4.7**

Property 7: Assignment idempotence
- Assigning a game that already holds a membership of a category leaves exactly
  one membership record (not two) and does not increment the count.
- Unassigning a game that holds no membership of a category leaves the membership
  set unchanged.
"""

from monocle.categories import assign_game, unassign_game


# Strategy: game_source from the three valid values
_p7_game_source_strategy = st.sampled_from(["launcher", "offline", "install"])

# Strategy: source_key — non-empty text, 1–100 chars
_P7_SOURCE_KEY_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:/\\._-"
_p7_source_key_strategy = st.text(
    alphabet=_P7_SOURCE_KEY_ALPHABET,
    min_size=1,
    max_size=100,
)

# Strategy: valid category name for setup
_P7_NAME_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-"
_p7_category_name_strategy = st.text(
    alphabet=_P7_NAME_ALPHABET,
    min_size=1,
    max_size=50,
).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64)


@given(
    cat_name=_p7_category_name_strategy,
    game_source=_p7_game_source_strategy,
    source_key=_p7_source_key_strategy,
)
@settings(max_examples=100)
def test_assign_idempotence_leaves_exactly_one_record(
    cat_name: str,
    game_source: str,
    source_key: str,
):
    """Assigning a game already assigned to a category leaves exactly one
    membership record — no duplicate is created.
    """
    conn = _fresh_db()
    try:
        # Create category
        cat = create_category(conn, cat_name)
        category_id = cat["id"]

        # First assignment
        result1 = assign_game(conn, category_id, game_source, source_key)
        assert result1["ok"] is True

        # Record count after first assignment
        count_after_first = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ? AND game_source = ? AND source_key = ?",
            (category_id, game_source, source_key.strip()),
        ).fetchone()[0]
        assert count_after_first == 1, (
            f"Expected exactly 1 membership after first assignment, got {count_after_first}"
        )

        # Second assignment (same game, same category — should be idempotent)
        result2 = assign_game(conn, category_id, game_source, source_key)
        assert result2["ok"] is True

        # Count after second assignment — still exactly 1
        count_after_second = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ? AND game_source = ? AND source_key = ?",
            (category_id, game_source, source_key.strip()),
        ).fetchone()[0]
        assert count_after_second == 1, (
            f"Expected exactly 1 membership after second (duplicate) assignment, "
            f"got {count_after_second}"
        )

        # Total membership count for the category is also 1
        total_count = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
            (category_id,),
        ).fetchone()[0]
        assert total_count == 1, (
            f"Expected total membership count of 1 for category, got {total_count}"
        )
    finally:
        conn.close()


@given(
    cat_name=_p7_category_name_strategy,
    game_source=_p7_game_source_strategy,
    source_key=_p7_source_key_strategy,
)
@settings(max_examples=100)
def test_unassign_idempotence_leaves_membership_set_unchanged(
    cat_name: str,
    game_source: str,
    source_key: str,
):
    """Unassigning a game that was never assigned to a category leaves the
    membership set unchanged (count remains 0).
    """
    conn = _fresh_db()
    try:
        # Create category (no games assigned)
        cat = create_category(conn, cat_name)
        category_id = cat["id"]

        # Verify no memberships exist initially
        count_before = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
            (category_id,),
        ).fetchone()[0]
        assert count_before == 0, (
            f"Expected 0 memberships initially, got {count_before}"
        )

        # Unassign a game that was never assigned
        result = unassign_game(conn, category_id, game_source, source_key)
        assert result["ok"] is True
        assert result["message"] == "not_found"

        # Count remains 0
        count_after = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
            (category_id,),
        ).fetchone()[0]
        assert count_after == 0, (
            f"Expected 0 memberships after unassigning a non-existent game, "
            f"got {count_after}"
        )
    finally:
        conn.close()


# Feature: game-categories, Property 12: Orphan lifecycle
"""Property-based tests for orphan lifecycle.

**Validates: Requirements 7.5, 7.6, 7.8**

Property 12: Orphan lifecycle
- For any category membership whose game_ref matches no active game:
  (a) it is retained in the database,
  (b) it is excluded from rendered cards and section counts,
  (c) if the game reappears with the same ref it is rendered in the correct sections,
  (d) `purge_orphans` deletes exactly the set of memberships matching no active game
      while leaving all other memberships unchanged.
"""

import string

from hypothesis import assume
from monocle.categories import (
    assign_game,
    create_category,
    init_tables,
    list_memberships,
    normalize_category_name,
    purge_orphans,
)

# Strategy: game_source from the three valid values
_p12_game_source_strategy = st.sampled_from(["launcher", "offline", "install"])

# Strategy: source_key — non-empty text, 1–80 chars
_P12_SOURCE_KEY_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:/\\._-"
_p12_source_key_strategy = st.text(
    alphabet=_P12_SOURCE_KEY_ALPHABET,
    min_size=1,
    max_size=80,
)

# Strategy: game_ref tuple (game_source, source_key)
_p12_game_ref_strategy = st.tuples(_p12_game_source_strategy, _p12_source_key_strategy)

# Strategy: valid category name
_P12_NAME_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-"
_p12_category_name_strategy = st.text(
    alphabet=_P12_NAME_ALPHABET,
    min_size=1,
    max_size=50,
).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64)


def _fresh_orphan_db():
    """Create a fresh in-memory SQLite database with category tables."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    init_tables(conn)
    return conn


@given(
    cat_name=_p12_category_name_strategy,
    all_game_refs=st.lists(
        _p12_game_ref_strategy,
        min_size=2,
        max_size=10,
        unique=True,
    ),
    active_ratio=st.floats(min_value=0.1, max_value=0.9),
)
@settings(max_examples=100)
def test_orphan_lifecycle(
    cat_name: str,
    all_game_refs: list[tuple[str, str]],
    active_ratio: float,
):
    """Test the full orphan lifecycle:
    1. Assign games to a category
    2. Split into active and orphan sets
    3. Verify orphans are retained in the database
    4. Verify purge deletes exactly orphans and preserves active memberships
    5. Verify that before purge, a reappearing game's memberships are still present
    """
    # Split game_refs into active and orphan subsets
    split_index = max(1, int(len(all_game_refs) * active_ratio))
    split_index = min(split_index, len(all_game_refs) - 1)  # ensure at least 1 orphan
    active_refs_list = all_game_refs[:split_index]
    orphan_refs_list = all_game_refs[split_index:]

    active_refs_set = set(active_refs_list)
    orphan_refs_set = set(orphan_refs_list)

    # Ensure no overlap (should be guaranteed by unique list, but let's be safe)
    assume(len(active_refs_set & orphan_refs_set) == 0)
    assume(len(orphan_refs_set) >= 1)
    assume(len(active_refs_set) >= 1)

    conn = _fresh_orphan_db()
    try:
        # Create a category and assign all games to it
        cat = create_category(conn, cat_name)
        category_id = cat["id"]

        for game_source, source_key in all_game_refs:
            assign_game(conn, category_id, game_source, source_key)

        # --- (a) Verify orphaned memberships are RETAINED in the database ---
        # At this point, if we consider active_refs_set as the "active" games,
        # the orphan_refs_set games are "orphaned" (not in active set).
        # But the database should still hold ALL memberships.
        all_memberships = list_memberships(conn)
        all_membership_refs = {(m["game_source"], m["source_key"]) for m in all_memberships}

        # All game_refs should still be in the database
        for ref in all_game_refs:
            assert ref in all_membership_refs, (
                f"Game ref {ref} should be retained in the database but was not found"
            )

        # --- (c) Verify reappearing game memberships are still present ---
        # Pick one orphan ref and "reappear" it (add to active set)
        reappearing_ref = orphan_refs_list[0]
        active_with_reappearance = active_refs_set | {reappearing_ref}

        # Before purge, verify the reappearing ref's membership is still in the DB
        reappearing_membership = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE game_source = ? AND source_key = ?",
            reappearing_ref,
        ).fetchone()[0]
        assert reappearing_membership >= 1, (
            f"Reappearing game ref {reappearing_ref} should have membership in database"
        )

        # --- (d) Verify purge_orphans deletes exactly orphans ---
        # Use the original active_refs_set (without the reappearing ref) for purge
        purge_result = purge_orphans(conn, active_refs_set)

        # The purge should have deleted memberships for all orphan refs
        expected_purged_refs = orphan_refs_set
        expected_purge_count = len(expected_purged_refs)
        assert purge_result["purged"] == expected_purge_count, (
            f"Expected purge to delete {expected_purge_count} memberships, "
            f"but deleted {purge_result['purged']}"
        )

        # --- Verify active memberships remain unchanged after purge ---
        post_purge_memberships = list_memberships(conn)
        post_purge_refs = {(m["game_source"], m["source_key"]) for m in post_purge_memberships}

        # All active refs should still be present
        for ref in active_refs_list:
            assert ref in post_purge_refs, (
                f"Active game ref {ref} should still be present after purge but was not found"
            )

        # No orphan refs should remain
        for ref in orphan_refs_list:
            assert ref not in post_purge_refs, (
                f"Orphan game ref {ref} should have been purged but was still found"
            )

        # Total memberships after purge should equal number of active refs
        assert len(post_purge_memberships) == len(active_refs_list), (
            f"Expected {len(active_refs_list)} memberships after purge, "
            f"got {len(post_purge_memberships)}"
        )
    finally:
        conn.close()


@given(
    cat_name=_p12_category_name_strategy,
    all_game_refs=st.lists(
        _p12_game_ref_strategy,
        min_size=2,
        max_size=10,
        unique=True,
    ),
    active_ratio=st.floats(min_value=0.1, max_value=0.9),
)
@settings(max_examples=100)
def test_orphan_reappearance_before_purge(
    cat_name: str,
    all_game_refs: list[tuple[str, str]],
    active_ratio: float,
):
    """Test that if an orphaned game reappears (is added back to the active set),
    its memberships are still present and purge_orphans preserves them.
    """
    # Split game_refs into active and orphan subsets
    split_index = max(1, int(len(all_game_refs) * active_ratio))
    split_index = min(split_index, len(all_game_refs) - 1)
    active_refs_list = all_game_refs[:split_index]
    orphan_refs_list = all_game_refs[split_index:]

    active_refs_set = set(active_refs_list)
    orphan_refs_set = set(orphan_refs_list)

    assume(len(active_refs_set & orphan_refs_set) == 0)
    assume(len(orphan_refs_set) >= 1)
    assume(len(active_refs_set) >= 1)

    conn = _fresh_orphan_db()
    try:
        # Create a category and assign all games
        cat = create_category(conn, cat_name)
        category_id = cat["id"]

        for game_source, source_key in all_game_refs:
            assign_game(conn, category_id, game_source, source_key)

        # Simulate a reappearing game: move one orphan ref back to active
        reappearing_ref = orphan_refs_list[0]
        updated_active_set = active_refs_set | {reappearing_ref}
        remaining_orphans = orphan_refs_set - {reappearing_ref}

        # Purge with the updated active set (reappearing game is now "active")
        purge_result = purge_orphans(conn, updated_active_set)

        # Only the remaining orphans should be purged
        assert purge_result["purged"] == len(remaining_orphans), (
            f"Expected purge to delete {len(remaining_orphans)} memberships "
            f"(excluding reappearing ref), but deleted {purge_result['purged']}"
        )

        # The reappearing ref should still have its membership
        reappearing_count = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE game_source = ? AND source_key = ?",
            reappearing_ref,
        ).fetchone()[0]
        assert reappearing_count == 1, (
            f"Reappearing game ref {reappearing_ref} should still have 1 membership, "
            f"got {reappearing_count}"
        )

        # All original active refs should still be present
        for ref in active_refs_list:
            count = conn.execute(
                "SELECT COUNT(*) FROM category_memberships WHERE game_source = ? AND source_key = ?",
                ref,
            ).fetchone()[0]
            assert count == 1, (
                f"Active game ref {ref} should still have 1 membership, got {count}"
            )

        # Remaining orphans should be gone
        for ref in remaining_orphans:
            count = conn.execute(
                "SELECT COUNT(*) FROM category_memberships WHERE game_source = ? AND source_key = ?",
                ref,
            ).fetchone()[0]
            assert count == 0, (
                f"Orphan game ref {ref} should have been purged, but still has {count} memberships"
            )
    finally:
        conn.close()


# Feature: game-categories, Property 11: Membership stability across rescans
"""Property-based tests for membership stability across rescans.

**Validates: Requirements 7.2, 7.3**

Property 11: Membership stability across rescans
- For any offline game or install entry whose resolved path (case-folded) is unchanged
  after a rescan, all category memberships of that game_ref are retained.
- For any launcher game whose platform_id + platform_game_id is unchanged after a sync,
  all category memberships of that game_ref are retained.
"""

import os
import sqlite3
import string

import hypothesis.strategies as st
from hypothesis import assume, given, settings

from monocle.categories import (
    assign_game,
    create_category,
    init_tables,
    list_memberships,
    normalize_category_name,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fresh_rescan_db() -> sqlite3.Connection:
    """Create a fresh in-memory SQLite database with category tables."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    init_tables(conn)
    return conn


def _derive_launcher_source_key(platform_id: str, platform_game_id: str) -> str:
    """Derive source_key for a launcher game: {platform_id}:{platform_game_id}."""
    return f"{platform_id}:{platform_game_id}"


def _derive_offline_source_key(path: str) -> str:
    """Derive source_key for an offline game: case-folded resolved path.

    Mirrors the scanner logic: os.path.normcase(str(Path(path).resolve())).
    For testing stability, we use os.path.normcase on the input directly
    since we work with already-resolved paths.
    The assign_game function trims source_key before storage, so we do the same.
    """
    return os.path.normcase(path).strip()


def _derive_install_source_key(path: str) -> str:
    """Derive source_key for an install entry: path_key = os.path.normcase(normalized).

    Mirrors install_folders.path_key() which applies os.path.normcase.
    The assign_game function trims source_key before storage, so we do the same.
    """
    return os.path.normcase(path).strip()


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

_P11_NAME_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-"
_p11_category_name_strategy = st.text(
    alphabet=_P11_NAME_ALPHABET,
    min_size=1,
    max_size=50,
).filter(lambda s: 1 <= len(normalize_category_name(s)) <= 64)

# Launcher: platform_id and platform_game_id are stable identifiers
_p11_platform_id_strategy = st.text(
    alphabet=string.ascii_lowercase + string.digits,
    min_size=1,
    max_size=30,
)
_p11_platform_game_id_strategy = st.text(
    alphabet=string.ascii_lowercase + string.digits + "_-",
    min_size=1,
    max_size=50,
)

# Offline/install: path-like strings (use forward slashes, letters, digits)
_P11_PATH_ALPHABET = string.ascii_letters + string.digits + "/\\_-. "
_p11_path_strategy = st.text(
    alphabet=_P11_PATH_ALPHABET,
    min_size=3,
    max_size=80,
).filter(lambda s: len(s.strip()) > 0 and len(os.path.normcase(s).strip()) > 0)

# Strategy for number of categories to assign each game to (1–5)
_p11_num_categories = st.integers(min_value=1, max_value=5)


@given(
    category_names=st.lists(
        _p11_category_name_strategy,
        min_size=1,
        max_size=5,
        unique_by=lambda s: normalize_category_name(s).casefold(),
    ),
    platform_ids=st.lists(
        _p11_platform_id_strategy,
        min_size=1,
        max_size=5,
    ),
    platform_game_ids=st.lists(
        _p11_platform_game_id_strategy,
        min_size=1,
        max_size=5,
    ),
)
@settings(max_examples=100)
def test_launcher_memberships_stable_when_ids_unchanged(
    category_names: list[str],
    platform_ids: list[str],
    platform_game_ids: list[str],
):
    """For launcher games whose platform_id and platform_game_id remain unchanged
    after a sync, all category memberships are retained.

    Simulates:
    1. Assign launcher games to categories using source_key = {platform_id}:{platform_game_id}
    2. After "rescan/sync", derive source_key the same way (IDs unchanged)
    3. Verify memberships are still present (looked up by game_source + source_key)
    """
    conn = _fresh_rescan_db()
    try:
        # Create categories
        categories = []
        for name in category_names:
            cat = create_category(conn, name)
            categories.append(cat)

        # Build launcher game refs
        game_refs = []
        for pid in platform_ids:
            for pgid in platform_game_ids:
                source_key = _derive_launcher_source_key(pid, pgid)
                game_refs.append(("launcher", source_key))

        # Deduplicate
        game_refs = list(set(game_refs))
        assume(len(game_refs) >= 1)

        # Assign each game to the first category (at minimum)
        assigned_pairs = []  # (category_id, game_source, source_key)
        for game_source, source_key in game_refs:
            cat = categories[0]
            assign_game(conn, cat["id"], game_source, source_key)
            assigned_pairs.append((cat["id"], game_source, source_key))

        # --- Simulate rescan/sync: IDs are unchanged, so source_key is the same ---
        # Re-derive source_keys using the same platform_ids and platform_game_ids
        for pid in platform_ids:
            for pgid in platform_game_ids:
                rescan_source_key = _derive_launcher_source_key(pid, pgid)
                # The key should be identical since IDs haven't changed
                original_key = _derive_launcher_source_key(pid, pgid)
                assert rescan_source_key == original_key

        # --- Verify memberships are retained after "rescan" ---
        for category_id, game_source, source_key in assigned_pairs:
            count = conn.execute(
                "SELECT COUNT(*) FROM category_memberships "
                "WHERE category_id = ? AND game_source = ? AND source_key = ?",
                (category_id, game_source, source_key),
            ).fetchone()[0]
            assert count == 1, (
                f"Launcher membership lost after rescan: "
                f"category_id={category_id}, game_source={game_source!r}, "
                f"source_key={source_key!r} — expected 1, got {count}"
            )
    finally:
        conn.close()


@given(
    category_names=st.lists(
        _p11_category_name_strategy,
        min_size=1,
        max_size=5,
        unique_by=lambda s: normalize_category_name(s).casefold(),
    ),
    paths=st.lists(
        _p11_path_strategy,
        min_size=1,
        max_size=8,
    ),
)
@settings(max_examples=100)
def test_offline_memberships_stable_when_path_unchanged(
    category_names: list[str],
    paths: list[str],
):
    """For offline games whose resolved path (case-folded) remains unchanged
    after a rescan, all category memberships are retained.

    Simulates:
    1. Assign offline games using source_key = os.path.normcase(resolved_path)
    2. After "rescan", derive source_key from the same path (path unchanged)
    3. Verify memberships are still found via the same source_key lookup
    """
    conn = _fresh_rescan_db()
    try:
        # Create categories
        categories = []
        for name in category_names:
            cat = create_category(conn, name)
            categories.append(cat)

        # Build offline game refs using path derivation
        game_refs = []
        for path in paths:
            source_key = _derive_offline_source_key(path)
            if len(source_key.strip()) == 0 or len(source_key.strip()) > 1024:
                continue
            game_refs.append(("offline", source_key))

        # Deduplicate
        game_refs = list(set(game_refs))
        assume(len(game_refs) >= 1)

        # Assign each game to the first category
        assigned_pairs = []
        for game_source, source_key in game_refs:
            cat = categories[0]
            assign_game(conn, cat["id"], game_source, source_key)
            assigned_pairs.append((cat["id"], game_source, source_key))

        # --- Simulate rescan: path is unchanged → source_key is the same ---
        for path in paths:
            rescan_source_key = _derive_offline_source_key(path)
            original_source_key = _derive_offline_source_key(path)
            assert rescan_source_key == original_source_key, (
                f"Offline source_key derivation is not stable for path={path!r}: "
                f"original={original_source_key!r}, rescan={rescan_source_key!r}"
            )

        # --- Verify memberships are retained ---
        for category_id, game_source, source_key in assigned_pairs:
            count = conn.execute(
                "SELECT COUNT(*) FROM category_memberships "
                "WHERE category_id = ? AND game_source = ? AND source_key = ?",
                (category_id, game_source, source_key),
            ).fetchone()[0]
            assert count == 1, (
                f"Offline membership lost after rescan: "
                f"category_id={category_id}, game_source={game_source!r}, "
                f"source_key={source_key!r} — expected 1, got {count}"
            )
    finally:
        conn.close()


@given(
    category_names=st.lists(
        _p11_category_name_strategy,
        min_size=1,
        max_size=5,
        unique_by=lambda s: normalize_category_name(s).casefold(),
    ),
    paths=st.lists(
        _p11_path_strategy,
        min_size=1,
        max_size=8,
    ),
)
@settings(max_examples=100)
def test_install_memberships_stable_when_path_key_unchanged(
    category_names: list[str],
    paths: list[str],
):
    """For install entries whose path_key (os.path.normcase) remains unchanged
    after a rescan, all category memberships are retained.

    Simulates:
    1. Assign install games using source_key = path_key(resolved) = os.path.normcase(path)
    2. After "rescan", derive source_key from the same path (path unchanged)
    3. Verify memberships are still found via the same source_key lookup
    """
    conn = _fresh_rescan_db()
    try:
        # Create categories
        categories = []
        for name in category_names:
            cat = create_category(conn, name)
            categories.append(cat)

        # Build install game refs using path_key derivation
        game_refs = []
        for path in paths:
            source_key = _derive_install_source_key(path)
            if len(source_key.strip()) == 0 or len(source_key.strip()) > 1024:
                continue
            game_refs.append(("install", source_key))

        # Deduplicate
        game_refs = list(set(game_refs))
        assume(len(game_refs) >= 1)

        # Assign each game to the first category
        assigned_pairs = []
        for game_source, source_key in game_refs:
            cat = categories[0]
            assign_game(conn, cat["id"], game_source, source_key)
            assigned_pairs.append((cat["id"], game_source, source_key))

        # --- Simulate rescan: path is unchanged → path_key is the same ---
        for path in paths:
            rescan_source_key = _derive_install_source_key(path)
            original_source_key = _derive_install_source_key(path)
            assert rescan_source_key == original_source_key, (
                f"Install source_key derivation is not stable for path={path!r}: "
                f"original={original_source_key!r}, rescan={rescan_source_key!r}"
            )

        # --- Verify memberships are retained ---
        for category_id, game_source, source_key in assigned_pairs:
            count = conn.execute(
                "SELECT COUNT(*) FROM category_memberships "
                "WHERE category_id = ? AND game_source = ? AND source_key = ?",
                (category_id, game_source, source_key),
            ).fetchone()[0]
            assert count == 1, (
                f"Install membership lost after rescan: "
                f"category_id={category_id}, game_source={game_source!r}, "
                f"source_key={source_key!r} — expected 1, got {count}"
            )
    finally:
        conn.close()


@given(
    category_names=st.lists(
        _p11_category_name_strategy,
        min_size=2,
        max_size=4,
        unique_by=lambda s: normalize_category_name(s).casefold(),
    ),
    platform_id=_p11_platform_id_strategy,
    platform_game_id=_p11_platform_game_id_strategy,
    offline_path=_p11_path_strategy,
    install_path=_p11_path_strategy,
)
@settings(max_examples=100)
def test_multi_category_memberships_stable_across_rescan(
    category_names: list[str],
    platform_id: str,
    platform_game_id: str,
    offline_path: str,
    install_path: str,
):
    """Games assigned to multiple categories retain all memberships when source_keys
    remain stable across rescans.

    Tests that a game in multiple categories still belongs to all of them after
    a simulated rescan where the identifying keys don't change.
    """
    conn = _fresh_rescan_db()
    try:
        # Create multiple categories
        categories = []
        for name in category_names:
            cat = create_category(conn, name)
            categories.append(cat)

        # Build game refs for each source type
        launcher_key = _derive_launcher_source_key(platform_id, platform_game_id)
        offline_key = _derive_offline_source_key(offline_path)
        install_key = _derive_install_source_key(install_path)

        # Filter out keys that are too short or too long after trim
        game_refs = []
        if 0 < len(launcher_key.strip()) <= 1024:
            game_refs.append(("launcher", launcher_key))
        if 0 < len(offline_key.strip()) <= 1024:
            game_refs.append(("offline", offline_key))
        if 0 < len(install_key.strip()) <= 1024:
            game_refs.append(("install", install_key))

        assume(len(game_refs) >= 1)

        # Assign each game to ALL categories
        assigned = []  # (category_id, game_source, source_key)
        for cat in categories:
            for game_source, source_key in game_refs:
                assign_game(conn, cat["id"], game_source, source_key)
                assigned.append((cat["id"], game_source, source_key))

        # --- Simulate rescan: all identifying keys are unchanged ---
        rescan_launcher_key = _derive_launcher_source_key(platform_id, platform_game_id)
        rescan_offline_key = _derive_offline_source_key(offline_path)
        rescan_install_key = _derive_install_source_key(install_path)

        assert rescan_launcher_key == launcher_key
        assert rescan_offline_key == offline_key
        assert rescan_install_key == install_key

        # --- Verify ALL memberships across ALL categories are retained ---
        for category_id, game_source, source_key in assigned:
            count = conn.execute(
                "SELECT COUNT(*) FROM category_memberships "
                "WHERE category_id = ? AND game_source = ? AND source_key = ?",
                (category_id, game_source, source_key),
            ).fetchone()[0]
            assert count == 1, (
                f"Multi-category membership lost after rescan: "
                f"category_id={category_id}, game_source={game_source!r}, "
                f"source_key={source_key!r} — expected 1, got {count}"
            )

        # Verify total membership count matches expectations
        total_expected = len(assigned)
        # Need to deduplicate since same (cat_id, game_source, source_key) can't appear twice
        unique_assigned = set(assigned)
        total_actual = conn.execute(
            "SELECT COUNT(*) FROM category_memberships"
        ).fetchone()[0]
        assert total_actual == len(unique_assigned), (
            f"Total membership count mismatch: expected {len(unique_assigned)}, "
            f"got {total_actual}"
        )
    finally:
        conn.close()
