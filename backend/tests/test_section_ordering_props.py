# Feature: game-categories, Property 9: Section ordering
"""Property-based tests for section ordering in the Library view.

**Validates: Requirements 5.1, 5.2, 5.4, 4.2, 8.2**

Property 9: Section ordering
- Sections are ordered by category name in ascending order using case-insensitive
  comparison, with the Uncategorized section always last.
- Within each section, cards are ordered by game title (case-insensitive), then by
  game_source in the order launcher < offline < install, then by source_key
  (case-insensitive).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import hypothesis.strategies as st
from hypothesis import given, settings, assume


# ---------------------------------------------------------------------------
# Pure Python re-implementation of the ordering logic from Library.tsx
# ---------------------------------------------------------------------------

SOURCE_ORDER = {"launcher": 0, "offline": 1, "install": 2}


@dataclass(frozen=True)
class GameEntry:
    """Represents a unified game entry (same shape as UnifiedEntry in Library.tsx)."""
    title: str
    kind: str  # "launcher" | "offline" | "install"
    source_key: str


@dataclass
class CategorySection:
    """A section in the grouped library view."""
    id: Optional[int]  # None for Uncategorized
    name: str
    entries: list[GameEntry]


@dataclass(frozen=True)
class CategoryMembership:
    """A membership associating a category with a game."""
    category_id: int
    game_source: str
    source_key: str


@dataclass(frozen=True)
class Category:
    """A category definition."""
    id: int
    name: str


def sort_section_entries(entries: list[GameEntry]) -> list[GameEntry]:
    """Sort entries within a section by:
    1. title (case-insensitive)
    2. source order (launcher=0 < offline=1 < install=2)
    3. source_key (case-insensitive)
    """
    return sorted(entries, key=lambda e: (
        e.title.casefold(),
        SOURCE_ORDER.get(e.kind, 99),
        e.source_key.casefold(),
    ))


def build_sections(
    all_entries: list[GameEntry],
    categories: list[Category],
    memberships: list[CategoryMembership],
) -> list[CategorySection]:
    """Group entries into category sections + Uncategorized.
    Sections ordered by name (case-insensitive), Uncategorized last.
    """
    # Build lookup: (game_source, source_key) -> set of category IDs
    membership_map: dict[tuple[str, str], set[int]] = {}
    for m in memberships:
        key = (m.game_source, m.source_key)
        if key not in membership_map:
            membership_map[key] = set()
        membership_map[key].add(m.category_id)

    # Initialize sections per category
    category_map: dict[int, CategorySection] = {}
    for cat in categories:
        category_map[cat.id] = CategorySection(id=cat.id, name=cat.name, entries=[])
    uncategorized = CategorySection(id=None, name="Uncategorized", entries=[])

    # Distribute entries into sections
    for entry in all_entries:
        lookup_key = (entry.kind, entry.source_key)
        cat_ids = membership_map.get(lookup_key)

        if cat_ids and len(cat_ids) > 0:
            for cat_id in cat_ids:
                section = category_map.get(cat_id)
                if section is not None:
                    section.entries.append(entry)
        else:
            uncategorized.entries.append(entry)

    # Sort sections by category name (case-insensitive), Uncategorized last
    category_sections = sorted(
        category_map.values(),
        key=lambda s: s.name.casefold(),
    )

    # Sort entries within each section
    for section in category_sections:
        section.entries = sort_section_entries(section.entries)
    uncategorized.entries = sort_section_entries(uncategorized.entries)

    return list(category_sections) + [uncategorized]


# ---------------------------------------------------------------------------
# Hypothesis strategies
# ---------------------------------------------------------------------------

# Category names: printable text with mixed case, 1-30 chars
_CATEGORY_NAME_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-"
_category_name_strategy = st.text(
    alphabet=_CATEGORY_NAME_ALPHABET,
    min_size=1,
    max_size=30,
).filter(lambda s: len(s.strip()) >= 1)

# Game titles: mixed case text
_TITLE_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _-:'"
_game_title_strategy = st.text(
    alphabet=_TITLE_ALPHABET,
    min_size=1,
    max_size=40,
)

# Game source
_game_source_strategy = st.sampled_from(["launcher", "offline", "install"])

# Source key: non-empty text resembling paths/ids
_SOURCE_KEY_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789:/\\._-"
_source_key_strategy = st.text(
    alphabet=_SOURCE_KEY_ALPHABET,
    min_size=1,
    max_size=60,
)

# A game entry
_game_entry_strategy = st.builds(
    GameEntry,
    title=_game_title_strategy,
    kind=_game_source_strategy,
    source_key=_source_key_strategy,
)

# A category with an explicit id
@st.composite
def _categories_strategy(draw):
    """Generate a list of 1-8 categories with unique IDs and distinct names."""
    count = draw(st.integers(min_value=1, max_value=8))
    names = draw(
        st.lists(
            _category_name_strategy,
            min_size=count,
            max_size=count,
            unique_by=lambda s: s.strip().casefold(),
        )
    )
    return [Category(id=i + 1, name=names[i]) for i in range(count)]


# ---------------------------------------------------------------------------
# Property tests
# ---------------------------------------------------------------------------

@given(
    categories=_categories_strategy(),
    entries=st.lists(_game_entry_strategy, min_size=1, max_size=20),
    membership_fraction=st.floats(min_value=0.0, max_value=1.0),
)
@settings(max_examples=200)
def test_sections_ordered_by_name_case_insensitive_uncategorized_last(
    categories: list[Category],
    entries: list[GameEntry],
    membership_fraction: float,
):
    """Sections are ordered by category name case-insensitive, Uncategorized last."""
    # Generate some memberships: assign fraction of entries to random categories
    memberships = []
    for entry in entries:
        if hash((entry.title, entry.kind, entry.source_key)) % 100 < membership_fraction * 100:
            # Assign to a random category (deterministic based on entry)
            cat_idx = hash(entry.source_key) % len(categories)
            memberships.append(CategoryMembership(
                category_id=categories[cat_idx].id,
                game_source=entry.kind,
                source_key=entry.source_key,
            ))

    sections = build_sections(entries, categories, memberships)

    # The last section must always be Uncategorized
    assert sections[-1].id is None, (
        f"Last section is not Uncategorized: id={sections[-1].id}, name={sections[-1].name!r}"
    )
    assert sections[-1].name == "Uncategorized"

    # All sections before the last must be category sections (non-None id)
    for s in sections[:-1]:
        assert s.id is not None, (
            f"Found a section with id=None before Uncategorized: name={s.name!r}"
        )

    # Category sections must be ordered by name case-insensitive
    category_sections = sections[:-1]
    for i in range(len(category_sections) - 1):
        name_a = category_sections[i].name.casefold()
        name_b = category_sections[i + 1].name.casefold()
        assert name_a <= name_b, (
            f"Sections not in case-insensitive ascending order:\n"
            f"  sections[{i}].name = {category_sections[i].name!r} (casefold={name_a!r})\n"
            f"  sections[{i+1}].name = {category_sections[i+1].name!r} (casefold={name_b!r})"
        )


@given(
    categories=_categories_strategy(),
    entries=st.lists(_game_entry_strategy, min_size=2, max_size=25),
)
@settings(max_examples=200)
def test_cards_within_sections_ordered_by_title_source_sourcekey(
    categories: list[Category],
    entries: list[GameEntry],
):
    """Cards within each section are ordered by title (case-insensitive),
    then source order (launcher < offline < install), then source_key (case-insensitive).
    """
    # Assign entries to categories in a deterministic pattern
    memberships = []
    for i, entry in enumerate(entries):
        if i % 3 != 0:  # Leave every third entry uncategorized
            cat_idx = i % len(categories)
            memberships.append(CategoryMembership(
                category_id=categories[cat_idx].id,
                game_source=entry.kind,
                source_key=entry.source_key,
            ))

    sections = build_sections(entries, categories, memberships)

    # Verify ordering within each section
    for section in sections:
        section_entries = section.entries
        for i in range(len(section_entries) - 1):
            a = section_entries[i]
            b = section_entries[i + 1]

            key_a = (a.title.casefold(), SOURCE_ORDER.get(a.kind, 99), a.source_key.casefold())
            key_b = (b.title.casefold(), SOURCE_ORDER.get(b.kind, 99), b.source_key.casefold())

            assert key_a <= key_b, (
                f"Entries within section '{section.name}' not correctly ordered:\n"
                f"  entries[{i}] = ({a.title!r}, {a.kind!r}, {a.source_key!r})\n"
                f"    sort key = {key_a}\n"
                f"  entries[{i+1}] = ({b.title!r}, {b.kind!r}, {b.source_key!r})\n"
                f"    sort key = {key_b}"
            )


@given(
    categories=_categories_strategy(),
    entries=st.lists(_game_entry_strategy, min_size=1, max_size=15),
)
@settings(max_examples=100)
def test_section_order_stable_with_duplicate_titles(
    categories: list[Category],
    entries: list[GameEntry],
):
    """When multiple entries have the same title, ordering falls through to
    source order then source_key, maintaining a total order.
    """
    # Create entries with intentionally duplicate titles
    if len(entries) >= 2:
        # Make first two entries share a title
        forced_entries = list(entries)
        forced_entries[1] = GameEntry(
            title=entries[0].title,
            kind=entries[1].kind,
            source_key=entries[1].source_key,
        )
    else:
        forced_entries = entries

    # Assign all to same category
    memberships = [
        CategoryMembership(
            category_id=categories[0].id,
            game_source=e.kind,
            source_key=e.source_key,
        )
        for e in forced_entries
    ]

    sections = build_sections(forced_entries, categories, memberships)

    # Find the first category section
    cat_section = next((s for s in sections if s.id == categories[0].id), None)
    assert cat_section is not None

    # Verify correct ordering within the section
    for i in range(len(cat_section.entries) - 1):
        a = cat_section.entries[i]
        b = cat_section.entries[i + 1]

        key_a = (a.title.casefold(), SOURCE_ORDER.get(a.kind, 99), a.source_key.casefold())
        key_b = (b.title.casefold(), SOURCE_ORDER.get(b.kind, 99), b.source_key.casefold())

        assert key_a <= key_b, (
            f"Entries with duplicate titles not correctly tie-broken:\n"
            f"  entries[{i}] = ({a.title!r}, {a.kind!r}, {a.source_key!r})\n"
            f"    sort key = {key_a}\n"
            f"  entries[{i+1}] = ({b.title!r}, {b.kind!r}, {b.source_key!r})\n"
            f"    sort key = {key_b}"
        )


@given(
    entries=st.lists(_game_entry_strategy, min_size=0, max_size=15),
)
@settings(max_examples=100)
def test_uncategorized_always_last_even_with_no_categories(
    entries: list[GameEntry],
):
    """When zero categories exist, Uncategorized is the only section and is last."""
    sections = build_sections(entries, [], [])

    # Should have exactly one section: Uncategorized
    assert len(sections) == 1
    assert sections[0].id is None
    assert sections[0].name == "Uncategorized"

    # All entries should be in Uncategorized, in correct order
    for i in range(len(sections[0].entries) - 1):
        a = sections[0].entries[i]
        b = sections[0].entries[i + 1]

        key_a = (a.title.casefold(), SOURCE_ORDER.get(a.kind, 99), a.source_key.casefold())
        key_b = (b.title.casefold(), SOURCE_ORDER.get(b.kind, 99), b.source_key.casefold())

        assert key_a <= key_b, (
            f"Uncategorized entries not correctly ordered:\n"
            f"  entries[{i}] = ({a.title!r}, {a.kind!r}, {a.source_key!r})\n"
            f"    sort key = {key_a}\n"
            f"  entries[{i+1}] = ({b.title!r}, {b.kind!r}, {b.source_key!r})\n"
            f"    sort key = {key_b}"
        )
