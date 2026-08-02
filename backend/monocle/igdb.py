"""IGDB API client for game normalization (Twitch OAuth)."""

import logging
import os
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

IGDB_BASE = "https://api.igdb.com/v4"
TWITCH_TOKEN_URL = "https://id.twitch.tv/oauth2/token"

_token: str | None = None
_token_expires: float = 0


def _get_token() -> str:
    global _token, _token_expires
    if _token and time.time() < _token_expires - 60:
        return _token
    client_id = os.environ.get("TWITCH_CLIENT_ID", "")
    client_secret = os.environ.get("TWITCH_CLIENT_SECRET", "")
    if not client_id or not client_secret:
        raise ValueError("TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET required for IGDB")
    r = requests.post(
        TWITCH_TOKEN_URL,
        params={
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials",
        },
        timeout=10,
    )
    r.raise_for_status()
    data = r.json()
    _token = data["access_token"]
    _token_expires = time.time() + data.get("expires_in", 3600)
    return _token


def _req(endpoint: str, body: str) -> list[dict[str, Any]]:
    token = _get_token()
    client_id = os.environ.get("TWITCH_CLIENT_ID", "")
    r = requests.post(
        f"{IGDB_BASE}/{endpoint}",
        headers={
            "Client-ID": client_id,
            "Authorization": f"Bearer {token}",
            "Content-Type": "text/plain",
        },
        data=body,
        timeout=15,
    )
    r.raise_for_status()
    return r.json()


def external_games(platform: str, external_ids: list[str]) -> dict[str, int]:
    """Map platform external IDs to IGDB game IDs. Platform: steam, gog, epic."""
    if not external_ids:
        return {}
    platform_map = {"steam": 1, "gog": 6, "epic": 26}
    pid = platform_map.get(platform.lower())
    if not pid:
        return {}
    ids_str = ",".join(str(x) for x in external_ids)
    body = f'where platform = {pid} & external_id = ({ids_str}); fields game, external_id;'
    results = _req("external_games", body)
    out = {}
    for row in results:
        ext_id = str(row.get("external_id", ""))
        igdb_id = row.get("game")
        if ext_id and igdb_id:
            out[ext_id] = igdb_id
    return out


def games(igdb_ids: list[int]) -> list[dict[str, Any]]:
    """Fetch game metadata by IGDB IDs."""
    if not igdb_ids:
        return []
    ids_str = ",".join(str(x) for x in igdb_ids)
    body = f"where id = ({ids_str}); fields id,name,first_release_date,cover;"
    return _req("games", body)


# --- Helpers for install-folder artwork resolution -----------------------

# IGDB image size templates ordered by nominal width (ascending).
_COVER_SIZES = [
    ("t_cover_big", 264),
    ("t_720p", 1280),
    ("t_1080p", 1920),
]


def post_raw(endpoint: str, body: str, timeout: int = 15) -> requests.Response:
    """Authenticated POST that returns the raw Response without
    raise_for_status, so callers can inspect 429."""
    token = _get_token()
    client_id = os.environ.get("TWITCH_CLIENT_ID", "")
    r = requests.post(
        f"{IGDB_BASE}/{endpoint}",
        headers={
            "Client-ID": client_id,
            "Authorization": f"Bearer {token}",
            "Content-Type": "text/plain",
        },
        data=body,
        timeout=timeout,
    )
    return r


def search_body(query: str, limit: int = 10) -> str:
    """Build an IGDB search body with escaped quotes and a default limit of 10."""
    escaped = query.replace('"', '\\"')
    return f'search "{escaped}"; fields id,name,cover; limit {limit};'


def covers_body(game_id: int) -> str:
    """Build an IGDB covers endpoint body for a given game ID."""
    return f"where game = {game_id}; fields image_id,width,height;"


def cover_url(image_id: str, width: int) -> str:
    """Return the IGDB image URL using the largest size template whose
    nominal width is at or below the cover's native width, floored at
    t_cover_big (264 px)."""
    chosen = _COVER_SIZES[0]  # floor: t_cover_big
    for size_name, nominal_width in _COVER_SIZES:
        if nominal_width <= width:
            chosen = (size_name, nominal_width)
        else:
            break
    return f"https://images.igdb.com/igdb/image/upload/{chosen[0]}/{image_id}.jpg"


def credentials_present() -> bool:
    """True when both TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET are
    present and non-whitespace in the environment."""
    client_id = os.environ.get("TWITCH_CLIENT_ID", "").strip()
    client_secret = os.environ.get("TWITCH_CLIENT_SECRET", "").strip()
    return bool(client_id and client_secret)
