---
name: Monocle SQLite and Python Sidecar
overview: "Create the Monocle project foundation: a SQLite schema for auth/libraries/games, and a Python sidecar that discovers and successfully runs GOG Galaxy community plugins via the JSON-RPC-over-stdio protocol."
todos: []
isProject: false
---

# Monocle: SQLite Schema and Python Sidecar Boilerplate

## 1. SQLite Schema

Create `backend/schema.sql` with tables aligned to Monocle's data model:

### Core Tables

| Table               | Purpose                                                                                 |
| ------------------- | --------------------------------------------------------------------------------------- |
| `platforms`         | Supported platforms (steam, epic, gog, etc.) - maps to GOG PLATFORM_IDs                 |
| `linked_accounts`   | Auth tokens, user IDs, usernames per platform; encrypted credentials JSON               |
| `games`             | Normalized game catalog (igdb_id as master ID, title, metadata)                         |
| `game_external_ids` | Maps platform-specific IDs (Steam appid, Epic catalogItemId, GOG slug) to games.igdb_id |
| `library_games`     | User's owned games: (account_id, game_id, platform_id, installed_path, last_synced)     |
| `plugins`           | Discovered GOG plugins: path, platform, manifest data, enabled flag                     |

### Key Design Decisions

- **games.igdb_id**: Master ID from IGDB for deduplication; nullable for games not yet normalized
- **game_external_ids**: (platform_id, external_id) -> igdb_id for cross-store mapping
- **library_games.installed_path**: Populated from Steam libraryfolders.vdf / ACF manifests
- **linked_accounts.credentials**: Encrypted JSON blob for OAuth tokens, exchange_code, etc.

### Schema Layout

```mermaid
erDiagram
    platforms ||--o{ linked_accounts : has
    platforms ||--o{ library_games : has
    games ||--o{ game_external_ids : "external refs"
    games ||--o{ library_games : "in"
    linked_accounts ||--o{ library_games : owns
    plugins }o--|| platforms : "implements"
```

---

## 2. Python Sidecar Boilerplate

### Project Structure

```
backend/
├── schema.sql
├── requirements.txt
├── pyproject.toml
├── monocle/
│   ├── __init__.py
│   ├── main.py           # Entry point, JSON-RPC server for Electron
│   ├── db.py             # SQLite connection, schema init
│   ├── plugin_host.py    # Spawns and talks to GOG plugins
│   └── discovery.py      # Discovers plugins from GOG + Monocle paths
└── scripts/
    └── init_db.py        # Run schema, verify tables
```

### Plugin Host (`plugin_host.py`)

The GOG Galaxy protocol (JSON-RPC over stdin/stdout):

1. **Spawn**: `subprocess.Popen([sys.executable, script_path, handshake_token], stdin=PIPE, stdout=PIPE, stderr=PIPE)`
2. **Handshake sequence** (we act as "client", plugin as "server"):
   - Send JSON-RPC request `get_capabilities` (no params)
   - Plugin responds with `{ platform_name, features, token }` (token must match)
   - Send `initialize_cache` with `{ data: {} }` (empty cache for first run)
   - Plugin calls `handshake_complete` internally and starts `tick` loop
3. **Subsequent calls**: `init_authentication`, `import_owned_games`, etc. as needed

**Implementation approach**:

- Use `asyncio.create_subprocess_exec` with `stdin=asyncio.subprocess.PIPE`, `stdout=asyncio.subprocess.PIPE`
- Implement a simple JSON-RPC client: send `{"jsonrpc":"2.0","id":1,"method":"get_capabilities","params":[]}\n` (newline-delimited)
- Parse responses line-by-line (GOG protocol uses newline-delimited JSON)

