"""HTTP API for Electron to communicate with the Python sidecar."""

import asyncio
import dataclasses
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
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
from monocle.igdb import credentials_present as igdb_credentials_present
from monocle.plugin_host import run_plugin
from monocle.steam_vdf import get_installed_games
from monocle.epic import authenticate_legendary, sync_epic_games
import monocle.offline as offline_games_module
import monocle.install_folders as install_folders_module
import monocle.install_artwork as install_artwork_module
import monocle.categories as categories_module
import monocle.marketplace_sites as marketplace_sites_module
import monocle.site_cache as site_cache_module
import monocle.site_crawler as site_crawler_module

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


@app.get("/health")
async def health():
    """Liveness probe. Electron polls this before opening the window so the
    renderer never fires IPC calls at a sidecar that is still importing."""
    return {"ok": True, "db_path": getattr(app.state, "db_path", None)}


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
        if platform_id == "epic" and data.credentials:
            success = authenticate_legendary(data.credentials)
            if not success:
                raise HTTPException(status_code=400, detail="Legendary authentication failed")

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


@app.delete("/accounts/link/{platform}")
async def unlink_account(platform: str):
    """Unlink an account (remove credentials)."""
    conn = get_connection(app.state.db_path)
    try:
        conn.execute(
            "DELETE FROM linked_accounts WHERE platform_id = ?",
            (platform.lower(),),
        )
        # Also remove cached library games for this platform
        conn.execute(
            "DELETE FROM library_games WHERE platform_id = ?",
            (platform.lower(),),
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
    """Sync library for a platform (Steam: VDF local installs + Web API owned games)."""
    conn = get_connection(app.state.db_path)
    try:
        account = conn.execute(
            "SELECT id, user_id FROM linked_accounts WHERE platform_id = ? LIMIT 1",
            (platform.lower(),),
        ).fetchone()
        if not account:
            raise HTTPException(status_code=400, detail=f"No linked account for {platform}")
        account_id = account[0]
        user_id = account[1]  # steamid for Steam

        synced_ids = set()
        def _upsert_game(platform_id: str, external_id: str, name: str, install_path: str = "", thumbnail_url: str = ""):
            nonlocal count
            synced_ids.add(external_id)
            row = conn.execute(
                "SELECT game_id FROM game_external_ids WHERE platform_id = ? AND external_id = ?",
                (platform_id, external_id),
            ).fetchone()
            
            metadata = {}
            if thumbnail_url:
                metadata["thumbnail_url"] = thumbnail_url
            metadata_json = json.dumps(metadata) if metadata else None

            if row:
                game_id = row[0]
                # Update title or metadata if we have better info
                updates = []
                params = []
                if name and not name.startswith("App "):
                    updates.append("title = ?")
                    params.append(name)
                
                if thumbnail_url:
                    updates.append("metadata_json = ?")
                    params.append(metadata_json)
                
                if updates:
                    params.append(game_id)
                    conn.execute(
                        f"UPDATE games SET {', '.join(updates)}, updated_at = datetime('now') WHERE id = ?",
                        tuple(params),
                    )
            else:
                conn.execute(
                    "INSERT INTO games (title, metadata_json, updated_at) VALUES (?, ?, datetime('now'))",
                    (name or f"{platform_id.capitalize()} {external_id}", metadata_json),
                )
                game_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                conn.execute(
                    "INSERT INTO game_external_ids (game_id, platform_id, external_id) VALUES (?, ?, ?)",
                    (game_id, platform_id, external_id),
                )
            conn.execute(
                f"""
                INSERT INTO library_games (account_id, game_id, platform_id, platform_game_id, installed_path, last_synced_at)
                VALUES (?, ?, ?, ?, ?, datetime('now'))
                ON CONFLICT(account_id, platform_id, platform_game_id) DO UPDATE SET
                    installed_path = excluded.installed_path,
                    last_synced_at = datetime('now')
                """,
                (account_id, game_id, platform_id, external_id, install_path),
            )
            count += 1

        if platform.lower() == "steam":
            count = 0
            # Data structure to merge VDF and Web API results: appid -> {name, install_path, thumbnail_url}
            steam_sync_data = {}
            warnings: list[str] = []
            # The owned-games list is the only source that knows about games the
            # user has bought but not installed. If that leg does not succeed we
            # only have the local VDF scan, which is a strict subset -- treating
            # it as the full picture would delete every uninstalled game below.
            owned_ok = False

            # 1. Scan local VDF files for installed games
            for game in get_installed_games():
                install_path = str(Path(game.library_path) / "steamapps" / "common" / game.installdir) if game.installdir else ""
                steam_sync_data[game.appid] = {
                    "name": game.name,
                    "install_path": install_path,
                    "thumbnail_url": ""
                }

            # 2. Fetch owned games from Steam Web API
            steam_api_key = os.environ.get("STEAM_API_KEY", "")
            if not steam_api_key:
                warnings.append(
                    "STEAM_API_KEY is not set, so only locally installed games "
                    "could be synced. Games you own but have not installed will "
                    "not appear until the key is available to the backend."
                )
            elif not user_id:
                warnings.append(
                    "The linked Steam account has no SteamID stored. Unlink and "
                    "re-link Steam to sync owned games."
                )
            else:
                try:
                    resp = requests.get(
                        "https://api.steampowered.com/IPlayerService/GetOwnedGames/v0001/",
                        params={
                            "key": steam_api_key,
                            "steamid": user_id,
                            "format": "json",
                            "include_appinfo": "1",
                            "include_played_free_games": "1",
                        },
                        timeout=15,
                    )
                    resp.raise_for_status()
                    payload = resp.json().get("response", {})
                    api_games = payload.get("games", [])
                    if not api_games:
                        # Steam answers 200 with an empty body when "Game details"
                        # on the profile is not public.
                        warnings.append(
                            "Steam returned no owned games. Set your profile's "
                            "'Game details' privacy to Public, then sync again."
                        )
                    else:
                        owned_ok = True
                    for g in api_games:
                        appid = str(g["appid"])
                        thumb = f"https://cdn.akamai.steamstatic.com/steam/apps/{appid}/header.jpg"

                        if appid in steam_sync_data:
                            # Merge: update name and thumb, but KEEP install_path
                            steam_sync_data[appid].update({
                                "name": g.get("name", steam_sync_data[appid]["name"]),
                                "thumbnail_url": thumb
                            })
                        else:
                            # Add new owned game that isn't installed
                            steam_sync_data[appid] = {
                                "name": g.get("name", ""),
                                "install_path": "",
                                "thumbnail_url": thumb
                            }
                except Exception as e:
                    logger.warning("Steam Web API fetch failed: %s", e)
                    warnings.append(f"Steam Web API request failed: {e}")

            # 3. Perform unified upsert
            for appid, data in steam_sync_data.items():
                _upsert_game("steam", appid, data["name"], data["install_path"], thumbnail_url=data["thumbnail_url"])

            # 4. Cleanup: Remove games that are no longer in the account/filter.
            # Only safe when the owned-games list came back; otherwise synced_ids
            # holds installed games alone and this would purge the rest.
            if synced_ids and owned_ok:
                placeholders = ",".join(["?"] * len(synced_ids))
                conn.execute(
                    f"DELETE FROM library_games WHERE account_id = ? AND platform_id = ? AND platform_game_id NOT IN ({placeholders})",
                    (account_id, "steam", *synced_ids)
                )

            conn.commit()
            return {"synced": count, "warnings": warnings}

        elif platform.lower() == "epic":
            count = 0
            epic_games = sync_epic_games()
            for game in epic_games:
                _upsert_game("epic", game.app_name, game.display_name, game.install_location, thumbnail_url=game.thumbnail_url)
            
            # 3. Cleanup: Remove games that are no longer in the account/filter
            if synced_ids:
                placeholders = ",".join(["?"] * len(synced_ids))
                conn.execute(
                    f"DELETE FROM library_games WHERE account_id = ? AND platform_id = ? AND platform_game_id NOT IN ({placeholders})",
                    (account_id, "epic", *synced_ids)
                )

            conn.commit()
            return {"synced": len(epic_games), "warnings": []}

        raise HTTPException(status_code=400, detail=f"Sync not implemented for {platform}")
    finally:
        conn.close()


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


CHEAPSHARK_BASE = "https://www.cheapshark.com/api/1.0"
STORE_IDS = {"steam": "1", "gog": "7", "epic": "25"}

# CheapShark rejects requests with a missing or generic User-Agent (the default
# "python-requests/x.y" counts as generic) with a 400. Identify the client.
CHEAPSHARK_HEADERS = {
    "User-Agent": "Monocle/0.1.0 (+https://github.com/iTitanZA/Monocle) game-library-manager"
}


def _cheapshark_get(path: str, params: dict | None = None):
    """GET a CheapShark endpoint, translating failures into a readable error."""
    try:
        r = requests.get(
            f"{CHEAPSHARK_BASE}{path}",
            params=params or {},
            headers=CHEAPSHARK_HEADERS,
            timeout=15,
        )
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"CheapShark request failed: {e}")
    if not r.ok:
        detail = r.text[:300].strip() or f"HTTP {r.status_code}"
        raise HTTPException(status_code=502, detail=f"CheapShark returned {r.status_code}: {detail}")
    try:
        return r.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="CheapShark returned a non-JSON response")


