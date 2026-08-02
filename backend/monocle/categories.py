"""Game categories: user-created named groups spanning all game sources."""

import re
import sqlite3


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class CategoryConflict(Exception):
    """Raised when a category operation conflicts with an existing category.

    Attributes:
        existing_name: The name of the existing category that caused the conflict.
    """

    def __init__(self, existing_name: str) -> None:
        self.existing_name = existing_name
        super().__init__(f"A category with this name already exists: {existing_name}")


class CategoryNotFound(Exception):
    """Raised when a category_id does not match any existing category.

    Attributes:
        category_id: The requested category identifier that was not found.
    """

    def __init__(self, category_id: int) -> None:
        self.category_id = category_id
        super().__init__(f"Category not found: {category_id}")


class CategoryLimitReached(Exception):
    """Raised when the maximum number of categories (256) has been reached."""

    def __init__(self) -> None:
        super().__init__("Maximum number of categories (256) reached")

# ---------------------------------------------------------------------------
# Name normalization
# ---------------------------------------------------------------------------

_WHITESPACE_RE = re.compile(r"[\s\v]+")  # space, tab, LF, CR, FF, VT


def normalize_category_name(raw: str) -> str:
    """Strip leading/trailing whitespace and collapse internal runs to a single space.

    Whitespace includes space, horizontal tab, line feed, carriage return,
    form feed, and vertical tab.
    """
    stripped = raw.strip()
    collapsed = _WHITESPACE_RE.sub(" ", stripped)
    return collapsed


def category_key(name: str) -> str:
    """Derive the case-insensitive comparison key for a category name."""
    return name.casefold()


# ---------------------------------------------------------------------------
# Table initialization
# ---------------------------------------------------------------------------


