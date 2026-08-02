# Feature: game-categories, Property 8: Grouping is a correct partition
"""Property-based tests for grouping correctness (partition).

**Validates: Requirements 5.2, 5.3, 5.4, 5.13**

Property 8: Grouping is a correct partition
- The union of game cards across all category sections plus the Uncategorized section
  equals exactly the set of all games.
- Each game appears in a category section if and only if it holds a membership of that
  category.
- A game appears in the Uncategorized section if and only if it holds zero memberships.
"""

from __future__ import annotations

import string
from dataclasses import dataclass

import hypothesis.strategies as st
from hypothesis import given, settings


# ---------------------------------------------------------------------------
# Pure grouping logic (mirrors frontend buildSections in Library.tsx)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GameEntry:
    """Represents a unified game entry with a unique key, source, and source_key."""
    key: str  # unique display key (e.g. "launcher-1", "offline-2")
    title: str
    game_source: str  # "launcher" | "offline" | "install"
    source_key: str  # natural key matching backend derivation


@dataclass
class CategoryDef:
    """A category definition."""
    id: int
    name: str


@dataclass
class Membership:
    """A category membership record."""
    category_id: int
    game_source: str
    source_key: str


@dataclass
class Section:
    """A grouped section (category or Uncategorized)."""
    category_id: int | None  # None for Uncategorized
    name: str
    entries: list[GameEntry]


def build_sections(
    all_entries: list[GameEntry],
    categories: list[CategoryDef],
    memberships: list[Membership],
) -> list[Section]:
    """Groups entries into category sections + Uncategorized.

    This is the pure Python equivalent of the frontend buildSections() function
    in Library.tsx. It faithfully mirrors the grouping logic:
    1. Build a membership map: (game_source:source_key) -> set of category_ids
    2. For each entry, distribute it to matching category sections
    3. If an entry has zero memberships, place it in Uncategorized
    """
    # Build lookup: "game_source:source_key" -> set of category IDs
    membership_map: dict[str, set[int]] = {}
    for m in memberships:
        lookup_key = f"{m.game_source}:{m.source_key}"
        if lookup_key not in membership_map:
            membership_map[lookup_key] = set()
        membership_map[lookup_key].add(m.category_id)

    # Initialize sections per category
    category_map: dict[int, Section] = {}
    for cat in categories:
        category_map[cat.id] = Section(category_id=cat.id, name=cat.name, entries=[])
    uncategorized = Section(category_id=None, name="Uncategorized", entries=[])

    # Distribute entries into sections
    for entry in all_entries:
        lookup_key = f"{entry.game_source}:{entry.source_key}"
        cat_ids = membership_map.get(lookup_key)

        if cat_ids and len(cat_ids) > 0:
            for cat_id in cat_ids:
                section = category_map.get(cat_id)
                if section is not None:
                    section.entries.append(entry)
        else:
            uncategorized.entries.append(entry)

    # Combine: category sections + Uncategorized last
    all_sections = list(category_map.values())
    all_sections.append(uncategorized)
    return all_sections


# ---------------------------------------------------------------------------
# Hypothesis strategies
# ---------------------------------------------------------------------------

_VALID_NAME_ALPHABET = string.ascii_letters + string.digits + " _-"
_SOURCE_KEY_ALPHABET = string.ascii_letters + string.digits + ":/\\._-"

# Strategy: game_source
_game_source_strategy = st.sampled_from(["launcher", "offline", "install"])

# Strategy: source_key (non-empty, reasonable length)
_source_key_strategy = st.text(
    alphabet=_SOURCE_KEY_ALPHABET,
    min_size=1,
    max_size=60,
)

# Strategy: game title
_title_strategy = st.text(
    alphabet=string.ascii_letters + string.digits + " -_'",
    min_size=1,
    max_size=50,
)

# Strategy: category name
_category_name_strategy = st.text(
    alphabet=_VALID_NAME_ALPHABET,
    min_size=1,
    max_size=40,
)


@st.composite
def _game_entries_strategy(draw):
    """Generate a list of unique game entries."""
    count = draw(st.integers(min_value=1, max_value=20))
    entries = []
    seen_refs = set()
    for i in range(count):
        game_source = draw(_game_source_strategy)
        source_key = draw(_source_key_strategy)
        # Ensure unique (game_source, source_key) pairs
        ref = (game_source, source_key)
        if ref in seen_refs:
            continue
        seen_refs.add(ref)
        title = draw(_title_strategy)
        key = f"{game_source}-{i}"
        entries.append(GameEntry(key=key, title=title, game_source=game_source, source_key=source_key))
    return entries


@st.composite
def _categories_strategy(draw):
    """Generate a list of unique categories (1-8 categories)."""
    count = draw(st.integers(min_value=1, max_value=8))
    categories = []
    seen_names = set()
    for i in range(count):
        name = draw(_category_name_strategy)
        if name.strip().casefold() in seen_names:
            continue
        seen_names.add(name.strip().casefold())
        categories.append(CategoryDef(id=i + 1, name=name))
    return categories


