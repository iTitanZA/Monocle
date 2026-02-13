# Monocle

Single Pane of Glass PC game library aggregator. Electron + React frontend, Python sidecar, GOG Galaxy community plugins.

## Requirements

- Node.js 18+
- Python 3.9+
- Steam (for Steam library sync)

## Setup

```bash
# Install root dependencies
npm install

# Install frontend
cd frontend && npm install && cd ..

# Install backend (Python)
cd backend && pip install -e . && cd ..
```

## Development

```bash
# Terminal 1: Start frontend dev server
npm run dev:frontend

# Terminal 2: Start Electron (after frontend is up)
npm run dev:electron
```

Or: `npm run dev` (runs both concurrently).

## Environment Variables

| Variable | Purpose |
|----------|---------|
| `STEAM_API_KEY` | Steam OpenID (get from steamcommunity.com/dev/apikey) |
| `EPIC_CLIENT_ID` | Epic OAuth (Epic Developer Portal) |
| `GOG_CLIENT_ID` | GOG OAuth |
| `TWITCH_CLIENT_ID` | IGDB API (Twitch Developer) |
| `TWITCH_CLIENT_SECRET` | IGDB API |

## Build

```bash
npm run build   # Build frontend
npm run package # Build frontend + electron-builder (Windows NSIS + portable)
```

On Windows, if package fails with symlink errors, run: `set CSC_IDENTITY_AUTO_DISCOVERY=false` before `npm run package`.

Output: `dist-electron/`. Packaged app requires Python on PATH to run the backend.

## Features

- **Library**: View games from linked stores, Play/Install via URI schemes
- **Settings**: Link Steam, Epic, GOG; Sync Steam library from local VDF
- **Marketplace**: CheapShark deals filtered by linked stores
- **IGDB**: Normalize games (set TWITCH_CLIENT_ID/SECRET)