@app.get("/marketplace/deals")
async def get_deals(
    store_ids: str | None = None,
    upperPrice: int | None = None,
    lowerPrice: int | None = None,
    savings: int | None = None,
    onSale: int | None = None,
    pageNumber: int = 0,
    title: str | None = None,
):
    """Fetch CheapShark deals with filters."""
    params = {"pageSize": "60", "pageNumber": str(pageNumber)}
    if store_ids:
        params["storeID"] = store_ids
    if title:
        params["title"] = title
    if upperPrice is not None:
        params["upperPrice"] = str(upperPrice)
    if lowerPrice is not None:
        params["lowerPrice"] = str(lowerPrice)
    if savings is not None:
        params["savings"] = str(savings)
    if onSale is not None:
        params["onSale"] = str(onSale)
    
    return _cheapshark_get("/deals", params)


@app.get("/marketplace/stores")
async def get_stores():
    """Fetch CheapShark store list."""
    return _cheapshark_get("/stores")


@app.get("/library")
async def get_library():
    """Return user's library games from DB."""
    conn = get_connection(app.state.db_path)
    try:
        rows = conn.execute(
            """
            SELECT lg.id, lg.platform_id, lg.platform_game_id, lg.installed_path, g.title, g.metadata_json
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


# ---------------------------------------------------------------------------
# Offline Games
# ---------------------------------------------------------------------------

class AddOfflineFolderRequest(BaseModel):
    path: str


class AddInstallFolderRequest(BaseModel):
    path: str


class FetchArtworkRequest(BaseModel):
    overwrite: bool = False


@app.get("/offline/folders")
async def get_offline_folders():
    """List all configured offline scan folders."""
    conn = get_connection(app.state.db_path)
    try:
        return offline_games_module.list_folders(conn)
    finally:
        conn.close()


@app.post("/offline/folders")
async def add_offline_folder(data: AddOfflineFolderRequest):
    """Add a folder to scan for offline games."""
    conn = get_connection(app.state.db_path)
    try:
        try:
            folder = offline_games_module.add_folder(conn, data.path)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return folder
    finally:
        conn.close()


@app.delete("/offline/folders/{folder_id}")
async def remove_offline_folder(folder_id: int):
    """Remove a configured offline scan folder and its discovered games."""
    conn = get_connection(app.state.db_path)
    try:
        removed = offline_games_module.remove_folder(conn, folder_id)
        if not removed:
            raise HTTPException(status_code=404, detail="Folder not found")
        return {"ok": True}
    finally:
        conn.close()


@app.post("/offline/scan")
async def scan_offline_games():
    """Rescan all configured offline folders and update the game list."""
    conn = get_connection(app.state.db_path)
    try:
        count = offline_games_module.scan_all(conn)
        return {"scanned": count}
    finally:
        conn.close()


@app.get("/offline/games")
async def get_offline_games():
    """Return the list of discovered offline games."""
    conn = get_connection(app.state.db_path)
    try:
        return offline_games_module.list_games(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Install Folders
# ---------------------------------------------------------------------------


@app.get("/install/folders")
async def get_install_folders():
    """List all configured install folders."""
    conn = get_connection(app.state.db_path)
    try:
        return install_folders_module.list_folders(conn)
    except sqlite3.Error:
        raise HTTPException(
            status_code=500,
            detail="Database configuration is unavailable",
        )
    finally:
        conn.close()


@app.post("/install/folders")
async def add_install_folder(data: AddInstallFolderRequest):
    """Add a folder to scan for installed games."""
    conn = get_connection(app.state.db_path)
    try:
        try:
            folder = install_folders_module.add_folder(conn, data.path)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return folder
    finally:
        conn.close()


@app.delete("/install/folders/{folder_id}")
async def remove_install_folder(folder_id: int):
    """Remove a configured install folder and its entries."""
    conn = get_connection(app.state.db_path)
    try:
        try:
            removed = install_folders_module.remove_folder(conn, folder_id)
        except sqlite3.Error:
            raise HTTPException(
                status_code=500,
                detail="Database configuration is unavailable",
            )
        if not removed:
            raise HTTPException(status_code=404, detail="Folder not found")
        return {"ok": True}
    finally:
        conn.close()


def _scan_in_thread(db_path: str):
    """Open a connection in the worker thread, scan, and close it.

    SQLite connections are bound to the thread that created them
    (check_same_thread), so the connection must be opened here rather than
    handed in from the event loop.
    """
    conn = get_connection(db_path)
    try:
        return install_folders_module.scan_all(conn)
    finally:
        conn.close()


@app.post("/install/scan")
async def scan_install_folders():
    """Rescan all configured install folders and update the entry list."""
    try:
        result = await asyncio.to_thread(_scan_in_thread, app.state.db_path)
    except install_folders_module.ScanInProgress:
        raise HTTPException(status_code=409, detail="A scan is already running")
    except sqlite3.Error:
        raise HTTPException(
            status_code=500,
            detail="Database configuration is unavailable",
        )
    return dataclasses.asdict(result)


@app.get("/install/entries")
async def get_install_entries():
    """Return the list of discovered install entries."""
    conn = get_connection(app.state.db_path)
    try:
        return install_folders_module.list_entries(conn)
    except sqlite3.Error:
        raise HTTPException(
            status_code=500,
            detail="Database configuration is unavailable",
        )
    finally:
        conn.close()


def _fetch_in_thread(db_path: str, overwrite: bool):
    """Open a connection in the worker thread, run the fetch, and close it."""
    conn = get_connection(db_path)
    try:
        return install_artwork_module.run_fetch(conn, overwrite)
    finally:
        conn.close()


@app.post("/install/artwork/fetch")
async def fetch_install_artwork(data: FetchArtworkRequest):
    """Run IGDB artwork resolution for install entries."""
    if not igdb_credentials_present():
        raise HTTPException(
            status_code=400,
            detail="TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET are required",
        )
    try:
        report = await asyncio.to_thread(
            _fetch_in_thread, app.state.db_path, data.overwrite
        )
    except install_artwork_module.FetchInProgress:
        raise HTTPException(
            status_code=409,
            detail="An artwork fetch run is already in progress",
        )
    except sqlite3.Error:
        raise HTTPException(
            status_code=500,
            detail="Database configuration is unavailable",
        )
    # Convert FetchReport dataclass to dict, including nested EntryOutcome items
    return dataclasses.asdict(report)


@app.get("/install/artwork/progress")
async def get_install_artwork_progress():
    """Return live progress of an ongoing artwork fetch run."""
    return install_artwork_module.progress()


@app.post("/install/{platform}/{game_id}")
async def install_game(platform: str, game_id: str):
    """Trigger a game install via platform-specific URI."""
    uri = _uri_for_platform(platform, game_id, "install")
    _open_uri(uri)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


class CreateCategoryRequest(BaseModel):
    name: str


class RenameCategoryRequest(BaseModel):
    name: str


class AssignGameRequest(BaseModel):
    game_source: str
    source_key: str


class CategoryResponse(BaseModel):
    id: int
    name: str
    membership_count: int = 0


class DeleteCategoryResponse(BaseModel):
    id: int
    deleted_memberships: int


class MembershipResponse(BaseModel):
    category_id: int
    game_source: str
    source_key: str


class PurgeResponse(BaseModel):
    purged: int


class PurgeRequest(BaseModel):
    active_refs: list[list[str]]  # list of [game_source, source_key] pairs


# ---------------------------------------------------------------------------
# Category endpoints
# ---------------------------------------------------------------------------

# NOTE: /categories/memberships and /categories/purge must be registered
# BEFORE /categories/{category_id} so FastAPI doesn't match "memberships"
# or "purge" as an {id} path parameter.


@app.get("/categories")
async def list_categories():
    """List all categories with membership counts."""
    conn = get_connection(app.state.db_path)
    try:
        rows = categories_module.list_categories(conn)
        return [CategoryResponse(**row) for row in rows]
    finally:
        conn.close()


@app.post("/categories", status_code=201)
async def create_category(data: CreateCategoryRequest):
    """Create a new category."""
    conn = get_connection(app.state.db_path)
    try:
        try:
            result = categories_module.create_category(conn, data.name)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except categories_module.CategoryLimitReached as e:
            raise HTTPException(status_code=400, detail=str(e))
        except categories_module.CategoryConflict as e:
            raise HTTPException(
                status_code=409,
                detail=f"A category with this name already exists: {e.existing_name}",
            )
        return CategoryResponse(**result)
    finally:
        conn.close()


@app.get("/categories/memberships")
async def list_memberships():
    """List all category membership records."""
    conn = get_connection(app.state.db_path)
    try:
        rows = categories_module.list_memberships(conn)
        return [MembershipResponse(**row) for row in rows]
    finally:
        conn.close()


@app.post("/categories/purge")
async def purge_orphaned_memberships(data: PurgeRequest):
    """Purge category memberships whose game_ref is not in the active set."""
    conn = get_connection(app.state.db_path)
    try:
        active_set = {(ref[0], ref[1]) for ref in data.active_refs}
        result = categories_module.purge_orphans(conn, active_set)
        return PurgeResponse(**result)
    finally:
        conn.close()


@app.put("/categories/{category_id}")
async def rename_category(category_id: int, data: RenameCategoryRequest):
    """Rename an existing category."""
    if category_id < 1:
        raise HTTPException(
            status_code=400, detail="Category identifier is not valid"
        )
    conn = get_connection(app.state.db_path)
    try:
        try:
            result = categories_module.rename_category(conn, category_id, data.name)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except categories_module.CategoryNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))
        except categories_module.CategoryConflict as e:
            raise HTTPException(
                status_code=409,
                detail=f"A category with this name already exists: {e.existing_name}",
            )
        # Fetch membership count for the response
        count = conn.execute(
            "SELECT COUNT(*) FROM category_memberships WHERE category_id = ?",
            (category_id,),
        ).fetchone()[0]
        return CategoryResponse(id=result["id"], name=result["name"], membership_count=count)
    finally:
        conn.close()


@app.delete("/categories/{category_id}")
async def delete_category(category_id: int):
    """Delete a category and all its memberships."""
    if category_id < 1:
        raise HTTPException(
            status_code=400, detail="Category identifier is not valid"
        )
    conn = get_connection(app.state.db_path)
    try:
        try:
            result = categories_module.delete_category(conn, category_id)
        except categories_module.CategoryNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Category {category_id} could not be deleted",
            )
        return DeleteCategoryResponse(**result)
    finally:
        conn.close()


@app.post("/categories/{category_id}/games")
async def assign_game_to_category(category_id: int, data: AssignGameRequest):
    """Assign a game to a category."""
    if category_id < 1:
        raise HTTPException(
            status_code=400, detail="Category identifier is not valid"
        )
    conn = get_connection(app.state.db_path)
    try:
        try:
            result = categories_module.assign_game(
                conn, category_id, data.game_source, data.source_key
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except categories_module.CategoryNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))
        return result
    finally:
        conn.close()


@app.delete("/categories/{category_id}/games")
async def unassign_game_from_category(category_id: int, data: AssignGameRequest):
    """Remove a game from a category."""
    if category_id < 1:
        raise HTTPException(
            status_code=400, detail="Category identifier is not valid"
        )
    conn = get_connection(app.state.db_path)
    try:
        try:
            result = categories_module.unassign_game(
                conn, category_id, data.game_source, data.source_key
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except categories_module.CategoryNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))
        return result
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Marketplace Sites
# ---------------------------------------------------------------------------


@app.get("/marketplace/sites")
async def list_marketplace_sites():
    """Return all active site configurations."""
    conn = get_connection(app.state.db_path)
    try:
        return marketplace_sites_module.list_sites(conn, active_only=True)
    finally:
        conn.close()


@app.get("/marketplace/sites/{site_id}")
async def get_marketplace_site(site_id: str):
    """Return a single site config or 404."""
    conn = get_connection(app.state.db_path)
    try:
        site = marketplace_sites_module.get_site(conn, site_id)
        if site is None:
            raise HTTPException(status_code=404, detail=f"Site '{site_id}' not found")
        return site
    finally:
        conn.close()


@app.get("/marketplace/sites/{site_id}/entries")
async def get_site_entries(site_id: str, page: int = 1, page_size: int = 20):
    """Return paginated cached entries for a site."""
    conn = get_connection(app.state.db_path)
    try:
        site = marketplace_sites_module.get_site(conn, site_id)
        if site is None:
            raise HTTPException(status_code=404, detail=f"Site '{site_id}' not found")
        return site_cache_module.get_entries(conn, site_id, page=page, page_size=page_size)
    finally:
        conn.close()


def _crawl_in_thread(db_path: str, site_id: str, full: bool = False) -> None:
    """Open a connection in the worker thread and run the crawl.

    SQLite connections are bound to the thread that created them,
    so the connection must be opened here rather than passed from the route.
    """
    conn = get_connection(db_path)
    try:
        if full:
            site_crawler_module.full_crawl(conn, site_id)
        else:
            site_crawler_module.incremental_crawl(conn, site_id)
    finally:
        conn.close()


@app.post("/marketplace/sites/{site_id}/crawl")
async def crawl_site(site_id: str):
    """Start an incremental crawl for the given site in a background thread."""
    conn = get_connection(app.state.db_path)
    try:
        site = marketplace_sites_module.get_site(conn, site_id)
        if site is None:
            raise HTTPException(status_code=404, detail=f"Site '{site_id}' not found")
    finally:
        conn.close()

    # Check if a crawl is already in progress
    if site_crawler_module._lock.locked():
        raise HTTPException(
            status_code=409, detail="A crawl is already in progress"
        )

    thread = threading.Thread(
        target=_crawl_in_thread,
        args=(app.state.db_path, site_id),
        daemon=True,
    )
    thread.start()
    return site_crawler_module.get_progress()


@app.post("/marketplace/sites/{site_id}/crawl/full")
async def full_crawl_site(site_id: str):
    """Clear cache and start a full crawl in a background thread."""
    conn = get_connection(app.state.db_path)
    try:
        site = marketplace_sites_module.get_site(conn, site_id)
        if site is None:
            raise HTTPException(status_code=404, detail=f"Site '{site_id}' not found")
    finally:
        conn.close()

    # Check if a crawl is already in progress
    if site_crawler_module._lock.locked():
        raise HTTPException(
            status_code=409, detail="A crawl is already in progress"
        )

    thread = threading.Thread(
        target=_crawl_in_thread,
        args=(app.state.db_path, site_id, True),
        daemon=True,
    )
    thread.start()
    return site_crawler_module.get_progress()


@app.get("/marketplace/sites/{site_id}/crawl/progress")
async def get_crawl_progress(site_id: str):
    """Return current crawl progress."""
    return site_crawler_module.get_progress()


def run_server(host: str = "127.0.0.1", port: int = 38473):
    uvicorn.run(app, host=host, port=port)
