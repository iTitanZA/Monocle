"""HTTP API for Electron to communicate with the Python sidecar."""

import logging
import subprocess
import sys
from pathlib import Path

import requests
from pydantic import BaseModel

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from monocle.db import get_connection, init_db
from monocle.discovery import discover_plugins
from monocle.igdb import external_games as igdb_external_games
from monocle.igdb import games as igdb_games
from monocle.plugin_host import run_plugin
from monocle.steam_vdf import get_installed_games

logger = logging.getLogger(__name__)

app = FastAPI(title="Monocle API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
)


def get_db_path() -> str:
    import os
    localappdata = os.environ.get("LOCALAPPDATA", os.environ.get("APPDATA", ""))
    if localappdata:
        base = Path(localappdata) / "Monocle"
    else:
        base = Path.home() / ".monocle"
    base.mkdir(parents=True, exist_ok=True)
    return str(base / "monocle.db")


@app.on_event("startup")
async def startup():
    db_path = get_db_path()
    init_db(db_path)
    app.state.db_path = db_path


@app.get("/plugins")
async def list_plugins():
    """List discovered GOG Galaxy plugins."""
    plugins = list(discover_plugins())
    return [
        {
            "platform": p.platform,
            "guid": p.guid,
            "name": p.name,
            "version": p.version,
            "script": p.script,
        }
        for p in plugins
    ]


