-- Monocle: Game Library Aggregator Schema
-- SQLite 3.x

-- Platforms (Steam, Epic, GOG, etc.) - maps to GOG PLATFORM_IDs
CREATE TABLE IF NOT EXISTS platforms (
    id INTEGER PRIMARY KEY,
    platform_id TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Seed known platforms
INSERT OR IGNORE INTO platforms (platform_id, display_name) VALUES
    ('steam', 'Steam'),
    ('epic', 'Epic Games Store'),
    ('gog', 'GOG Galaxy'),
    ('origin', 'Origin'),
    ('uplay', 'Ubisoft Connect'),
    ('test', 'Test Platform'),
    ('offline', 'Offline');

-- Discovered GOG Galaxy community plugins
CREATE TABLE IF NOT EXISTS plugins (
    id INTEGER PRIMARY KEY,
    platform_id TEXT NOT NULL REFERENCES platforms(platform_id),
    path TEXT NOT NULL UNIQUE,
    guid TEXT NOT NULL,
    name TEXT,
    version TEXT,
    script TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    manifest_json TEXT,
    discovered_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (platform_id) REFERENCES platforms(platform_id)
);

-- Linked accounts (auth tokens, user IDs, credentials per platform)
CREATE TABLE IF NOT EXISTS linked_accounts (
    id INTEGER PRIMARY KEY,
    platform_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    username TEXT,
    credentials BLOB,
    linked_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_synced_at TEXT,
    UNIQUE(platform_id, user_id),
    FOREIGN KEY (platform_id) REFERENCES platforms(platform_id)
);

-- Normalized game catalog (IGDB as master ID)
CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY,
    igdb_id INTEGER UNIQUE,
    title TEXT NOT NULL,
    release_date TEXT,
    metadata_json TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Maps platform-specific IDs to games.igdb_id (or games.id if no igdb_id)
CREATE TABLE IF NOT EXISTS game_external_ids (
    id INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES games(id),
    platform_id TEXT NOT NULL,
    external_id TEXT NOT NULL,
    UNIQUE(platform_id, external_id),
    FOREIGN KEY (platform_id) REFERENCES platforms(platform_id)
);

CREATE INDEX IF NOT EXISTS idx_game_external_ids_lookup
    ON game_external_ids(platform_id, external_id);

-- User's owned/installed games
CREATE TABLE IF NOT EXISTS library_games (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES linked_accounts(id),
    game_id INTEGER NOT NULL REFERENCES games(id),
    platform_id TEXT NOT NULL,
    platform_game_id TEXT NOT NULL,
    installed_path TEXT,
    last_synced_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (platform_id) REFERENCES platforms(platform_id),
    UNIQUE(account_id, platform_id, platform_game_id)
);

CREATE INDEX IF NOT EXISTS idx_library_games_account ON library_games(account_id);
CREATE INDEX IF NOT EXISTS idx_library_games_game ON library_games(game_id);

-- ---- Offline Games --------------------------------------------------------

-- User-configured root folders to scan for offline games
CREATE TABLE IF NOT EXISTS offline_folders (
    id       INTEGER PRIMARY KEY,
    path     TEXT NOT NULL UNIQUE,
    added_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Discovered offline games (one row per direct subfolder of a scan root)
CREATE TABLE IF NOT EXISTS offline_games (
    id         INTEGER PRIMARY KEY,
    folder_id  INTEGER NOT NULL REFERENCES offline_folders(id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    path       TEXT NOT NULL UNIQUE,
    has_capsule INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_offline_games_folder ON offline_games(folder_id);


-- ---- Install Folders ------------------------------------------------------

-- User-configured root folders containing game installation media
CREATE TABLE IF NOT EXISTS install_folders (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    path     TEXT NOT NULL,
    path_key TEXT NOT NULL UNIQUE,
    added_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Discovered install entries (one row per direct subfolder of an install folder)
CREATE TABLE IF NOT EXISTS install_entries (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    folder_id  INTEGER NOT NULL REFERENCES install_folders(id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    path       TEXT NOT NULL,
    path_key   TEXT NOT NULL UNIQUE,
    icon_file  TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_install_entries_folder ON install_entries(folder_id);


-- ---- Categories -----------------------------------------------------------

-- Category definitions
CREATE TABLE IF NOT EXISTS categories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    name_key    TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Category membership: maps a category to a game via natural key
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


-- ---- Marketplace Sites ----------------------------------------------------

-- Site registry: pluggable marketplace site configurations
CREATE TABLE IF NOT EXISTS marketplace_sites (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id             TEXT NOT NULL UNIQUE CHECK(length(site_id) BETWEEN 1 AND 64),
    display_name        TEXT NOT NULL CHECK(length(display_name) BETWEEN 1 AND 128),
    base_url            TEXT NOT NULL CHECK(length(base_url) BETWEEN 1 AND 2048),
    listing_start_url   TEXT NOT NULL CHECK(length(listing_start_url) BETWEEN 1 AND 2048),
    pagination_pattern  TEXT NOT NULL CHECK(length(pagination_pattern) BETWEEN 1 AND 2048),
    active              INTEGER NOT NULL DEFAULT 1,
    last_synced_at      TEXT,
    newest_slug         TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Seed FitGirl as the default marketplace site
INSERT OR IGNORE INTO marketplace_sites
    (site_id, display_name, base_url, listing_start_url, pagination_pattern, active)
VALUES
    ('fitgirl', 'FitGirl', 'https://fitgirl-repacks.site',
     'https://fitgirl-repacks.site/?ref=cybrhome',
     'https://fitgirl-repacks.site/page/{page}/', 1);

-- Cached game listings from marketplace sites
CREATE TABLE IF NOT EXISTS site_cache (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id         TEXT NOT NULL REFERENCES marketplace_sites(site_id) ON DELETE CASCADE,
    title           TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 512),
    thumbnail_url   TEXT CHECK(length(thumbnail_url) <= 2048),
    source_url      TEXT NOT NULL CHECK(length(source_url) BETWEEN 1 AND 2048),
    slug            TEXT NOT NULL,
    cached_at       TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(site_id, slug)
);

CREATE INDEX IF NOT EXISTS idx_site_cache_site_date
    ON site_cache(site_id, cached_at DESC);

CREATE INDEX IF NOT EXISTS idx_site_cache_slug
    ON site_cache(site_id, slug);
