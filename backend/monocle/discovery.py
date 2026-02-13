"""Discover GOG Galaxy community plugins from standard and custom paths."""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


@dataclass
class PluginManifest:
    """Parsed manifest.json for a GOG Galaxy plugin."""

    platform: str
    guid: str
    name: str
    version: str
    script: str
    path: Path
    manifest_json: dict


def get_gog_plugins_path() -> Path:
    """Standard GOG Galaxy plugins directory (Windows)."""
    localappdata = os.environ.get("LOCALAPPDATA", "")
    if localappdata:
        return Path(localappdata) / "GOG.com" / "Galaxy" / "plugins" / "installed"
    return Path.home() / ".local" / "share" / "GOG.com" / "Galaxy" / "plugins" / "installed"


def get_monocle_plugins_path() -> Path:
    """Monocle custom plugins directory."""
    localappdata = os.environ.get("LOCALAPPDATA", os.environ.get("APPDATA", ""))
    if localappdata:
        return Path(localappdata) / "Monocle" / "plugins"
    return Path.home() / ".monocle" / "plugins"


def discover_plugin_in_dir(plugin_dir: Path) -> PluginManifest | None:
    """Parse manifest.json in a plugin directory. Returns None if invalid."""
    manifest_path = plugin_dir / "manifest.json"
    if not manifest_path.exists():
        return None

    try:
        with open(manifest_path, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return None

    platform = data.get("platform")
    guid = data.get("guid")
    script = data.get("script")

    if not all([platform, guid, script]):
        return None

    script_path = plugin_dir / script
    if not script_path.exists():
        return None

    return PluginManifest(
        platform=platform,
        guid=guid,
        name=data.get("name", ""),
        version=data.get("version", "0.0"),
        script=str(script_path),
        path=plugin_dir,
        manifest_json=data,
    )


def discover_plugins(*, include_gog: bool = True, include_monocle: bool = True) -> Iterator[PluginManifest]:
    """Scan plugin directories and yield valid plugin manifests."""
    paths: list[Path] = []
    if include_gog:
        p = get_gog_plugins_path()
        if p.exists():
            paths.append(p)
    if include_monocle:
        p = get_monocle_plugins_path()
        if p.exists():
            paths.append(p)

    seen_guids: set[str] = set()
    for base in paths:
        if not base.is_dir():
            continue
        for child in base.iterdir():
            if not child.is_dir():
                continue
            manifest = discover_plugin_in_dir(child)
            if manifest and manifest.guid not in seen_guids:
                seen_guids.add(manifest.guid)
                yield manifest