Reference: [galaxy.api.jsonrpc.Connection](https://github.com/gogcom/galaxy-integrations-python-api/blob/master/src/galaxy/api/jsonrpc.py) and plugin stdin/stdout reader.

### Plugin Discovery (`discovery.py`)

- **GOG default path** (Windows): `%localappdata%\GOG.com\Galaxy\plugins\installed`
- **Monocle custom path** (configurable): e.g. `{app_data}/Monocle/plugins`
- For each subdirectory: look for `manifest.json` with `platform`, `script`, `guid`
- Validate script exists; add to `plugins` table on first discovery

### Dependencies

```
galaxy-integrations-python-api>=0.69
```

We use the official package so plugins that `import galaxy.api.plugin` resolve correctly when run from our process. The sidecar does **not** import plugin code directly; it spawns the plugin as a subprocess (same as GOG Galaxy). The plugin's `sys.argv` must include the handshake token as the second argument.

### Entry Point (`main.py`)

- Parse CLI args (e.g. `--db path/to/monocle.db`)
- Initialize SQLite via `db.py`
- Expose a simple API (REST or stdio JSON-RPC) for Electron to:
  - `discover_plugins` -> scan paths, update DB
  - `run_plugin(platform_id)` -> spawn plugin, perform handshake, return capabilities
  - Future: `authenticate`, `sync_library`, etc.

For the boilerplate, focus on: **discover plugins** and **run one plugin through handshake successfully**.

---

## 3. Verification

- Run `init_db.py` to create schema
- Copy a minimal GOG community plugin (e.g. [galaxy-integration-test](https://github.com/FriendsOfGalaxy/galaxy-integration-test) or Steam plugin) into `%localappdata%\GOG.com\Galaxy\plugins\installed\<platform>\`
- Execute `run_plugin(steam)` (or test platform) and confirm:
  - Process spawns
  - `get_capabilities` returns platform_name and features
  - `initialize_cache` completes without error
  - Plugin stays running (tick loop)

---

## 4. Files to Create

| File                         | Content                                                       |
| ---------------------------- | ------------------------------------------------------------- |
| `backend/schema.sql`         | Full DDL for all tables                                       |
| `backend/requirements.txt`   | galaxy-integrations-python-api, aiosqlite (or sqlite3 stdlib) |
| `backend/monocle/db.py`      | init_db(), get_connection()                                   |
| `backend/monocle/discovery.py` | discover_plugins(), paths from env/config                   |
| `backend/monocle/plugin_host.py` | spawn_plugin(), handshake(), JSON-RPC over stdio           |
| `backend/monocle/main.py`    | CLI entry, discovery + run_plugin demo                         |
| `backend/scripts/init_db.py` | Run schema against provided DB path                           |

---

## 5. Handshake Protocol Details

From GOG plugin `plugin.py` and `jsonrpc.py`:

- **Request format**: One JSON-RPC 2.0 object per line, UTF-8, newline-delimited
- **Plugin expects** (from "client"): `{"jsonrpc":"2.0","id":<int>,"method":"get_capabilities","params":[]}`
- **Plugin responds**: `{"jsonrpc":"2.0","id":<int>,"result":{...}}`
- **Handshake token**: Passed as `sys.argv[1]`; plugin returns it in `get_capabilities.result.token` for validation
- **initialize_cache**: `{"jsonrpc":"2.0","id":2,"method":"initialize_cache","params":[{"data":{}}]}`

We must **not** use `galaxy-integrations-python-api` to run the plugin; we spawn the plugin process. The API is used by the plugin itself. Our sidecar only implements the "client" side of the protocol to talk to the plugin subprocess.

---

## 6. Frontend Design Theme

**Dark Walnut and Brushed Steel**

- **Primary (Walnut)**: Deep browns (#3D2B1F, #5C4033, #8B6914 for accents)
- **Secondary (Brushed Steel)**: Cool grays with subtle metallic texture (#4A4A4A, #6B6B6B, #2D2D2D)
- **Background**: Dark walnut tones; brushed steel for cards, panels, and primary controls
- **Text**: Off-white/cream (#F5F0E6) on dark; charcoal on light steel
- **Accents**: Warm brass/gold highlights (#C9A227) for interactive elements, links, active states
- **Typography**: Clean sans-serif; consider a slightly industrial or refined pairing
