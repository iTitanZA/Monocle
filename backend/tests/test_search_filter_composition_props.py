# Feature: game-categories, Property 10: Search and category filter composition
"""Property-based tests for search and category filter composition.

**Validates: Requirements 6.1, 6.2, 6.3, 6.5, 6.7, 6.8**

Property 10: Search and category filter composition
- A card is visible iff (a) its title contains the search text as a case-insensitive
  substring (or search is empty), AND (b) it belongs to a selected category section or
  the Uncategorized section (or no filter entries are selected).
- Sections with zero visible cards are not rendered.
"""

from __future__ import annotations

import string
from dataclasses import dataclass, field

import hypothesis.strategies as st
from hypothesis import given, settings, assume


# ---------------------------------------------------------------------------
# Pure Python re-implementation of search + filter composition logic
# from Library.tsx
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GameEntry:
    """Represents a unified game entry."""
    key: str
    title: str
    game_source: str  # "launcher" | "offline" | "install"
    source_key: str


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
    entries: list[GameEntry] = field(default_factory=list)


def build_sections(
    all_entries: list[GameEntry],
    categories: list[CategoryDef],
    memberships: list[Membership],
) -> list[Section]:
    """Groups entries into category sections + Uncategorized.

    Mirrors frontend buildSections() in Library.tsx.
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


def apply_category_filter(
    sections: list[Section],
    selected_filters: set[int | str],
) -> list[Section]:
    """Apply category filter: show all when no filter selected, otherwise only selected.

    Mirrors the categoryFilteredSections logic in Library.tsx.
    """
    if len(selected_filters) == 0:
        return sections

    result = []
    for section in sections:
        if section.category_id is None:
            if "uncategorized" in selected_filters:
                result.append(section)
        else:
            if section.category_id in selected_filters:
                result.append(section)
    return result


def apply_search_filter(
    sections: list[Section],
    search_text: str,
) -> list[Section]:
    """Apply search filter within each section, remove empty sections when search active.

    Mirrors the visibleSections logic in Library.tsx:
    - effectiveSearch = search.trim().slice(0, 256)
    - Filter entries whose title.toLowerCase().includes(effectiveSearch.toLowerCase())
    - Remove sections with zero entries when search is active
    """
    effective_search = search_text.strip()[:256]
    is_search_active = len(effective_search) > 0

    result = []
    for section in sections:
        if not is_search_active:
            result.append(section)
        else:
            filtered_entries = [
                entry for entry in section.entries
                if effective_search.lower() in entry.title.lower()
            ]
            # Only include sections with matching cards when search is active
            if len(filtered_entries) > 0:
                result.append(Section(
                    category_id=section.category_id,
                    name=section.name,
                    entries=filtered_entries,
                ))
    return result


def compute_visible_sections(
    all_entries: list[GameEntry],
    categories: list[CategoryDef],
    memberships: list[Membership],
    selected_filters: set[int | str],
    search_text: str,
) -> list[Section]:
    """Full pipeline: build sections -> apply category filter -> apply search filter.

    Mirrors the complete composition in Library.tsx.
    """
    sections = build_sections(all_entries, categories, memberships)
    category_filtered = apply_category_filter(sections, selected_filters)
    visible = apply_search_filter(category_filtered, search_text)
    return visible


def card_is_visible(
    entry: GameEntry,
    categories: list[CategoryDef],
    memberships: list[Membership],
    selected_filters: set[int | str],
    search_text: str,
) -> bool:
    """Determine if a single card should be visible based on search + filter rules.

    A card is visible iff:
    (a) search is empty OR title.lower() contains effectiveSearch.lower()
    AND
    (b) filter is empty OR the card's section is in selectedFilters
    """
    effective_search = search_text.strip()[:256]
    is_search_active = len(effective_search) > 0
    is_filter_active = len(selected_filters) > 0

    # Condition (a): search match
    if is_search_active:
        if effective_search.lower() not in entry.title.lower():
            return False

    # Condition (b): filter match
    if is_filter_active:
        # Determine which sections this card belongs to
        lookup_key = f"{entry.game_source}:{entry.source_key}"
        membership_map: dict[str, set[int]] = {}
        for m in memberships:
            mk = f"{m.game_source}:{m.source_key}"
            if mk not in membership_map:
                membership_map[mk] = set()
            membership_map[mk].add(m.category_id)

        cat_ids = membership_map.get(lookup_key, set())
        # Only count memberships for categories that actually exist
        valid_cat_ids = {c.id for c in categories}
        effective_cat_ids = cat_ids & valid_cat_ids

        if len(effective_cat_ids) == 0:
            # Card is in Uncategorized
            if "uncategorized" not in selected_filters:
                return False
        else:
            # Card is in one or more category sections
            # Visible if at least one of its categories is selected
            if not any(cat_id in selected_filters for cat_id in effective_cat_ids):
                return False

    return True


# ---------------------------------------------------------------------------
# Hypothesis strategies
# ---------------------------------------------------------------------------

_VALID_NAME_ALPHABET = string.ascii_letters + string.digits + " _-"
_SOURCE_KEY_ALPHABET = string.ascii_letters + string.digits + ":/\\._-"
_TITLE_ALPHABET = string.ascii_letters + string.digits + " -_'"
# Include characters that might appear in search but also partial title matches
_SEARCH_ALPHABET = string.ascii_letters + string.digits + " -_"

_game_source_strategy = st.sampled_from(["launcher", "offline", "install"])

_source_key_strategy = st.text(
    alphabet=_SOURCE_KEY_ALPHABET,
    min_size=1,
    max_size=40,
)

_title_strategy = st.text(
    alphabet=_TITLE_ALPHABET,
    min_size=1,
    max_size=40,
)

_category_name_strategy = st.text(
    alphabet=_VALID_NAME_ALPHABET,
    min_size=1,
    max_size=30,
)

# Search text: can be empty (no search) or a partial string
_search_strategy = st.one_of(
    st.just(""),  # No search active
    st.text(alphabet=_SEARCH_ALPHABET, min_size=1, max_size=20),
)


@st.composite
def _game_entries_strategy(draw):
    """Generate a list of unique game entries."""
    count = draw(st.integers(min_value=1, max_value=15))
    entries = []
    seen_refs = set()
    for i in range(count):
        game_source = draw(_game_source_strategy)
        source_key = draw(_source_key_strategy)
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
    """Generate a list of unique categories (1-6 categories)."""
    count = draw(st.integers(min_value=1, max_value=6))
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
def _filter_composition_scenario(draw):
    """Generate a complete scenario: entries, categories, memberships, filter, search.

    Memberships only reference valid category IDs and valid game entries.
    Filter selections only reference valid category IDs or "uncategorized".
    """
    entries = draw(_game_entries_strategy())
    categories = draw(_categories_strategy())

    # Generate memberships referencing valid entries and categories
    memberships = []
    if entries and categories:
        for entry in entries:
            assigned_cats = draw(st.lists(
                st.sampled_from([c.id for c in categories]),
                min_size=0,
                max_size=min(len(categories), 4),
                unique=True,
            ))
            for cat_id in assigned_cats:
                memberships.append(Membership(
                    category_id=cat_id,
                    game_source=entry.game_source,
                    source_key=entry.source_key,
                ))

    # Generate filter selection: subset of category IDs + possibly "uncategorized"
    possible_filter_entries = [c.id for c in categories] + ["uncategorized"]
    selected_filters = set(draw(st.lists(
        st.sampled_from(possible_filter_entries),
        min_size=0,
        max_size=len(possible_filter_entries),
        unique=True,
    )))

    # Generate search text
    search_text = draw(_search_strategy)

    return entries, categories, memberships, selected_filters, search_text


# ---------------------------------------------------------------------------
# Property tests
# ---------------------------------------------------------------------------


@given(scenario=_filter_composition_scenario())
@settings(max_examples=200)
def test_card_visible_iff_matches_search_and_filter(scenario):
    """A card is visible iff title matches search AND belongs to selected section
    (or no filter active).

    This tests the core composition invariant: for every card in the input set,
    its visibility in the output sections matches the expected visibility computed
    independently from the search and filter predicates.
    """
    entries, categories, memberships, selected_filters, search_text = scenario

    # Compute the visible sections using the full pipeline
    visible_sections = compute_visible_sections(
        entries, categories, memberships, selected_filters, search_text,
    )

    # Collect all visible card keys from the rendered sections
    visible_keys: set[str] = set()
    for section in visible_sections:
        for entry in section.entries:
            visible_keys.add(entry.key)

    # For each entry, verify visibility matches the expected predicate
    for entry in entries:
        expected_visible = card_is_visible(
            entry, categories, memberships, selected_filters, search_text,
        )
        actually_visible = entry.key in visible_keys

        assert expected_visible == actually_visible, (
            f"Visibility mismatch for card '{entry.title}' (key={entry.key}).\n"
            f"  Expected visible: {expected_visible}\n"
            f"  Actually visible: {actually_visible}\n"
            f"  Search: '{search_text}' (effective: '{search_text.strip()[:256]}')\n"
            f"  Filter: {selected_filters}\n"
            f"  Entry game_source: {entry.game_source}, source_key: {entry.source_key}"
        )


@given(scenario=_filter_composition_scenario())
@settings(max_examples=200)
def test_sections_with_zero_visible_cards_not_rendered(scenario):
    """Sections with zero visible cards are not rendered when search is active.

    Per the Library.tsx logic: when search is active, sections with zero matching
    entries are filtered out.
    """
    entries, categories, memberships, selected_filters, search_text = scenario

    visible_sections = compute_visible_sections(
        entries, categories, memberships, selected_filters, search_text,
    )

    effective_search = search_text.strip()[:256]
    is_search_active = len(effective_search) > 0

    if is_search_active:
        # When search is active, no rendered section should have zero entries
        for section in visible_sections:
            assert len(section.entries) > 0, (
                f"Section '{section.name}' (id={section.category_id}) has zero entries "
                f"but is still rendered while search is active.\n"
                f"  Search: '{search_text}' (effective: '{effective_search}')"
            )
