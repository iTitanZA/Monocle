import json
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, List, Optional

logger = logging.getLogger(__name__)

@dataclass
class EpicGame:
    app_name: str
    display_name: str
    install_location: str
    is_installed: bool = False
    thumbnail_url: Optional[str] = None

def get_legendary_path() -> str:
    """Find the legendary executable path."""
    # 1. Try finding it in the same directory as python.exe (Scripts on Windows if non-store)
    python_dir = Path(sys.executable).parent
    legendary_exe = python_dir / "Scripts" / "legendary.exe"
    if legendary_exe.exists():
        return str(legendary_exe)
    
    # 2. Try looking relative to user site-packages (Windows Store Python)
    try:
        import site
        user_site = Path(site.getusersitepackages())
        # C:\...\site-packages -> C:\...\Scripts\legendary.exe
        legendary_exe = user_site.parent / "Scripts" / "legendary.exe"
        if legendary_exe.exists():
            return str(legendary_exe)
    except Exception:
        pass

    # 3. Fallback to just "legendary" if in PATH
    import shutil
    found = shutil.which("legendary")
    if found:
        return found

    # 4. Final last-ditch effort: common paths
    common_paths = [
        Path(os.environ.get("APPDATA", "")) / "Python" / "Python310" / "Scripts" / "legendary.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python" / "Python310" / "Scripts" / "legendary.exe",
    ]
    for p in common_paths:
        if p.exists():
            return str(p)
    
    return "legendary"

def run_legendary(args: List[str]) -> subprocess.CompletedProcess:
    """Run a legendary command and return the result."""
    cmd = [get_legendary_path()] + args
    logger.info(f"Running legendary: {' '.join(cmd)}")
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False
    )

def authenticate_legendary(code: str) -> bool:
    """Authenticate legendary using an authorization code."""
    result = run_legendary(["auth", "--code", code])
    if result.returncode != 0:
        logger.error(f"Legendary authentication failed: {result.stderr}")
        return False
    return True

def get_installed_epic_games() -> Iterator[EpicGame]:
    """Scan Epic Games Launcher manifests for installed games (Legacy fallback)."""
    manifest_dir = Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    
    if not manifest_dir.exists():
        return

    for manifest_path in manifest_dir.glob("*.item"):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            
            app_name = data.get("AppName")
            display_name = data.get("DisplayName")
            install_location = data.get("InstallLocation")
            
            if app_name and display_name:
                yield EpicGame(
                    app_name=app_name,
                    display_name=display_name,
                    install_location=install_location or "",
                    is_installed=True
                )
        except Exception:
            continue

def sync_epic_games() -> List[EpicGame]:
    """Sync full Epic library using legendary CLI."""
    # 1. Get full list of owned games
    # --json for JSON output, --include-noasset for games without assets (e.g. Origin)
    result = run_legendary(["list", "--json", "--include-noasset"])
    if result.returncode != 0:
        logger.error(f"Legendary list failed (code {result.returncode}): {result.stderr}")
        return list(get_installed_epic_games())
    
    logger.info("Legendary library list fetched successfully")

    games_data = extract_json_data(result.stdout)
    if games_data is None:
        logger.error(f"Failed to extract JSON from legendary list output")
        logger.debug(f"Raw legendary list stdout: {result.stdout}")
        return list(get_installed_epic_games())

    try:
        owned_games = []
        for g in games_data:
            metadata = g.get("metadata", {})
            categories = [c.get("path") for c in metadata.get("categories", [])]
            
            # Filter: only include items that have the 'games' category
            # This excludes UE plugins, assets, and templates which use 'plugins' or 'asset-format'
            if "games" not in categories:
                logger.debug(f"Skipping non-game Epic asset: {g.get('app_title')} (Cats: {categories})")
                continue

            key_images = metadata.get("keyImages", [])
            
            # Prefer DieselGameBoxTall (vertical cover)
            thumbnail = None
            for img in key_images:
                if img.get("type") == "DieselGameBoxTall":
                    thumbnail = img.get("url")
                    break
            
            # Fallback to DieselGameBox or first image
            if not thumbnail:
                for img in key_images:
                    if img.get("type") == "DieselGameBox":
                        thumbnail = img.get("url")
                        break
            
            if not thumbnail and key_images:
                thumbnail = key_images[0].get("url")

            owned_games.append(EpicGame(
                app_name=g.get("app_name", ""),
                display_name=g.get("app_title", ""),
                install_location="", # Will fill if installed
                is_installed=False,
                thumbnail_url=thumbnail
            ))
        
        # 2. Mark installed games
        installed_result = run_legendary(["list-installed", "--json"])
        if installed_result.returncode == 0:
            installed_data = extract_json_data(installed_result.stdout)
            if installed_data:
                installed_map = {ig.get("app_name"): ig for ig in installed_data}
                
                for og in owned_games:
                    if og.app_name in installed_map:
                        ig = installed_map[og.app_name]
                        og.is_installed = True
                        og.install_location = ig.get("install_path", "")
        
        return owned_games
    except Exception as e:
        logger.error(f"Failed to process legendary data: {e}")
        return list(get_installed_epic_games())
def extract_json_data(output: str) -> Optional[list]:
    """Robustly extract a JSON array from potentially noisy CLI output."""
    raw = output.strip()
    if not raw:
        return None

    # 1. Try direct parsing
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return data
    except Exception:
        pass

    # 2. Look for characteristic JSON array start/end
    # Legendary list formats start with [{"...}] or are empty []
    patterns = ['[{"', '[ {"', '[\n  {', '[]']
    for p in patterns:
        start_idx = output.find(p)
        if start_idx != -1:
            end_idx = output.rfind(']')
            if end_idx > start_idx:
                try:
                    data = json.loads(output[start_idx:end_idx+1])
                    if isinstance(data, list):
                        return data
                except Exception:
                    continue

    # 3. Last ditch: check lines one by one
    for line in output.splitlines():
        line = line.strip()
        if line.startswith('[') and line.endswith(']'):
            # Skip common log headers
            if line.startswith(('[cli]', '[Core]', '[EPCAPI]', '[EOS]')):
                continue
            try:
                data = json.loads(line)
                if isinstance(data, list):
                    return data
            except Exception:
                continue
    
    return None

