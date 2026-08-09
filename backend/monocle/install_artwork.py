"""Artwork resolution for install folder entries (IGDB search + cover download).

This module provides:
- Constants governing artwork resolution behavior
- Pure helper functions for search-title derivation, similarity scoring,
  match/cover selection, image sniffing, and icon naming
- RateLimiter for IGDB request throttling
- write_icon_atomic for safe icon file writes
- EntryOutcome / FetchReport dataclasses and the run_fetch pipeline
"""

import logging
import os
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Protocol

import requests

from monocle import HTTP_HEADERS, igdb
from monocle.install_folders import list_entries, scan_all

logger = logging.getLogger(__name__)


# --- Constants ---------------------------------------------------------------

MIN_COVER_WIDTH = 264
SIMILARITY_THRESHOLD = 0.60
SEARCH_LIMIT = 10
DOWNLOAD_TIMEOUT = 15          # seconds (AC 6.3, 7.2)
ABORT_BYTES = 10 * 1024 * 1024  # abort mid-download (AC 6.3)
REJECT_BYTES = 20 * 1024 * 1024
IGDB_RATE = (4, 1.0)           # 4 requests per rolling 1 s (AC 6.8)
MAX_429_RETRIES = 3            # (AC 7.6, 7.10)
REASON_MAX_LEN = 200           # (AC 7.2, 7.5)


# --- Exceptions --------------------------------------------------------------

class FetchInProgress(Exception):
    """Raised when a run is requested while one is already running (AC 5.9)."""


# --- Pure helpers ------------------------------------------------------------

# Regex patterns for derive_search_title
_BRACKET_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}")
_VERSION_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])v\d[\w.]*", re.IGNORECASE)
_SEPARATOR_RE = re.compile(r"[_\-.]")
_MULTI_SPACE_RE = re.compile(r" {2,}")


def derive_search_title(title: str) -> str:
    """AC 6.1 transformation, applied in this exact order:
      1. drop  (...) [...] {...}  segments
      2. drop tokens matching (?<![A-Za-z0-9])v\\d[\\w.]*   (case-insensitive)
      3. replace  _  -  .  with a single space
      4. collapse runs of spaces, strip, lower-case
    """
    # Step 1: Remove bracket-enclosed segments
    result = _BRACKET_RE.sub("", title)
    # Step 2: Remove version tokens
    result = _VERSION_TOKEN_RE.sub("", result)
    # Step 3: Replace separators with spaces
    result = _SEPARATOR_RE.sub(" ", result)
    # Step 4: Collapse spaces, strip, lower-case
    result = _MULTI_SPACE_RE.sub(" ", result).strip().lower()
    return result


def similarity(a: str, b: str) -> float:
    """round(SequenceMatcher(None, a, b).ratio(), 2) in [0.00, 1.00]."""
    return round(SequenceMatcher(None, a, b).ratio(), 2)


def select_match(matches: list[dict], search_title: str) -> tuple[dict, float] | None:
    """Highest similarity(derive_search_title(m['name']), search_title);
    ties resolved by earliest position in the IGDB response (AC 6.2)."""
    if not matches:
        return None

    best_match = None
    best_score = -1.0

    for match in matches:
        match_title = derive_search_title(match["name"])
        score = similarity(match_title, search_title)
        if score > best_score:
            best_score = score
            best_match = match

    return (best_match, best_score)


def select_cover(covers: list[dict]) -> dict | None:
    """Widest cover whose width >= MIN_COVER_WIDTH, else None (AC 6.3, 6.11)."""
    eligible = [c for c in covers if c.get("width", 0) >= MIN_COVER_WIDTH]
    if not eligible:
        return None
    return max(eligible, key=lambda c: c.get("width", 0))


