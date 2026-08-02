"""Monocle backend entry point - discovery and plugin hosting."""

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

# Load .env from the project root so env vars (TWITCH_CLIENT_ID, STEAM_API_KEY, etc.)
# are available even when the sidecar is launched outside of Electron (dev mode)
# or when dotenv was loaded by Electron but the vars didn't propagate.
_env_file = Path(__file__).resolve().parent.parent.parent / ".env"
if _env_file.is_file():
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_file, override=False)
    except ImportError:
        # python-dotenv not installed — rely on Electron passing env via spawn
        pass

from monocle.db import init_db
from monocle.discovery import discover_plugins
from monocle.plugin_host import run_plugin

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def get_default_db_path() -> str:
    """Default database path in app data."""
    localappdata = os.environ.get("LOCALAPPDATA", os.environ.get("APPDATA", ""))
    if localappdata:
        base = Path(localappdata) / "Monocle"
    else:
        base = Path.home() / ".monocle"
    base.mkdir(parents=True, exist_ok=True)
    return str(base / "monocle.db")


def cmd_init_db(args: argparse.Namespace) -> int:
    """Initialize database from schema."""
    db_path = args.db or get_default_db_path()
    try:
        init_db(db_path)
        logger.info("Database initialized at %s", db_path)
        return 0
    except Exception as e:
        logger.error("Failed to init db: %s", e)
        return 1


def cmd_discover(args: argparse.Namespace) -> int:
    """List discovered plugins."""
    plugins = list(discover_plugins())
    if not plugins:
        logger.info("No plugins discovered. Install GOG Galaxy plugins to:")
        logger.info("  %%localappdata%%\\GOG.com\\Galaxy\\plugins\\installed")
        logger.info("  %%localappdata%%\\Monocle\\plugins")
        print("[]")
        return 0

    out = []
    for p in plugins:
        out.append({
            "platform": p.platform,
            "guid": p.guid,
            "name": p.name,
            "version": p.version,
            "script": p.script,
        })
    print(json.dumps(out, indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    """Run HTTP API server for Electron."""
    from monocle.serve import run_server
    port = getattr(args, "port", 38473)
    run_server(port=port)
    return 0


async def cmd_run_plugin(args: argparse.Namespace) -> int:
    """Spawn and handshake with a plugin for the given platform."""
    try:
        caps, host = await run_plugin(args.platform)
        print(json.dumps({
            "platform": caps.platform_name,
            "features": caps.features,
            "status": "handshake_ok",
        }, indent=2))
        # Keep process alive briefly to confirm tick loop
        await asyncio.sleep(1)
        await host.terminate()
        return 0
    except FileNotFoundError as e:
        logger.error("%s", e)
        return 1
    except Exception as e:
        logger.exception("Plugin run failed: %s", e)
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="monocle", description="Monocle game library aggregator backend")
    parser.add_argument("--db", help="Database path")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_init = subparsers.add_parser("init-db", help="Initialize database from schema")
    p_init.set_defaults(func=cmd_init_db)

    p_discover = subparsers.add_parser("discover", help="List discovered GOG Galaxy plugins")
    p_discover.set_defaults(func=cmd_discover)

    p_run = subparsers.add_parser("run-plugin", help="Spawn and handshake with a plugin")
    p_run.add_argument("platform", help="Platform ID (e.g. steam, epic, gog)")
    p_run.set_defaults(func=cmd_run_plugin)

    p_serve = subparsers.add_parser("serve", help="Run HTTP API server for Electron")
    p_serve.add_argument("--port", type=int, default=38473, help="Port to listen on")
    p_serve.set_defaults(func=cmd_serve)

    args = parser.parse_args()
    func = args.func

    if asyncio.iscoroutinefunction(func):
        return asyncio.run(func(args))
    return func(args)


if __name__ == "__main__":
    sys.exit(main())