@app.post("/plugins/{platform}/run")
async def run_platform_plugin(platform: str):
    """Spawn and handshake with a plugin for the given platform."""
    try:
        caps, host = await run_plugin(platform)
        await host.terminate()
        return {
            "platform": caps.platform_name,
            "features": caps.features,
            "status": "handshake_ok",
        }
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.exception("Plugin run failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


def _open_uri(uri: str) -> None:
    if sys.platform == "win32":
        subprocess.run(["start", "", uri], shell=True, check=False)
    elif sys.platform == "darwin":
        subprocess.run(["open", uri], check=False)
    else:
        subprocess.run(["xdg-open", uri], check=False)


def _uri_for_platform(platform: str, game_id: str, action: str) -> str:
    p = platform.lower()
    if p == "steam":
        return f"steam://{action}/{game_id}"
    if p == "epic":
        return f"com.epicgames.launcher://apps/{game_id}?action={action}"
    if p == "gog":
        return f"goggalaxy://openGameView/{game_id}"
    raise HTTPException(status_code=400, detail=f"Unknown platform: {platform}")


@app.post("/launch/{platform}/{game_id}")
async def launch_game(platform: str, game_id: str):
    action = "run" if platform.lower() == "steam" else "launch"
    uri = _uri_for_platform(platform, game_id, action)
    _open_uri(uri)
    return {"ok": True}


@app.post("/install/{platform}/{game_id}")
async def install_game(platform: str, game_id: str):
    uri = _uri_for_platform(platform, game_id, "install")
    _open_uri(uri)
    return {"ok": True}


class LinkAccountRequest(BaseModel):
    platform_id: str
    user_id: str
    username: str = ""
    credentials: str | None = None


@app.post("/accounts/link")
async def link_account(data: LinkAccountRequest):
    platform_id = data.platform_id
    user_id = data.user_id
    username = data.username
    if not platform_id or not user_id:
        raise HTTPException(status_code=400, detail="platform_id and user_id required")
    creds_blob = data.credentials.encode("utf-8") if data.credentials else None
    conn = get_connection(app.state.db_path)
    try:
        conn.execute(
            """
            INSERT INTO linked_accounts (platform_id, user_id, username, credentials, linked_at)
            VALUES (?, ?, ?, ?, datetime('now'))
            ON CONFLICT(platform_id, user_id) DO UPDATE SET
                username = excluded.username,
                credentials = COALESCE(excluded.credentials, credentials),
                linked_at = datetime('now')
            """,
            (platform_id, user_id, username, creds_blob),
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.get("/sync/status")
async def sync_status():
    """Return last sync times per platform."""
    conn = get_connection(app.state.db_path)
    try:
        rows = conn.execute(
            """
            SELECT platform_id, MAX(last_synced_at) as last_synced
            FROM library_games
            GROUP BY platform_id
            """
        ).fetchall()
        return {r[0]: r[1] for r in rows}
    except Exception:
        return {}
    finally:
        conn.close()


@app.get("/accounts/linked")
async def list_linked_accounts():
    conn = get_connection(app.state.db_path)
    try:
        rows = conn.execute(
            "SELECT platform_id, user_id, username FROM linked_accounts"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.post("/sync/{platform}")
async def sync_platform(platform: str):
    """Sync library for a platform (Steam: VDF local installs)."""
    conn = get_connection(app.state.db_path)
    try:
        account = conn.execute(
            "SELECT id FROM linked_accounts WHERE platform_id = ? LIMIT 1",
            (platform.lower(),),
        ).fetchone()
        if not account:
            raise HTTPException(status_code=400, detail=f"No linked account for {platform}")
        account_id = account[0]

        if platform.lower() == "steam":
            count = 0
            for game in get_installed_games():
                row = conn.execute(
                    "SELECT game_id FROM game_external_ids WHERE platform_id = 'steam' AND external_id = ?",
                    (game.appid,),
                ).fetchone()
                if row:
                    game_id = row[0]
                else:
                    conn.execute(
                        "INSERT INTO games (title, updated_at) VALUES (?, datetime('now'))",
                        (game.name or f"App {game.appid}",),
                    )
                    game_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                    conn.execute(
                        "INSERT INTO game_external_ids (game_id, platform_id, external_id) VALUES (?, 'steam', ?)",
                        (game_id, game.appid),
                    )
                install_path = str(Path(game.library_path) / "steamapps" / "common" / game.installdir) if game.installdir else ""
                conn.execute(
                    """
                    INSERT INTO library_games (account_id, game_id, platform_id, platform_game_id, installed_path, last_synced_at)
                    VALUES (?, ?, 'steam', ?, ?, datetime('now'))
                    ON CONFLICT(account_id, platform_id, platform_game_id) DO UPDATE SET
                        installed_path = excluded.installed_path,
                        last_synced_at = datetime('now')
                    """,
                    (account_id, game_id, game.appid, install_path),
                )
                count += 1
            conn.commit()
            return {"synced": count}
        raise HTTPException(status_code=400, detail=f"Sync not implemented for {platform}")


@app.post("/normalize/igdb")
async def normalize_with_igdb():
    """Enrich games with IGDB data (requires TWITCH_CLIENT_ID, TWITCH_CLIENT_SECRET)."""
    conn = get_connection(app.state.db_path)
    try:
        rows = conn.execute(
            """
            SELECT gei.external_id, gei.platform_id, g.id as game_id
            FROM game_external_ids gei
            JOIN games g ON g.id = gei.game_id
            WHERE g.igdb_id IS NULL
            """
        ).fetchall()
        by_platform = {}
        for r in rows:
            pid = r[1]
            if pid not in by_platform:
                by_platform[pid] = []
            by_platform[pid].append((r[0], r[2]))

        updated = 0
        for platform, items in by_platform.items():
            try:
                ext_ids = [x[0] for x in items]
                mapping = igdb_external_games(platform, ext_ids)
                if not mapping:
                    continue
                igdb_ids = list(set(mapping.values()))
                meta = igdb_games(igdb_ids)
                meta_by_igdb = {m["id"]: m for m in meta}
                for ext_id, game_id in items:
                    igdb_id = mapping.get(ext_id)
                    if not igdb_id:
                        continue
                    m = meta_by_igdb.get(igdb_id, {})
                    title = m.get("name")
                    release = m.get("first_release_date")
                    if release:
                        from datetime import datetime
                        release = datetime.fromtimestamp(release).strftime("%Y-%m-%d")
                    conn.execute(
                        "UPDATE games SET igdb_id = ?, title = COALESCE(?, title), release_date = COALESCE(?, release_date), updated_at = datetime('now') WHERE id = ?",
                        (igdb_id, title, release, game_id),
                    )
                    updated += 1
            except Exception as e:
                logger.warning("IGDB normalize for %s failed: %s", platform, e)
        conn.commit()
        return {"updated": updated}
    finally:
        conn.close()
    finally:
        conn.close()


CHEAPSHARK_BASE = "https://www.cheapshark.com/api/1.0"
STORE_IDS = {"steam": "1", "gog": "7", "epic": "25"}


@app.get("/marketplace/deals")
async def get_deals(store_ids: str | None = None):
    """Fetch CheapShark deals. Filter by store_ids (comma-separated) for linked stores."""
    url = f"{CHEAPSHARK_BASE}/deals?pageSize=60"
    r = requests.get(url, timeout=15)
    r.raise_for_status()
    deals = r.json()
    if store_ids:
        allowed = set(s.strip() for s in store_ids.split(",") if s.strip())
        if allowed:
            deals = [d for d in deals if str(d.get("storeID", "")) in allowed]
    return deals


@app.get("/marketplace/stores")
async def get_stores():
    """Fetch CheapShark store list."""
    r = requests.get(f"{CHEAPSHARK_BASE}/stores", timeout=15)
    r.raise_for_status()
    return r.json()


@app.get("/library")
async def get_library():
    """Return user's library games from DB."""
    conn = get_connection(app.state.db_path)
    try:
        rows = conn.execute(
            """
            SELECT lg.id, lg.platform_id, lg.platform_game_id, lg.installed_path, g.title
            FROM library_games lg
            JOIN games g ON g.id = lg.game_id
            ORDER BY g.title
            """
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
    finally:
        conn.close()


def run_server(host: str = "127.0.0.1", port: int = 38473):
    uvicorn.run(app, host=host, port=port)
