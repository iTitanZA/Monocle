# Monocle Backend

Python sidecar for the Monocle game library aggregator. Handles SQLite storage and runs GOG Galaxy community plugins.

## Setup

```bash
pip install -e .
```

## Commands

```bash
# Initialize database
python -m monocle.main init-db

# List discovered GOG Galaxy plugins
python -m monocle.main discover

# Spawn and handshake with a plugin (requires Steam/Epic/GOG plugin installed)
python -m monocle.main run-plugin steam
```

## Plugin Paths

Plugins are discovered from:

- `%localappdata%\GOG.com\Galaxy\plugins\installed` (GOG Galaxy default)
- `%localappdata%\Monocle\plugins`

Copy a GOG Galaxy community integration (e.g. [galaxy-integration-steam](https://github.com/FriendsOfGalaxy/galaxy-integration-steam)) into one of these directories to use it.

## Database

Default path: `%localappdata%\Monocle\monocle.db`