def init_tables(conn: sqlite3.Connection) -> None:
    """Create categories and category_memberships tables if they do not exist.

    This mirrors the schema defined in backend/schema.sql and can be called
    independently (e.g. in tests) to ensure the tables are present.
    """
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS categories (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            name_key    TEXT NOT NULL UNIQUE,
            created_at  TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS category_memberships (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            category_id   INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
            game_source   TEXT NOT NULL CHECK (game_source IN ('launcher', 'offline', 'install')),
            source_key    TEXT NOT NULL,
            created_at    TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(category_id, game_source, source_key)
        );

        CREATE INDEX IF NOT EXISTS idx_category_memberships_category
            ON category_memberships(category_id);
        CREATE INDEX IF NOT EXISTS idx_category_memberships_game
            ON category_memberships(game_source, source_key);
    """)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_CATEGORIES = 256
MAX_NAME_LENGTH = 64


# ---------------------------------------------------------------------------
# CRUD operations
# ---------------------------------------------------------------------------


def create_category(conn: sqlite3.Connection, name: str) -> dict:
    """Create a new category with the given name.

    The name is normalized (stripped and whitespace-collapsed) before validation.

    Returns:
      A dict with 'id' and 'name' of the created category.

    Raises:
      ValueError: If the normalized name is empty or exceeds 64 characters.
      CategoryLimitReached: If 256 categories already exist.
      CategoryConflict: If a category with the same key already exists.
    """
    normalized = normalize_category_name(name)

    # Length validation
    if len(normalized) == 0:
        raise ValueError(
            "Category name must not be empty after normalization"
        )
    if len(normalized) > MAX_NAME_LENGTH:
        raise ValueError(
            f"Category name must not exceed {MAX_NAME_LENGTH} characters "
            f"(got {len(normalized)} after normalization)"
        )

    # Category limit check
    count = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    if count >= MAX_CATEGORIES:
        raise CategoryLimitReached()

    # Uniqueness check
    key = category_key(normalized)
    existing = conn.execute(
        "SELECT name FROM categories WHERE name_key = ?", (key,)
    ).fetchone()
    if existing is not None:
        raise CategoryConflict(existing[0])

    # Insert
    cursor = conn.execute(
        "INSERT INTO categories (name, name_key) VALUES (?, ?)",
        (normalized, key),
    )
    conn.commit()

    return {"id": cursor.lastrowid, "name": normalized}


def rename_category(conn: sqlite3.Connection, category_id: int, name: str) -> dict:
    """Rename an existing category.

    The new name is normalized (stripped and whitespace-collapsed) before
    validation. The category's name_key is updated to reflect the new name.
    A case-only rename (same key as self) is permitted.

    Returns:
      A dict with 'id' and 'name' of the renamed category.

    Raises:
      CategoryNotFound: If no category with the given id exists.
      ValueError: If the normalized name is empty or exceeds 64 characters.
      CategoryConflict: If another category already has the same key.
    """
    # Verify category exists
    existing_row = conn.execute(
        "SELECT id, name_key FROM categories WHERE id = ?", (category_id,)
    ).fetchone()
    if existing_row is None:
        raise CategoryNotFound(category_id)

    # Normalize and validate length
    normalized = normalize_category_name(name)
    if len(normalized) == 0:
        raise ValueError(
            "Category name must not be empty after normalization"
        )
    if len(normalized) > MAX_NAME_LENGTH:
        raise ValueError(
            f"Category name must not exceed {MAX_NAME_LENGTH} characters "
            f"(got {len(normalized)} after normalization)"
        )

    # Derive new key and check uniqueness against other categories
    new_key = category_key(normalized)
    conflict = conn.execute(
        "SELECT name FROM categories WHERE name_key = ? AND id != ?",
        (new_key, category_id),
    ).fetchone()
    if conflict is not None:
        raise CategoryConflict(conflict[0])

    # Update name and name_key
    conn.execute(
        "UPDATE categories SET name = ?, name_key = ? WHERE id = ?",
        (normalized, new_key, category_id),
    )
    conn.commit()

    return {"id": category_id, "name": normalized}


# ---------------------------------------------------------------------------
# Query operations
# ---------------------------------------------------------------------------


def list_categories(conn: sqlite3.Connection) -> list[dict]:
    """Return all categories with their membership counts, ordered by name case-insensitive.

    Each dict contains:
      - id: int
      - name: str
      - membership_count: int
    """
    cursor = conn.execute(
        """
        SELECT c.id, c.name, COUNT(cm.id) AS membership_count
        FROM categories c
        LEFT JOIN category_memberships cm ON cm.category_id = c.id
        GROUP BY c.id
        ORDER BY LOWER(c.name) ASC
        """
    )
    return [
        {"id": row[0], "name": row[1], "membership_count": row[2]}
        for row in cursor.fetchall()
    ]


def list_memberships(conn: sqlite3.Connection) -> list[dict]:
    """Return all category membership records.

    Results are ordered by category_id ASC, then source_key ASC
    (case-insensitive).

    Each dict contains:
      - category_id: int
      - game_source: str
      - source_key: str
    """
    cursor = conn.execute(
        """
        SELECT category_id, game_source, source_key
        FROM category_memberships
        ORDER BY category_id ASC, LOWER(source_key) ASC
        """
    )
    return [
        {"category_id": row[0], "game_source": row[1], "source_key": row[2]}
        for row in cursor.fetchall()
    ]


def delete_category(conn: sqlite3.Connection, category_id: int) -> dict:
    """Delete a category and all its memberships atomically.

    The ON DELETE CASCADE constraint on category_memberships ensures that
    deleting the category row also removes all associated membership records
    in a single atomic operation.

    Returns:
      A dict with 'id' (the deleted category's id) and 'deleted_memberships'
      (number of membership records that were removed).

    Raises:
      CategoryNotFound: If category_id does not match any existing category.
    """
    # Validate category exists
    row = conn.execute(
        "SELECT id FROM categories WHERE id = ?", (category_id,)
    ).fetchone()
    if row is None:
        raise CategoryNotFound(category_id)

    # Count memberships before delete
    membership_count = conn.execute(
        "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
        (category_id,),
    ).fetchone()[0]

    # Delete category record — CASCADE removes memberships atomically
    conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
    conn.commit()

    return {"id": category_id, "deleted_memberships": membership_count}


# ---------------------------------------------------------------------------
# Assignment operations
# ---------------------------------------------------------------------------

_VALID_GAME_SOURCES = ("launcher", "offline", "install")
MAX_CATEGORIES_PER_GAME = 32
MAX_GAMES_PER_CATEGORY = 10_000


def assign_game(
    conn: sqlite3.Connection, category_id: int, game_source: str, source_key: str
) -> dict:
    """Assign a game to a category.

    The assignment is idempotent: if the game is already assigned to the
    category, no duplicate record is created and no error is raised.

    Args:
        conn: SQLite database connection.
        category_id: The category to assign the game to.
        game_source: One of 'launcher', 'offline', or 'install'.
        source_key: The natural key identifying the game within its source.

    Returns:
        A dict with 'ok': True on success.

    Raises:
        CategoryNotFound: If category_id does not match any existing category.
        ValueError: If game_source is invalid, or source_key is empty/too long
                    after trimming, or a capacity limit is exceeded.
    """
    # 1. Validate category_id exists
    row = conn.execute(
        "SELECT id FROM categories WHERE id = ?", (category_id,)
    ).fetchone()
    if row is None:
        raise CategoryNotFound(category_id)

    # 2. Validate game_source
    if game_source not in _VALID_GAME_SOURCES:
        raise ValueError(
            f"Invalid game_source: {game_source!r}. "
            f"Must be one of {_VALID_GAME_SOURCES}"
        )

    # 3. Trim and validate source_key length
    trimmed_key = source_key.strip()
    if len(trimmed_key) == 0:
        raise ValueError(
            "source_key must not be empty after trimming whitespace"
        )
    if len(trimmed_key) > 1024:
        raise ValueError(
            f"source_key must not exceed 1024 characters (got {len(trimmed_key)} after trim)"
        )

    # 4. Check 32-categories-per-game limit
    cat_count = conn.execute(
        """
        SELECT COUNT(DISTINCT category_id)
        FROM category_memberships
        WHERE game_source = ? AND source_key = ?
        """,
        (game_source, trimmed_key),
    ).fetchone()[0]
    if cat_count >= MAX_CATEGORIES_PER_GAME:
        # Only enforce if this game isn't already in this category
        already_assigned = conn.execute(
            """
            SELECT 1 FROM category_memberships
            WHERE category_id = ? AND game_source = ? AND source_key = ?
            """,
            (category_id, game_source, trimmed_key),
        ).fetchone()
        if already_assigned is None:
            raise ValueError(
                f"A game may belong to at most {MAX_CATEGORIES_PER_GAME} categories"
            )

    # 5. Check 10,000-games-per-category limit
    game_count = conn.execute(
        "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
        (category_id,),
    ).fetchone()[0]
    if game_count >= MAX_GAMES_PER_CATEGORY:
        # Only enforce if this game isn't already in this category
        already_assigned = conn.execute(
            """
            SELECT 1 FROM category_memberships
            WHERE category_id = ? AND game_source = ? AND source_key = ?
            """,
            (category_id, game_source, trimmed_key),
        ).fetchone()
        if already_assigned is None:
            raise ValueError(
                f"A category may hold at most {MAX_GAMES_PER_CATEGORY} games"
            )

    # 6. INSERT OR IGNORE for idempotent assignment
    conn.execute(
        """
        INSERT OR IGNORE INTO category_memberships (category_id, game_source, source_key)
        VALUES (?, ?, ?)
        """,
        (category_id, game_source, trimmed_key),
    )
    conn.commit()

    return {"ok": True}


def unassign_game(
    conn: sqlite3.Connection, category_id: int, game_source: str, source_key: str
) -> dict:
    """Remove a game from a category.

    Deletes the category membership record associating the given category with
    the game identified by game_source and source_key. If no such membership
    exists, the operation succeeds but reports that the membership was not found.

    Args:
        conn: SQLite database connection.
        category_id: The category to remove the game from.
        game_source: One of 'launcher', 'offline', or 'install'.
        source_key: The natural key identifying the game within its source.

    Returns:
        A dict with 'ok': True and 'message': 'removed' if a membership was
        deleted, or 'ok': True and 'message': 'not_found' if no membership
        existed for that category/game pair.

    Raises:
        CategoryNotFound: If category_id does not match any existing category.
        ValueError: If game_source is invalid or source_key is empty/too long.
    """
    # 1. Validate category_id exists
    row = conn.execute(
        "SELECT id FROM categories WHERE id = ?", (category_id,)
    ).fetchone()
    if row is None:
        raise CategoryNotFound(category_id)

    # 2. Validate game_source
    if game_source not in _VALID_GAME_SOURCES:
        raise ValueError(
            f"Invalid game_source: {game_source!r}. "
            f"Must be one of {_VALID_GAME_SOURCES}"
        )

    # 3. Trim and validate source_key length
    trimmed_key = source_key.strip()
    if len(trimmed_key) == 0:
        raise ValueError(
            "source_key must not be empty after trimming whitespace"
        )
    if len(trimmed_key) > 1024:
        raise ValueError(
            f"source_key must not exceed 1024 characters (got {len(trimmed_key)} after trim)"
        )

    # 4. Delete membership if it exists
    cursor = conn.execute(
        "DELETE FROM category_memberships WHERE category_id = ? AND game_source = ? AND source_key = ?",
        (category_id, game_source, trimmed_key),
    )
    conn.commit()

    if cursor.rowcount > 0:
        return {"ok": True, "message": "removed"}
    else:
        return {"ok": True, "message": "not_found"}


def purge_orphans(
    conn: sqlite3.Connection, active_refs: set[tuple[str, str]]
) -> dict:
    """Delete category memberships whose game_ref is not in the active set.

    An orphaned membership is one whose (game_source, source_key) pair does not
    appear in the provided set of currently active games. This allows cleanup
    after rescans or syncs remove games from the library.

    Args:
        conn: SQLite database connection.
        active_refs: Set of (game_source, source_key) tuples representing games
            that currently exist in the library. If empty, all memberships are
            considered orphaned.

    Returns:
        A dict with 'purged' indicating the number of deleted membership records.
    """
    if not active_refs:
        # All memberships are orphaned — delete everything
        cursor = conn.execute("DELETE FROM category_memberships")
        conn.commit()
        return {"purged": cursor.rowcount}

    # Fetch all distinct (game_source, source_key) pairs from memberships
    all_membership_refs = conn.execute(
        "SELECT DISTINCT game_source, source_key FROM category_memberships"
    ).fetchall()

    # Compute which refs are orphaned (not in the active set)
    orphan_refs = [
        (gs, sk) for gs, sk in all_membership_refs if (gs, sk) not in active_refs
    ]

    if not orphan_refs:
        return {"purged": 0}

    # Delete all membership records for orphaned refs
    total_purged = 0
    for game_source, source_key in orphan_refs:
        cursor = conn.execute(
            "DELETE FROM category_memberships WHERE game_source = ? AND source_key = ?",
            (game_source, source_key),
        )
        total_purged += cursor.rowcount

    conn.commit()
    return {"purged": total_purged}