def sniff_image_kind(data: bytes) -> str | None:
    """'png' for b'\\x89PNG\\r\\n\\x1a\\n', 'jpeg' for b'\\xff\\xd8\\xff',
    else None (AC 6.4, 6.5, 7.8)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    return None


def icon_target_name(kind: str) -> str:
    """'Icon.png' for 'png', 'Icon.jpg' for 'jpeg' (AC 6.4, 6.5)."""
    if kind == "png":
        return "Icon.png"
    return "Icon.jpg"


# --- Clock protocol and RateLimiter -----------------------------------------

class Clock(Protocol):
    """Protocol for injectable time sources (enables deterministic testing)."""

    def now(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


class _RealClock:
    """Default clock using real wall-clock time."""

    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class RateLimiter:
    """Sliding-window limiter: delays, never drops (AC 6.8)."""

    def __init__(
        self,
        max_requests: int,
        window_seconds: float,
        clock: Clock | None = None,
    ):
        self._max = max_requests
        self._window = window_seconds
        self._clock: Clock = clock or _RealClock()
        self._timestamps: deque[float] = deque()

    def acquire(self) -> None:
        """Block until a request slot is available within the sliding window."""
        now = self._clock.now()
        # Remove expired timestamps
        while self._timestamps and self._timestamps[0] <= now - self._window:
            self._timestamps.popleft()
        # If at capacity, wait until the oldest timestamp expires
        if len(self._timestamps) >= self._max:
            oldest = self._timestamps[0]
            wait_time = self._window - (now - oldest)
            if wait_time > 0:
                self._clock.sleep(wait_time)
                now = self._clock.now()
                # Clean again after sleep
                while self._timestamps and self._timestamps[0] <= now - self._window:
                    self._timestamps.popleft()
        self._timestamps.append(self._clock.now())


# --- Atomic icon writes ------------------------------------------------------

def write_icon_atomic(entry_dir: Path, kind: str, data: bytes) -> str:
    """Write to a temp file named '.monocle-icon-<rand>.tmp' in entry_dir,
    then os.replace onto Icon.png / Icon.jpg.  Removes the temp file on any
    failure and leaves no temp file behind on success (AC 6.6, 6.7, 7.5).

    Returns the target filename on success.
    """
    target_name = icon_target_name(kind)
    target_path = entry_dir / target_name
    temp_name = f".monocle-icon-{uuid.uuid4().hex[:8]}.tmp"
    temp_path = entry_dir / temp_name

    try:
        temp_path.write_bytes(data)
        os.replace(temp_path, target_path)
    except Exception:
        # Remove temp file if it exists; ignore errors during cleanup
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return target_name


# --- Shared helpers ----------------------------------------------------------

def _reason(operation: str, exc: Exception) -> str:
    """Build a failure reason string, truncating to REASON_MAX_LEN characters."""
    msg = f"{operation}: {exc}"
    if len(msg) > REASON_MAX_LEN:
        msg = msg[: REASON_MAX_LEN - 3] + "..."
    return msg


# --- Run dataclasses ---------------------------------------------------------

@dataclass
class EntryOutcome:
    id: int
    title: str
    status: str  # "updated" | "overwritten" | "skipped" | "failed"
    reason: str | None = None


@dataclass
class FetchReport:
    updated: int = 0
    overwritten: int = 0
    skipped: int = 0
    failed: int = 0
    total: int = 0
    entries: list[EntryOutcome] = field(default_factory=list)
    rescan_ok: bool = True
    rescan_error: str | None = None


# --- Module-level rate limiter and clock -------------------------------------

_limiter = RateLimiter(IGDB_RATE[0], IGDB_RATE[1])
_clock: Clock = _RealClock()


# --- Module-level run state (AC 5.5, 5.9) -----------------------------------

_fetch_lock = threading.Lock()
_state = {"running": False, "completed": 0, "total": 0}


def progress() -> dict:
    """{'running': bool, 'completed': int, 'total': int} (AC 5.5)."""
    with _fetch_lock:
        return {
            "running": _state["running"],
            "completed": _state["completed"],
            "total": _state["total"],
        }


# --- IGDB request helper with 429 retry logic --------------------------------

def _igdb_request(endpoint: str, body: str) -> tuple[requests.Response | None, str | None]:
    """Make an IGDB request with rate limiting and 429 retry logic.

    Returns (response, None) on success or (None, reason) on failure.
    Retries up to MAX_429_RETRIES times on HTTP 429, with waits of 1s, 2s, 3s
    through the module-level clock (AC 7.6, 7.7, 7.10).
    """
    for attempt in range(1 + MAX_429_RETRIES):
        _limiter.acquire()
        try:
            resp = igdb.post_raw(endpoint, body)
        except Exception as exc:
            return (None, _reason(f"igdb {endpoint}", exc))

        if resp.status_code != 429:
            return (resp, None)

        # 429 - retry with increasing delays (1s, 2s, 3s)
        if attempt < MAX_429_RETRIES:
            wait = attempt + 1  # 1s, 2s, 3s
            _clock.sleep(wait)
        else:
            return (None, "IGDB rate limit exceeded")

    return (None, "IGDB rate limit exceeded")


# --- The per-entry fetch pipeline --------------------------------------------

def run_fetch(conn, overwrite: bool) -> FetchReport:
    """Execute the artwork fetch pipeline for all install entries.

    Freezes the candidate set at run start, derives the selection set based on
    the overwrite flag, and processes each selected entry through the pipeline.
    Non-selected entries are recorded as 'skipped'.
    """
    # Single-flight guard (AC 5.9)
    with _fetch_lock:
        if _state["running"]:
            raise FetchInProgress("An artwork fetch run is already in progress")
        _state["running"] = True
        _state["completed"] = 0
        _state["total"] = 0

    try:
        # Freeze the candidate set at run start (AC 5.2)
        candidates = list_entries(conn)
        report = FetchReport(total=len(candidates))

        # Set total for progress tracking (AC 5.5)
        with _fetch_lock:
            _state["total"] = len(candidates)

        # Derive the selection set (AC 5.2, 5.3, 5.4)
        if overwrite:
            selection_ids = {e["id"] for e in candidates}
        else:
            selection_ids = {e["id"] for e in candidates if e["icon_file"] is None}

        icons_written = 0

        for entry in candidates:
            entry_id = entry["id"]
            entry_title = entry["title"]
            entry_path = entry["path"]
            had_icon = entry["icon_file"] is not None

            # Non-selected entries are skipped with no IGDB request (AC 5.3)
            if entry_id not in selection_ids:
                outcome = EntryOutcome(
                    id=entry_id, title=entry_title, status="skipped"
                )
                report.skipped += 1
                report.entries.append(outcome)
                with _fetch_lock:
                    _state["completed"] += 1
                continue

            # --- Per-entry pipeline (each step short-circuits to "failed") ---
            reason = _process_entry(entry_path, entry_title, had_icon)

            if reason is not None:
                # Failed at some pipeline step
                outcome = EntryOutcome(
                    id=entry_id, title=entry_title, status="failed", reason=reason
                )
                report.failed += 1
                report.entries.append(outcome)
            else:
                # Success
                if had_icon:
                    outcome = EntryOutcome(
                        id=entry_id, title=entry_title, status="overwritten"
                    )
                    report.overwritten += 1
                else:
                    outcome = EntryOutcome(
                        id=entry_id, title=entry_title, status="updated"
                    )
                    report.updated += 1
                report.entries.append(outcome)
                icons_written += 1

            with _fetch_lock:
                _state["completed"] += 1

        # Post-run rescan (AC 5.8, 5.11)
        if icons_written > 0:
            try:
                scan_all(conn)
            except Exception as exc:
                report.rescan_ok = False
                report.rescan_error = str(exc)[:REASON_MAX_LEN]

        return report
    finally:
        with _fetch_lock:
            _state["running"] = False


def _process_entry(entry_path: str, entry_title: str, had_icon: bool) -> str | None:
    """Process one entry through the pipeline. Returns a failure reason or None on success."""
    entry_dir = Path(entry_path)

    # Step 1: Entry directory must exist, be a directory, and be listable (AC 7.11)
    try:
        if not entry_dir.exists() or not entry_dir.is_dir():
            return "entry directory is unavailable"
        # Try listing to verify it's accessible
        next(entry_dir.iterdir(), None)
    except (OSError, PermissionError):
        return "entry directory is unavailable"

    # Step 2: Derive search title - must be at least 2 characters (AC 6.10)
    search_title = derive_search_title(entry_title)
    if len(search_title) < 2:
        return "entry title yields no searchable text"

    # Step 3: IGDB search (rate limited, 429-retried) (AC 7.2, 7.6, 7.7, 7.10)
    resp, reason = _igdb_request("games", igdb.search_body(search_title))
    if resp is None:
        return reason

    if resp.status_code != 200:
        return _reason(
            "igdb search",
            Exception(f"HTTP {resp.status_code}"),
        )

    try:
        matches = resp.json()
    except Exception as exc:
        return _reason("igdb search", exc)

    # Step 4: Zero matches (AC 7.3)
    if not matches:
        return "no match found"

    # Step 5: Best similarity below threshold (AC 6.9)
    match_result = select_match(matches, search_title)
    if match_result is None:
        return "no match found"

    best_match, best_score = match_result
    if best_score < SIMILARITY_THRESHOLD:
        return "no confident match"

    # Step 6: Match has no cover field (AC 7.4)
    if "cover" not in best_match or best_match["cover"] is None:
        return "no cover art available"

    # Step 7: Fetch covers for this game (rate limited, 429-retried)
    game_id = best_match["id"]
    covers_resp, reason = _igdb_request("covers", igdb.covers_body(game_id))
    if covers_resp is None:
        return reason

    if covers_resp.status_code != 200:
        return _reason(
            "igdb covers",
            Exception(f"HTTP {covers_resp.status_code}"),
        )

    try:
        covers = covers_resp.json()
    except Exception as exc:
        return _reason("igdb covers", exc)

    # Step 8: No cover meeting the minimum width (AC 6.11)
    cover = select_cover(covers)
    if cover is None:
        return "no cover image meets the minimum width"

    # Step 9: Download the cover image
    image_id = cover.get("image_id", "")
    cover_width = cover.get("width", MIN_COVER_WIDTH)
    url = igdb.cover_url(image_id, cover_width)

    try:
        dl_resp = requests.get(
            url, headers=HTTP_HEADERS, timeout=DOWNLOAD_TIMEOUT, stream=True
        )
    except Exception as exc:
        return _reason("download", exc)

    if dl_resp.status_code != 200:
        return _reason("download", Exception(f"HTTP {dl_resp.status_code}"))

    # Check declared Content-Length before streaming (AC 7.8)
    content_length = dl_resp.headers.get("Content-Length")
    if content_length is not None:
        try:
            declared_size = int(content_length)
            if declared_size > REJECT_BYTES:
                dl_resp.close()
                return "download rejected: declared size exceeds limit"
        except (ValueError, TypeError):
            pass

    # Accumulate chunks, abort if exceeds ABORT_BYTES (AC 6.3)
    chunks: list[bytes] = []
    total_size = 0
    try:
        for chunk in dl_resp.iter_content(chunk_size=8192):
            if chunk:
                chunks.append(chunk)
                total_size += len(chunk)
                if total_size > ABORT_BYTES:
                    dl_resp.close()
                    return "download aborted: content exceeds 10 MB"
    except Exception as exc:
        return _reason("download", exc)
    finally:
        dl_resp.close()

    data = b"".join(chunks)

    # Empty body check (AC 7.8)
    if not data:
        return "download rejected: empty response"

    # Sniff image kind (AC 7.8)
    kind = sniff_image_kind(data)
    if kind is None:
        return "download rejected: unrecognized image format"

    # Step 10: Write the icon file atomically (AC 7.5)
    try:
        write_icon_atomic(entry_dir, kind, data)
    except (PermissionError, OSError) as exc:
        return _reason("write icon", exc)

    # Step 11: Success (AC 5.4)
    return None
