"""Spawn and communicate with GOG Galaxy community plugins via JSON-RPC over stdio."""

import asyncio
import os
import json
import logging
import sys
import uuid
from dataclasses import dataclass
from typing import Any

from monocle.discovery import PluginManifest, discover_plugins

logger = logging.getLogger(__name__)


@dataclass
class PluginCapabilities:
    """Plugin capabilities from get_capabilities."""

    platform_name: str
    features: list[str]
    token: str


class PluginHost:
    """Host for a single GOG Galaxy plugin subprocess."""

    def __init__(self, manifest: PluginManifest) -> None:
        self.manifest = manifest
        self._process: asyncio.subprocess.Process | None = None
        self._request_id = 0

    async def spawn(self, handshake_token: str | None = None) -> None:
        """Start the plugin process. Token defaults to a new UUID."""
        token = handshake_token or str(uuid.uuid4())

        env = os.environ.copy()
        # Ensure plugin can find galaxy-integrations-python-api (site-packages)
        # Plugins typically bundle it; use same Python as us.
        self._process = await asyncio.create_subprocess_exec(
            sys.executable,
            self.manifest.script,
            token,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(self.manifest.path),
            env=env,
        )
        self._handshake_token = token

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    async def _send_request(self, method: str, params: list[Any] | None = None) -> dict[str, Any]:
        """Send a JSON-RPC request and wait for the response."""
        if not self._process or not self._process.stdin or not self._process.stdout:
            raise RuntimeError("Plugin not spawned")

        req_id = self._next_id()
        req = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params if params is not None else [],
        }
        line = json.dumps(req) + "\n"
        self._process.stdin.write(line.encode("utf-8"))
        await self._process.stdin.drain()

        # Read response line (newline-delimited JSON)
        buf = b""
        while b"\n" not in buf:
            chunk = await self._process.stdout.read(4096)
            if not chunk:
                raise RuntimeError("Plugin closed stdout prematurely")
            buf += chunk

        line_bytes, _ = buf.split(b"\n", 1)
        resp = json.loads(line_bytes.decode("utf-8"))

        if "error" in resp:
            err = resp["error"]
            raise RuntimeError(f"Plugin error: {err.get('message', err)}")

        return resp.get("result", {})

    async def handshake(self) -> PluginCapabilities:
        """Perform handshake: get_capabilities then initialize_cache."""
        # 1. get_capabilities
        caps = await self._send_request("get_capabilities", [])
        platform_name = caps.get("platform_name", "")
        features = caps.get("features", [])
        token = caps.get("token", "")

        if token != self._handshake_token:
            raise RuntimeError("Handshake token mismatch")

        # 2. initialize_cache (empty for first run)
        await self._send_request("initialize_cache", [{"data": {}}])

        return PluginCapabilities(
            platform_name=platform_name,
            features=features if isinstance(features, list) else list(features),
            token=token,
        )

    async def terminate(self) -> None:
        """Terminate the plugin process."""
        if self._process:
            self._process.terminate()
            try:
                await asyncio.wait_for(self._process.wait(), timeout=5)
            except asyncio.TimeoutError:
                self._process.kill()
                await self._process.wait()
            self._process = None


def find_plugin_for_platform(platform_id: str) -> PluginManifest | None:
    """Find the first discovered plugin for the given platform."""
    for manifest in discover_plugins():
        if manifest.platform.lower() == platform_id.lower():
            return manifest
    return None


async def run_plugin(platform_id: str) -> tuple[PluginCapabilities, PluginHost]:
    """Discover, spawn, and handshake with a plugin. Returns capabilities and host (kept for later calls)."""
    manifest = find_plugin_for_platform(platform_id)
    if not manifest:
        raise FileNotFoundError(f"No plugin found for platform: {platform_id}")

    host = PluginHost(manifest)
    await host.spawn()
    try:
        caps = await host.handshake()
        return caps, host
    except Exception:
        await host.terminate()
        raise