@st.composite
def _grouping_scenario(draw):
    """Generate a complete grouping scenario: entries, categories, and memberships.

    Memberships only reference valid category IDs and valid (game_source, source_key)
    pairs from the generated entries.
    """
    entries = draw(_game_entries_strategy())
    categories = draw(_categories_strategy())

    # Generate memberships referencing valid entries and categories
    memberships = []
    if entries and categories:
        for entry in entries:
            # Each entry may be assigned to 0..len(categories) categories
            assigned_cats = draw(st.lists(
                st.sampled_from([c.id for c in categories]),
                min_size=0,
                max_size=min(len(categories), 5),
                unique=True,
            ))
            for cat_id in assigned_cats:
                memberships.append(Membership(
                    category_id=cat_id,
                    game_source=entry.game_source,
                    source_key=entry.source_key,
                ))

    return entries, categories, memberships


# ---------------------------------------------------------------------------
# Property tests
# ---------------------------------------------------------------------------


@given(scenario=_grouping_scenario())
@settings(max_examples=200)
def test_union_of_all_sections_equals_total_game_set(scenario):
    """The union of game cards across all category sections plus the
    Uncategorized section equals exactly the set of all games.

    Each game appears at least once across all sections combined.
    """
    entries, categories, memberships = scenario

    sections = build_sections(entries, categories, memberships)

    # Collect all entry keys found across all sections
    keys_in_sections: set[str] = set()
    for section in sections:
        for entry in section.entries:
            keys_in_sections.add(entry.key)

    # The set of all input entry keys
    all_entry_keys = {e.key for e in entries}

    # Every game from the input must appear in at least one section
    assert all_entry_keys == keys_in_sections, (
        f"Union of section cards does not equal total game set.\n"
        f"  Missing from sections: {all_entry_keys - keys_in_sections}\n"
        f"  Extra in sections: {keys_in_sections - all_entry_keys}"
    )


@given(scenario=_grouping_scenario())
@settings(max_examples=200)
def test_game_in_category_section_iff_has_membership(scenario):
    """A game appears in a category section if and only if it holds a
    membership of that category.
    """
    entries, categories, memberships = scenario

    sections = build_sections(entries, categories, memberships)

    # Build the expected membership map: (game_source, source_key) -> set of cat IDs
    expected_memberships: dict[tuple[str, str], set[int]] = {}
    for m in memberships:
        ref = (m.game_source, m.source_key)
        if ref not in expected_memberships:
            expected_memberships[ref] = set()
        expected_memberships[ref].add(m.category_id)

    # Check each category section
    category_sections = [s for s in sections if s.category_id is not None]
    for section in category_sections:
        cat_id = section.category_id
        # All entries in this section must have a membership of this category
        for entry in section.entries:
            ref = (entry.game_source, entry.source_key)
            cat_ids_for_ref = expected_memberships.get(ref, set())
            assert cat_id in cat_ids_for_ref, (
                f"Game {entry.key} (ref={ref}) appears in category section "
                f"'{section.name}' (id={cat_id}) but has no membership of it.\n"
                f"  Game's memberships: {cat_ids_for_ref}"
            )

    # Also verify the reverse: if a game has a membership of a category,
    # it must appear in that category's section
    entry_by_ref: dict[tuple[str, str], GameEntry] = {}
    for entry in entries:
        entry_by_ref[(entry.game_source, entry.source_key)] = entry

    for section in category_sections:
        cat_id = section.category_id
        entries_in_section_refs = {
            (e.game_source, e.source_key) for e in section.entries
        }
        # Check every entry that has a membership of this category
        for ref, cat_ids in expected_memberships.items():
            if cat_id in cat_ids and ref in entry_by_ref:
                assert ref in entries_in_section_refs, (
                    f"Game ref {ref} has membership of category "
                    f"'{section.name}' (id={cat_id}) but does not appear in its section."
                )


@given(scenario=_grouping_scenario())
@settings(max_examples=200)
def test_game_in_uncategorized_iff_zero_memberships(scenario):
    """A game appears in the Uncategorized section if and only if it holds
    zero memberships.
    """
    entries, categories, memberships = scenario

    sections = build_sections(entries, categories, memberships)

    # Find the Uncategorized section (last one, category_id=None)
    uncategorized_section = next(
        (s for s in sections if s.category_id is None), None
    )
    assert uncategorized_section is not None, (
        "Uncategorized section should always exist in the output"
    )

    # Build the membership map
    membership_map: dict[tuple[str, str], set[int]] = {}
    for m in memberships:
        ref = (m.game_source, m.source_key)
        if ref not in membership_map:
            membership_map[ref] = set()
        membership_map[ref].add(m.category_id)

    # Only keep memberships that reference existing category IDs
    valid_cat_ids = {c.id for c in categories}

    uncategorized_refs = {
        (e.game_source, e.source_key) for e in uncategorized_section.entries
    }

    for entry in entries:
        ref = (entry.game_source, entry.source_key)
        # Effective memberships: only count category IDs that exist
        effective_cat_ids = membership_map.get(ref, set()) & valid_cat_ids

        if len(effective_cat_ids) == 0:
            # Game has zero memberships → must be in Uncategorized
            assert ref in uncategorized_refs, (
                f"Game {entry.key} (ref={ref}) has zero memberships but is "
                f"NOT in the Uncategorized section."
            )
        else:
            # Game has memberships → must NOT be in Uncategorized
            assert ref not in uncategorized_refs, (
                f"Game {entry.key} (ref={ref}) has {len(effective_cat_ids)} "
                f"memberships but IS in the Uncategorized section.\n"
                f"  Memberships: {effective_cat_ids}"
            )
