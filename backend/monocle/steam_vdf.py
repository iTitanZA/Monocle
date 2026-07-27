"""Parse Steam libraryfolders.vdf and appmanifest_*.acf files."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


@dataclass
class SteamGame:
    appid: str
    name: str
    installdir: str
    library_path: str
    size_on_disk: int = 0


def _parse_vdf_simple(content: str) -> dict:
    """Minimal VDF parser for Steam's key-value format."""
    result = {}
    stack = [result]
    i = 0
    n = len(content)

    while i < n:
        while i < n and content[i] in " \t\n\r":
            i += 1
        if i >= n:
            break
        if content[i] == "}":
            stack.pop()
            i += 1
            continue
        # Read key (quoted string)
        if content[i] != '"':
            i += 1
            continue
        i += 1
        start = i
        while i < n and content[i] != '"':
            if content[i] == "\\":
                i += 1
            i += 1
        key = content[start:i].replace('\\"', '"')
        i += 1
        while i < n and content[i] in " \t\n\r":
            i += 1
        if i >= n:
            break
        if content[i] == "{":
            i += 1
            new_obj = {}
            stack[-1][key] = new_obj
            stack.append(new_obj)
            continue
        if content[i] == '"':
            i += 1
            start = i
            while i < n and content[i] != '"':
                if content[i] == "\\":
                    i += 1
                i += 1
            value = content[start:i].replace('\\"', '"')
            i += 1
            stack[-1][key] = value
    return result


def get_steam_path() -> Path:
    """Default Steam install path on Windows."""
    prog = os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)")
    return Path(prog) / "Steam"


def get_libraryfolders_path() -> Path:
    return get_steam_path() / "steamapps" / "libraryfolders.vdf"


def get_library_paths() -> list[str]:
    """Return list of Steam library folder paths from libraryfolders.vdf."""
    path = get_libraryfolders_path()
    if not path.exists():
        return []
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        data = _parse_vdf_simple(content)
        lib_folders = data.get("LibraryFolders") or data.get("libraryfolders") or data
        if isinstance(lib_folders, dict):
            paths = []
            for k, v in lib_folders.items():
                if k.isdigit():
                    if isinstance(v, str) and os.path.isdir(v):
                        paths.append(v)
                    elif isinstance(v, dict) and "path" in v and os.path.isdir(v["path"]):
                        paths.append(v["path"])
            return paths
    except Exception:
        pass
    return [str(get_steam_path() / "steamapps")]


def get_app_manifests(library_paths: list[str] | None = None) -> Iterator[tuple[str, Path]]:
    """Yield (appid, path) for each appmanifest_*.acf in Steam libraries."""
    if library_paths is None:
        library_paths = get_library_paths()
    for lib in library_paths:
        steamapps = Path(lib) / "steamapps"
        if not steamapps.is_dir():
            continue
        for f in steamapps.glob("appmanifest_*.acf"):
            appid = f.stem.replace("appmanifest_", "")
            if appid.isdigit():
                yield appid, f


def parse_app_manifest(path: Path) -> dict | None:
    """Parse a single appmanifest_*.acf file."""
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        data = _parse_vdf_simple(content)
        return data.get("AppState", data)
    except Exception:
        return None


def get_installed_games() -> Iterator[SteamGame]:
    """Yield SteamGame for each installed game."""
    library_paths = get_library_paths()
    for appid, manifest_path in get_app_manifests(library_paths):
        app_state = parse_app_manifest(manifest_path)
        if not app_state or not isinstance(app_state, dict):
            continue
        name = app_state.get("name", "")
        installdir = app_state.get("installdir", "")
        size = int(app_state.get("SizeOnDisk", 0) or app_state.get("BytesDownloaded", 0) or 0)
        lib_path = str(manifest_path.parent.parent)
        yield SteamGame(
            appid=appid,
            name=name,
            installdir=installdir,
            library_path=lib_path,
            size_on_disk=size,
        )
