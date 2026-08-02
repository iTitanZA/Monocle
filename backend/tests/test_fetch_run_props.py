# Feature: install-folder-library, Property 22: The run selection set is fixed at run start and honours the overwrite flag
# Feature: install-folder-library, Property 32: Unsearchable and low-confidence entries fail cleanly
"""Property-based tests for the artwork fetch run pipeline."""

import os
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from monocle.install_artwork import (
    MAX_429_RETRIES,
    SIMILARITY_THRESHOLD,
    _igdb_request,
    _process_entry,
    derive_search_title,
    run_fetch,
    similarity,
)


# --- Strategies for AC 6.10: titles that yield unsearchable derived text ---

# Titles that produce short derived search titles (< 2 chars):
# - Empty strings
# - Single characters
# - Titles that are entirely bracket segments, version tokens, or separators
_BRACKET_SEGMENT = st.from_regex(
    r"\([^)]{0,10}\)|\[[^\]]{0,10}\]|\{[^}]{0,10}\}", fullmatch=True
)
_VERSION_TOKEN = st.from_regex(r"v\d[\w.]{0,8}", fullmatch=True)
_SEPARATOR_CHARS = st.sampled_from(["_", "-", ".", " "])

# Strategy: generate titles composed entirely of bracket segments, version tokens,
# separators, and optional single characters that collapse to < 2 useful chars
_unsearchable_title_strategy = st.one_of(
    # Empty string
    st.just(""),
    # Only separators
    st.text(alphabet="._- ", min_size=1, max_size=10),
    # Just bracket content
    st.lists(_BRACKET_SEGMENT, min_size=1, max_size=4).map("".join),
    # Version tokens with separators
    st.lists(
        st.one_of(_VERSION_TOKEN, _SEPARATOR_CHARS),
        min_size=1,
        max_size=6,
    ).map("".join),
    # Mix of brackets and version tokens
    st.lists(
        st.one_of(_BRACKET_SEGMENT, _VERSION_TOKEN, _SEPARATOR_CHARS),
        min_size=1,
        max_size=5,
    ).map("".join),
    # Single char that survives (but < 2 chars)
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=1).map(
        lambda c: f"({c}){c}"  # bracket eats one, one remains => 1 char
    ),
).filter(lambda t: len(derive_search_title(t)) < 2)


@given(title=_unsearchable_title_strategy)
@settings(max_examples=100)
def test_unsearchable_entries_fail_with_no_igdb_request(title: str) -> None:
    """Property 32 (AC 6.10): When the derived search title has fewer than 2 characters,
    the entry fails with "entry title yields no searchable text" and no IGDB request is made.

    **Validates: Requirements 6.10**
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        # Create a real entry directory on disk
        entry_dir = Path(tmpdir) / "entry"
        entry_dir.mkdir()

        # Confirm precondition: derived search title is < 2 chars
        derived = derive_search_title(title)
        assert len(derived) < 2, (
            f"Precondition failed: derived title '{derived}' has >= 2 chars"
        )

        # Mock IGDB to track if any request is made
        with patch("monocle.install_artwork._igdb_request") as mock_igdb:
            result = _process_entry(str(entry_dir), title, False)

        # The entry must fail with the expected reason
        assert result == "entry title yields no searchable text", (
            f"Expected 'entry title yields no searchable text' but got: {result!r}"
        )

        # No IGDB request should have been made (AC 6.10)
        mock_igdb.assert_not_called()


# --- Strategies for AC 6.9: low-confidence matches (similarity < 0.60) ---

# Strategy: generate match names that will have low similarity to the search title
_DISSIMILAR_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789 "

_low_sim_match_name_strategy = st.text(
    alphabet=_DISSIMILAR_ALPHABET,
    min_size=3,
    max_size=40,
)

_searchable_title_strategy = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789 ",
    min_size=3,
    max_size=60,
).filter(lambda t: len(derive_search_title(t)) >= 2)


@given(
    title=_searchable_title_strategy,
    match_names=st.lists(
        _low_sim_match_name_strategy,
        min_size=1,
        max_size=5,
    ),
)
@settings(max_examples=100)
def test_low_confidence_entries_fail_with_no_confident_match(
    title: str,
    match_names: list[str],
) -> None:
    """Property 32 (AC 6.9): When the best similarity score is below 0.60,
    the entry fails with "no confident match".

    **Validates: Requirements 6.9**
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        entry_dir = Path(tmpdir) / "entry"
        entry_dir.mkdir()

        search_title = derive_search_title(title)

        # Build IGDB-style match dicts
        matches = [
            {"id": i + 1, "name": name, "cover": 123}
            for i, name in enumerate(match_names)
        ]

        # Filter: only proceed when ALL matches have similarity below threshold
        scores = [
            similarity(derive_search_title(m["name"]), search_title)
            for m in matches
        ]
        assume(all(s < SIMILARITY_THRESHOLD for s in scores))

        # Create a mock response that returns these matches
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = matches

        # Mock _igdb_request to return our low-similarity matches
        with patch("monocle.install_artwork._igdb_request") as mock_igdb:
            mock_igdb.return_value = (mock_response, None)
            result = _process_entry(str(entry_dir), title, False)

        # The entry must fail with "no confident match"
        assert result == "no confident match", (
            f"Expected 'no confident match' but got: {result!r}. "
            f"Scores were: {scores}, threshold: {SIMILARITY_THRESHOLD}"
        )

        # Exactly one IGDB request was made (the search; no cover request needed)
        assert mock_igdb.call_count == 1, (
            f"Expected exactly 1 IGDB request (search only), got {mock_igdb.call_count}"
        )


# ---------------------------------------------------------------------------
# Property 22: The run selection set is fixed at run start and honours the
# overwrite flag
# ---------------------------------------------------------------------------

# Strategy: entry spec with a title and whether it already has an icon_file
_entry_spec = st.fixed_dictionaries(
    {
        "title": st.text(
            alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ",
            min_size=3,
            max_size=30,
        ),
        "has_icon": st.booleans(),
    }
)

# List of entries (at least 1, up to 8 for speed)
_entries_strategy = st.lists(_entry_spec, min_size=1, max_size=8)

_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def _make_db_and_dirs(entries: list, tmp_dir: str):
    """Create an in-memory DB seeded with schema, one folder, and entries.

    Also creates the corresponding directories on disk so the entry
    directory checks inside run_fetch pass.

    Returns (conn, entry_rows) where entry_rows is a list of dicts with
    'id', 'title', 'path', 'icon_file', 'folder_id'.
    """
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)

    # Insert one folder
    folder_path = os.path.join(tmp_dir, "games")
    os.makedirs(folder_path, exist_ok=True)
    p_key = os.path.normcase(folder_path)

    conn.execute(
        "INSERT INTO install_folders (path, path_key) VALUES (?, ?)",
        (folder_path, p_key),
    )
    conn.commit()
    folder_id = conn.execute(
        "SELECT id FROM install_folders WHERE path_key = ?", (p_key,)
    ).fetchone()[0]

    entry_rows = []
    for i, spec in enumerate(entries):
        title = spec["title"]
        entry_dir_name = f"entry_{i}"
        entry_path = os.path.join(folder_path, entry_dir_name)
        os.makedirs(entry_path, exist_ok=True)
        entry_path_key = os.path.normcase(entry_path)

        icon_file = "Icon.png" if spec["has_icon"] else None

        conn.execute(
            """INSERT INTO install_entries (folder_id, title, path, path_key, icon_file, updated_at)
               VALUES (?, ?, ?, ?, ?, datetime('now'))""",
            (folder_id, title, entry_path, entry_path_key, icon_file),
        )
        conn.commit()

        row_id = conn.execute(
            "SELECT id FROM install_entries WHERE path_key = ?", (entry_path_key,)
        ).fetchone()[0]

        entry_rows.append({
            "id": row_id,
            "title": title,
            "path": entry_path,
            "icon_file": icon_file,
            "folder_id": folder_id,
        })

    return conn, entry_rows


def _mock_igdb_post_raw(*args, **kwargs):
    """Mock igdb.post_raw to return empty matches (simulates no IGDB results).

    This makes every selected entry fail with 'no match found', which is fine
    for testing selection logic.
    """
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = []  # zero matches → 'no match found'
    return mock_response


@given(entries=_entries_strategy, overwrite=st.booleans())
@settings(max_examples=100, deadline=None)
def test_frozen_selection_set_honours_overwrite(
    entries: list, overwrite: bool
) -> None:
    """Property 22: The run selection set is fixed at run start and honours the overwrite flag.

    1. With overwrite=False: entries with icon_file set are "skipped",
       entries without are processed (they fail since IGDB returns no matches)
    2. With overwrite=True: all entries are processed (none skipped)
    3. The total count equals the number of candidates (all entries)
    4. updated + overwritten + skipped + failed == total

    **Validates: Requirements 5.2, 5.3, 5.4**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        conn, entry_rows = _make_db_and_dirs(entries, tmp_dir)

        try:
            with patch("monocle.install_artwork.igdb.post_raw", side_effect=_mock_igdb_post_raw), \
                 patch("monocle.install_artwork._limiter.acquire"):
                report = run_fetch(conn, overwrite)

            # 3. Total equals the number of candidates (all entries)
            assert report.total == len(entries), (
                f"Expected total={len(entries)}, got total={report.total}"
            )

            # 4. Accounting invariant: updated + overwritten + skipped + failed == total
            accounting_sum = report.updated + report.overwritten + report.skipped + report.failed
            assert accounting_sum == report.total, (
                f"Accounting mismatch: {report.updated} + {report.overwritten} + "
                f"{report.skipped} + {report.failed} = {accounting_sum} != {report.total}"
            )

            # Count entries with and without icons
            entries_with_icon = sum(1 for e in entries if e["has_icon"])
            entries_without_icon = sum(1 for e in entries if not e["has_icon"])

            if overwrite:
                # 2. With overwrite=True: all entries are processed (none skipped)
                assert report.skipped == 0, (
                    f"With overwrite=True, expected skipped=0, got skipped={report.skipped}"
                )
                # All entries should be processed (they all fail since IGDB returns empty)
                assert report.failed == len(entries), (
                    f"With overwrite=True, expected failed={len(entries)}, "
                    f"got failed={report.failed}"
                )
            else:
                # 1. With overwrite=False: entries with icon_file are skipped
                assert report.skipped == entries_with_icon, (
                    f"With overwrite=False, expected skipped={entries_with_icon} "
                    f"(entries with icons), got skipped={report.skipped}"
                )
                # Entries without icons are processed (and fail because IGDB returns empty)
                assert report.failed == entries_without_icon, (
                    f"With overwrite=False, expected failed={entries_without_icon} "
                    f"(entries without icons), got failed={report.failed}"
                )

            # Verify per-entry outcomes match the expected statuses
            outcome_map = {eo.id: eo.status for eo in report.entries}

            for row in entry_rows:
                entry_id = row["id"]
                has_icon = row["icon_file"] is not None

                assert entry_id in outcome_map, (
                    f"Entry {entry_id} ({row['title']!r}) has no outcome in report"
                )

                status = outcome_map[entry_id]

                if overwrite:
                    # All entries processed → they all fail (IGDB returns empty)
                    assert status == "failed", (
                        f"With overwrite=True, entry {entry_id} ({row['title']!r}) "
                        f"expected status='failed', got status={status!r}"
                    )
                else:
                    if has_icon:
                        assert status == "skipped", (
                            f"With overwrite=False, entry {entry_id} ({row['title']!r}) "
                            f"has icon_file set, expected status='skipped', got status={status!r}"
                        )
                    else:
                        assert status == "failed", (
                            f"With overwrite=False, entry {entry_id} ({row['title']!r}) "
                            f"has no icon_file, expected status='failed', got status={status!r}"
                        )

            # Verify exactly one outcome per candidate
            assert len(report.entries) == len(entries), (
                f"Expected exactly {len(entries)} outcomes, got {len(report.entries)}"
            )
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Feature: install-folder-library, Property 33: Every failure mode yields one bounded reason and no file
# ---------------------------------------------------------------------------

from monocle.install_artwork import REASON_MAX_LEN

# Strategy: which failure mode to simulate for each entry
_failure_mode = st.sampled_from([
    "igdb_error",      # IGDB search returns an HTTP error status (AC 7.2)
    "igdb_exception",  # IGDB search raises a connection exception (AC 7.2)
    "empty_matches",   # IGDB returns 0 matches (AC 7.3)
    "no_cover_field",  # best match has no 'cover' field (AC 7.4)
    "bad_image",       # downloaded image is neither PNG nor JPEG (AC 7.8)
    "rate_limit",      # 429 exhausted after retries (AC 7.10)
    "dir_missing",     # entry directory does not exist (AC 7.11)
])

# Entry spec for failure testing: a title (searchable) and a failure mode
_failure_entry_spec = st.fixed_dictionaries(
    {
        "title": st.text(
            alphabet="abcdefghijklmnopqrstuvwxyz0123456789 ",
            min_size=3,
            max_size=30,
        ).filter(lambda t: len(derive_search_title(t)) >= 2),
        "failure_mode": _failure_mode,
    }
)

_failure_entries_strategy = st.lists(_failure_entry_spec, min_size=1, max_size=6)


@given(entries=_failure_entries_strategy)
@settings(max_examples=100, deadline=None)
def test_bounded_failure_reasons(entries: list) -> None:
    """Property 33: Every failure mode yields one bounded reason and no file.

    For any failed entry in a report, the reason field is:
    1. Not None
    2. A non-empty string
    3. At most 200 characters long (REASON_MAX_LEN)

    Additionally, no Icon file is written for failed entries.

    **Validates: Requirements 7.2, 7.3, 7.4, 7.8, 7.10, 7.11**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        # Build entries, but for "dir_missing" mode don't create the directory
        adjusted_entries = []
        for spec in entries:
            adjusted_entries.append({
                "title": spec["title"],
                "has_icon": False,  # no icon so they are selected
            })

        conn, entry_rows = _make_db_and_dirs(adjusted_entries, tmp_dir)

        # For "dir_missing" mode entries, remove the directory after DB creation
        for i, spec in enumerate(entries):
            if spec["failure_mode"] == "dir_missing":
                entry_path = Path(entry_rows[i]["path"])
                if entry_path.exists():
                    import shutil
                    shutil.rmtree(str(entry_path))

        # Build a side_effect function that simulates different failures per entry
        call_count = {"n": 0}
        # Map entry index to its failure mode for tracking IGDB calls
        # The order of processing follows the order of entries in the DB
        entry_failure_modes = [spec["failure_mode"] for spec in entries]
        # Track which entry we're processing by counting search calls
        search_call_index = {"n": 0}

        def mock_igdb_failure(*args, **kwargs):
            """Mock igdb.post_raw to simulate various failure modes."""
            idx = search_call_index["n"]
            # Find the next entry that actually makes an IGDB call
            # (dir_missing entries never reach IGDB)
            while idx < len(entry_failure_modes) and entry_failure_modes[idx] == "dir_missing":
                idx += 1
                search_call_index["n"] = idx

            if idx >= len(entry_failure_modes):
                # Fallback: return empty matches
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.json.return_value = []
                return mock_resp

            mode = entry_failure_modes[idx]

            # Determine if this is a search call or a covers call based on args
            endpoint = args[0] if args else kwargs.get("endpoint", "")

            if mode == "igdb_exception":
                search_call_index["n"] = idx + 1
                raise ConnectionError("simulated network failure for testing")

            if mode == "igdb_error":
                search_call_index["n"] = idx + 1
                mock_resp = MagicMock()
                mock_resp.status_code = 500
                mock_resp.json.return_value = {"message": "Internal Server Error"}
                return mock_resp

            if mode == "rate_limit":
                search_call_index["n"] = idx + 1
                mock_resp = MagicMock()
                mock_resp.status_code = 429
                mock_resp.json.return_value = {}
                return mock_resp

            if mode == "empty_matches":
                search_call_index["n"] = idx + 1
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.json.return_value = []
                return mock_resp

            if mode == "no_cover_field":
                search_call_index["n"] = idx + 1
                # Return a match with high similarity but no cover field
                title = entries[idx]["title"]
                search_title = derive_search_title(title)
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.json.return_value = [
                    {"id": 999, "name": search_title}  # no 'cover' key
                ]
                return mock_resp

            if mode == "bad_image":
                if "covers" in str(endpoint):
                    # Return a cover with valid metadata
                    mock_resp = MagicMock()
                    mock_resp.status_code = 200
                    mock_resp.json.return_value = [
                        {"image_id": "abc123", "width": 300, "height": 400}
                    ]
                    return mock_resp
                else:
                    # Search: return a match with a cover field
                    search_call_index["n"] = idx + 1
                    title = entries[idx]["title"]
                    search_title = derive_search_title(title)
                    mock_resp = MagicMock()
                    mock_resp.status_code = 200
                    mock_resp.json.return_value = [
                        {"id": 999, "name": search_title, "cover": 123}
                    ]
                    return mock_resp

            # Default fallback
            search_call_index["n"] = idx + 1
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = []
            return mock_resp

        def mock_requests_get(*args, **kwargs):
            """Mock requests.get to return bad image data for the bad_image mode."""
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.headers = {"Content-Length": "10"}
            # Return data that is not valid PNG or JPEG (AC 7.8)
            mock_resp.iter_content = MagicMock(return_value=[b"not_an_image"])
            mock_resp.close = MagicMock()
            return mock_resp

        # Patch the rate limiter clock to avoid real sleeps during 429 retries
        mock_clock = MagicMock()
        mock_clock.now.return_value = 0.0
        mock_clock.sleep = MagicMock()

        try:
            with (
                patch("monocle.install_artwork.igdb.post_raw", side_effect=mock_igdb_failure),
                patch("monocle.install_artwork.requests.get", side_effect=mock_requests_get),
                patch("monocle.install_artwork._clock", mock_clock),
                patch("monocle.install_artwork._limiter.acquire"),
            ):
                report = run_fetch(conn, overwrite=False)

            # All entries should have failed (no icons pre-existing, all modes cause failure)
            for outcome in report.entries:
                if outcome.status == "failed":
                    # Property 33 assertions:
                    # 1. reason is not None
                    assert outcome.reason is not None, (
                        f"Entry '{outcome.title}' failed but reason is None"
                    )
                    # 2. reason is a non-empty string
                    assert isinstance(outcome.reason, str) and len(outcome.reason) > 0, (
                        f"Entry '{outcome.title}' has empty or non-string reason: {outcome.reason!r}"
                    )
                    # 3. reason is at most REASON_MAX_LEN (200) characters
                    assert len(outcome.reason) <= REASON_MAX_LEN, (
                        f"Entry '{outcome.title}' reason exceeds {REASON_MAX_LEN} chars: "
                        f"len={len(outcome.reason)}, reason={outcome.reason!r}"
                    )

            # Verify no Icon file was written for any failed entry
            for i, outcome in enumerate(report.entries):
                if outcome.status == "failed":
                    entry_path = Path(entry_rows[i]["path"])
                    if entry_path.exists():
                        children = list(entry_path.iterdir())
                        icon_files = [
                            f for f in children
                            if f.name.lower() in ("icon.png", "icon.jpg")
                        ]
                        assert len(icon_files) == 0, (
                            f"Entry '{outcome.title}' failed but Icon file found: {icon_files}"
                        )

            # Verify that ALL entries indeed failed (since all modes produce failures)
            assert report.failed == len(entries), (
                f"Expected all {len(entries)} entries to fail, but only {report.failed} failed. "
                f"Statuses: {[(o.title, o.status) for o in report.entries]}"
            )
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Feature: install-folder-library, Property 23: Fetch report accounting is complete and exclusive
# ---------------------------------------------------------------------------

_VALID_STATUSES = {"updated", "overwritten", "skipped", "failed"}


@given(entries=_entries_strategy, overwrite=st.booleans())
@settings(max_examples=100, deadline=None)
def test_report_accounting_is_complete_and_exclusive(
    entries: list, overwrite: bool
) -> None:
    """Property 23: Fetch report accounting is complete and exclusive.

    For any run_fetch invocation, the report satisfies:
    1. updated + overwritten + skipped + failed == total
    2. Every entry has exactly one outcome (one EntryOutcome per candidate)
    3. Every outcome status is one of "updated", "overwritten", "skipped", "failed"
    4. total equals the number of entries frozen at run start

    **Validates: Requirements 5.4, 5.6, 5.10**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        conn, entry_rows = _make_db_and_dirs(entries, tmp_dir)

        try:
            with patch("monocle.install_artwork.igdb.post_raw", side_effect=_mock_igdb_post_raw), \
                 patch("monocle.install_artwork._limiter.acquire"):
                report = run_fetch(conn, overwrite)

            # Invariant 4: total equals the number of entries frozen at run start
            assert report.total == len(entries), (
                f"total ({report.total}) != number of candidates ({len(entries)})"
            )

            # Invariant 1: updated + overwritten + skipped + failed == total
            accounting_sum = report.updated + report.overwritten + report.skipped + report.failed
            assert accounting_sum == report.total, (
                f"Accounting mismatch: "
                f"{report.updated} + {report.overwritten} + {report.skipped} + {report.failed} "
                f"= {accounting_sum} != total ({report.total})"
            )

            # Invariant 2: Exactly one outcome per candidate (no duplicates, no missing)
            assert len(report.entries) == report.total, (
                f"Expected exactly {report.total} EntryOutcome records, "
                f"got {len(report.entries)}"
            )

            # Verify no duplicate entry IDs in outcomes
            outcome_ids = [eo.id for eo in report.entries]
            assert len(outcome_ids) == len(set(outcome_ids)), (
                f"Duplicate entry IDs in outcomes: {outcome_ids}"
            )

            # Verify every candidate has an outcome
            candidate_ids = {row["id"] for row in entry_rows}
            outcome_id_set = set(outcome_ids)
            assert candidate_ids == outcome_id_set, (
                f"Candidate IDs {candidate_ids} != outcome IDs {outcome_id_set}"
            )

            # Invariant 3: Every outcome status is one of the valid values
            for eo in report.entries:
                assert eo.status in _VALID_STATUSES, (
                    f"Entry {eo.id} ({eo.title!r}) has invalid status: {eo.status!r}. "
                    f"Must be one of {_VALID_STATUSES}"
                )

            # Cross-check: count statuses in entries list matches the report counters
            status_counts = {"updated": 0, "overwritten": 0, "skipped": 0, "failed": 0}
            for eo in report.entries:
                status_counts[eo.status] += 1

            assert status_counts["updated"] == report.updated, (
                f"updated count mismatch: entries say {status_counts['updated']}, "
                f"report says {report.updated}"
            )
            assert status_counts["overwritten"] == report.overwritten, (
                f"overwritten count mismatch: entries say {status_counts['overwritten']}, "
                f"report says {report.overwritten}"
            )
            assert status_counts["skipped"] == report.skipped, (
                f"skipped count mismatch: entries say {status_counts['skipped']}, "
                f"report says {report.skipped}"
            )
            assert status_counts["failed"] == report.failed, (
                f"failed count mismatch: entries say {status_counts['failed']}, "
                f"report says {report.failed}"
            )
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Feature: install-folder-library, Property 24: Progress never exceeds the run and finishes at the total
# ---------------------------------------------------------------------------

from monocle.install_artwork import progress


@given(entries=_entries_strategy, overwrite=st.booleans())
@settings(max_examples=100, deadline=None)
def test_progress_never_exceeds_run_and_finishes_at_total(
    entries: list, overwrite: bool
) -> None:
    """Property 24: Progress never exceeds the run and finishes at the total.

    1. Before run_fetch: progress()["running"] is False
    2. During the run: completed never exceeds total
    3. After run_fetch: progress()["running"] is False and completed == total == len(candidates)

    **Validates: Requirements 5.5**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        conn, entry_rows = _make_db_and_dirs(entries, tmp_dir)

        # 1. Before run: progress shows not running
        pre = progress()
        assert pre["running"] is False, (
            f"Expected running=False before run, got {pre['running']}"
        )

        # Track mid-run progress readings
        mid_run_readings: list[dict] = []

        # Wrap _process_entry to capture progress mid-flight
        original_process_entry = _process_entry

        def capturing_process_entry(*args, **kwargs):
            # Read progress while the run is active
            snap = progress()
            mid_run_readings.append(snap)
            return original_process_entry(*args, **kwargs)

        try:
            with (
                patch("monocle.install_artwork.igdb.post_raw", side_effect=_mock_igdb_post_raw),
                patch("monocle.install_artwork._process_entry", side_effect=capturing_process_entry),
                patch("monocle.install_artwork._limiter.acquire"),
            ):
                report = run_fetch(conn, overwrite)

            # 3. After run: progress shows not running, completed == total
            post = progress()
            assert post["running"] is False, (
                f"Expected running=False after run, got {post['running']}"
            )
            assert post["completed"] == post["total"], (
                f"After run, completed ({post['completed']}) != total ({post['total']})"
            )
            assert post["total"] == len(entries), (
                f"After run, total ({post['total']}) != len(candidates) ({len(entries)})"
            )

            # 2. During the run: completed never exceeds total
            for i, snap in enumerate(mid_run_readings):
                assert snap["running"] is True, (
                    f"Mid-run reading {i}: expected running=True, got {snap['running']}"
                )
                assert snap["completed"] <= snap["total"], (
                    f"Mid-run reading {i}: completed ({snap['completed']}) > "
                    f"total ({snap['total']})"
                )
                assert snap["total"] == len(entries), (
                    f"Mid-run reading {i}: total ({snap['total']}) != "
                    f"len(candidates) ({len(entries)})"
                )

        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Feature: install-folder-library, Property 34: Rate-limit retries are bounded and increasing
# ---------------------------------------------------------------------------

# Strategy: number of consecutive 429 responses before a success (or exhaustion)
# Range: 0 means the first call succeeds immediately, up to MAX_429_RETRIES+1 means
# all retries are exhausted (the function makes at most 1 + MAX_429_RETRIES = 4 calls).
_num_429s_before_success = st.integers(min_value=0, max_value=MAX_429_RETRIES + 1)


@given(num_429s=_num_429s_before_success)
@settings(max_examples=100)
def test_rate_limit_retries_bounded_and_increasing(num_429s: int) -> None:
    """Property 34: Rate-limit retries are bounded and increasing.

    1. At most MAX_429_RETRIES (3) retries are attempted
    2. Retry waits are increasing: 1s, 2s, 3s
    3. If a retry succeeds, the entry continues with its natural outcome (AC 7.7)
    4. If all retries fail (429 exhausted), the reason is "IGDB rate limit exceeded" (AC 7.10)

    **Validates: Requirements 7.6, 7.7, 7.10**
    """
    # Track sleep durations to verify increasing waits
    sleep_durations: list[float] = []

    mock_clock = MagicMock()
    mock_clock.now.return_value = 0.0

    def record_sleep(seconds: float) -> None:
        sleep_durations.append(seconds)

    mock_clock.sleep.side_effect = record_sleep

    # Mock igdb.post_raw: returns 429 for the first `num_429s` calls,
    # then returns 200 (success) on the next call.
    # If num_429s > MAX_429_RETRIES, the function will exhaust retries before
    # reaching the success response.
    call_counter = {"n": 0}

    def mock_post_raw(*args, **kwargs):
        call_counter["n"] += 1
        current_call = call_counter["n"]

        if current_call <= num_429s:
            # Return 429 (rate limited)
            resp = MagicMock()
            resp.status_code = 429
            resp.json.return_value = {}
            return resp
        else:
            # Return 200 with empty matches (natural outcome)
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = []
            return resp

    with (
        patch("monocle.install_artwork.igdb.post_raw", side_effect=mock_post_raw),
        patch("monocle.install_artwork._clock", mock_clock),
        patch("monocle.install_artwork._limiter.acquire"),
    ):
        result_resp, result_reason = _igdb_request("games", "test body")

    # --- Property 1 (AC 7.6): At most MAX_429_RETRIES retries (sleeps) ---
    assert len(sleep_durations) <= MAX_429_RETRIES, (
        f"Expected at most {MAX_429_RETRIES} retries, but got {len(sleep_durations)} sleeps"
    )

    # --- Property 2: Retry waits are increasing: 1s, 2s, 3s ---
    if len(sleep_durations) > 0:
        expected_waits = list(range(1, len(sleep_durations) + 1))
        assert sleep_durations == expected_waits, (
            f"Expected increasing waits {expected_waits}, got {sleep_durations}"
        )
        # Also verify strictly increasing
        for i in range(1, len(sleep_durations)):
            assert sleep_durations[i] > sleep_durations[i - 1], (
                f"Sleep durations not strictly increasing: {sleep_durations}"
            )

    if num_429s <= MAX_429_RETRIES:
        # --- Property 3 (AC 7.7): Retry succeeds → natural outcome ---
        # The function retried num_429s times, then got 200.
        # It should return the successful response.
        assert result_resp is not None, (
            f"Expected successful response after {num_429s} retries, got None"
        )
        assert result_resp.status_code == 200
        assert result_reason is None

        # Number of sleeps equals number of 429s encountered before success
        # (the last 429 before the successful attempt triggers a sleep,
        # but the initial attempt that gets 429 at attempt=0 triggers sleep(1))
        # Looking at _igdb_request: sleep happens when attempt < MAX_429_RETRIES
        # and the response was 429. The sleep duration is attempt + 1.
        # With num_429s consecutive 429s:
        # - attempt 0 → 429 → sleep(1) if 0 < MAX_429_RETRIES
        # - attempt 1 → 429 → sleep(2) if 1 < MAX_429_RETRIES
        # - attempt 2 → 429 → sleep(3) if 2 < MAX_429_RETRIES
        # - attempt 3 → 429 → no sleep (attempt == MAX_429_RETRIES), return exhausted
        # But we get success after num_429s, so for the success case:
        assert len(sleep_durations) == num_429s, (
            f"Expected {num_429s} sleeps before success, got {len(sleep_durations)}"
        )
    else:
        # --- Property 4 (AC 7.10): All retries exhausted ---
        assert result_resp is None, (
            "Expected None response when all retries exhausted"
        )
        assert result_reason == "IGDB rate limit exceeded", (
            f"Expected 'IGDB rate limit exceeded', got: {result_reason!r}"
        )

        # All MAX_429_RETRIES sleeps occurred
        assert len(sleep_durations) == MAX_429_RETRIES, (
            f"Expected exactly {MAX_429_RETRIES} sleeps when exhausted, "
            f"got {len(sleep_durations)}"
        )


# ---------------------------------------------------------------------------
# Feature: install-folder-library, Property 13: Only one scan or artwork run proceeds at a time
# ---------------------------------------------------------------------------

import threading

from monocle.install_folders import ScanInProgress, scan_all, _scan_lock
from monocle.install_artwork import FetchInProgress, _fetch_lock, _state
import pytest


class TestSingleFlightScanAndFetch:
    """Property 13: Only one scan or artwork run proceeds at a time.

    These are deterministic unit tests verifying the single-flight mechanism:
    1. While _scan_lock is held, calling scan_all raises ScanInProgress (AC 2.14)
    2. While _state["running"] is True, calling run_fetch raises FetchInProgress (AC 5.9)

    **Validates: Requirements 2.14, 5.9**
    """

    def test_single_flight_scan_raises_when_lock_held(self) -> None:
        """While _scan_lock is held, calling scan_all raises ScanInProgress (AC 2.14)."""
        # Acquire the scan lock (simulating an in-progress scan)
        acquired = _scan_lock.acquire(blocking=False)
        assert acquired, "_scan_lock should be acquirable in a clean state"

        try:
            # Create a minimal in-memory DB (not important - we shouldn't reach scanning)
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
            conn.executescript(schema_sql)

            # Attempting scan_all while the lock is held must raise ScanInProgress
            with pytest.raises(ScanInProgress):
                scan_all(conn)

            conn.close()
        finally:
            _scan_lock.release()

    def test_single_flight_fetch_raises_when_running(self) -> None:
        """While _state["running"] is True, calling run_fetch raises FetchInProgress (AC 5.9)."""
        # Simulate a run already in progress by setting the state flag
        with _fetch_lock:
            original_running = _state["running"]
            _state["running"] = True

        try:
            # Create a minimal in-memory DB (not important - we shouldn't reach pipeline)
            conn = sqlite3.connect(":memory:")
            conn.row_factory = sqlite3.Row
            schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
            conn.executescript(schema_sql)

            # Attempting run_fetch while running is True must raise FetchInProgress
            with pytest.raises(FetchInProgress):
                run_fetch(conn, overwrite=False)

            conn.close()
        finally:
            # Restore original state
            with _fetch_lock:
                _state["running"] = original_running


# ---------------------------------------------------------------------------
# Feature: install-folder-library, Property 25: A completed run rescans and survives rescan failure
# ---------------------------------------------------------------------------


# Strategy: entries where at least one will succeed (icons_written > 0)
# Each entry has a "succeeds" flag determining if _process_entry returns None (success) or a reason (failure)
_rescan_entry_spec = st.fixed_dictionaries(
    {
        "title": st.text(
            alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ",
            min_size=3,
            max_size=30,
        ),
        "succeeds": st.booleans(),
    }
)

# At least one entry must succeed so icons_written > 0
_rescan_entries_strategy = st.lists(
    _rescan_entry_spec, min_size=1, max_size=8
).filter(lambda entries: any(e["succeeds"] for e in entries))


@given(entries=_rescan_entries_strategy, rescan_fails=st.booleans())
@settings(max_examples=100, deadline=None)
def test_post_run_rescan(entries: list, rescan_fails: bool) -> None:
    """Property 25: A completed run rescans and survives rescan failure.

    Case 1: When icons are written, scan_all is called.
    Case 2: When rescan fails, report.rescan_ok = False and report.rescan_error is set,
            but the counts (updated, overwritten, skipped, failed) are preserved.

    **Validates: Requirements 5.8, 5.11**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        # Build entries - all without icons so they are selected (overwrite=False)
        db_entries = [{"title": e["title"], "has_icon": False} for e in entries]
        conn, entry_rows = _make_db_and_dirs(db_entries, tmp_dir)

        # Build a _process_entry mock that returns None (success) or a reason
        # based on the entry spec
        entry_paths = [row["path"] for row in entry_rows]
        call_index = {"n": 0}

        def mock_process_entry(entry_path, entry_title, had_icon):
            idx = call_index["n"]
            call_index["n"] += 1
            if idx < len(entries) and entries[idx]["succeeds"]:
                return None  # success → icon written
            return "simulated failure"

        # Count expected outcomes
        expected_updated = sum(1 for e in entries if e["succeeds"])
        expected_failed = sum(1 for e in entries if not e["succeeds"])

        rescan_exception = RuntimeError("disk error during rescan")

        try:
            with patch(
                "monocle.install_artwork._process_entry",
                side_effect=mock_process_entry,
            ) as mock_pe, patch(
                "monocle.install_artwork.scan_all"
            ) as mock_scan_all:
                # Configure scan_all to raise if rescan_fails, else succeed
                if rescan_fails:
                    mock_scan_all.side_effect = rescan_exception
                else:
                    mock_scan_all.return_value = None

                report = run_fetch(conn, overwrite=False)

            # --- Case 1 (AC 5.8): icons_written > 0 → scan_all is called ---
            mock_scan_all.assert_called_once_with(conn)

            # --- Verify the counts are preserved regardless of rescan outcome ---
            assert report.updated == expected_updated, (
                f"Expected updated={expected_updated}, got {report.updated}"
            )
            assert report.failed == expected_failed, (
                f"Expected failed={expected_failed}, got {report.failed}"
            )
            assert report.total == len(entries), (
                f"Expected total={len(entries)}, got {report.total}"
            )
            assert report.skipped == 0, (
                f"Expected skipped=0 (all entries selected), got {report.skipped}"
            )

            # Accounting invariant holds
            accounting_sum = report.updated + report.overwritten + report.skipped + report.failed
            assert accounting_sum == report.total, (
                f"Accounting mismatch: {accounting_sum} != {report.total}"
            )

            if rescan_fails:
                # --- Case 2 (AC 5.11): rescan failure is captured ---
                assert report.rescan_ok is False, (
                    "Expected rescan_ok=False when rescan fails"
                )
                assert report.rescan_error is not None, (
                    "Expected rescan_error to be set when rescan fails"
                )
                assert len(report.rescan_error) > 0, (
                    "Expected rescan_error to be non-empty"
                )
            else:
                # Rescan succeeded
                assert report.rescan_ok is True, (
                    "Expected rescan_ok=True when rescan succeeds"
                )
                assert report.rescan_error is None, (
                    "Expected rescan_error=None when rescan succeeds"
                )
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Feature: install-folder-library, Property 35: Failures are isolated and re-selectable
# ---------------------------------------------------------------------------

# Strategy: mix of entries, some will succeed (IGDB returns a match) and some
# will fail (IGDB returns empty matches). We use a boolean flag to decide.
# Titles use letters only (min 4 chars) so derive_search_title produces a
# viable search string with high self-similarity (score == 1.0).
_isolation_entry_spec = st.fixed_dictionaries(
    {
        "title": st.text(
            alphabet="abcdefghijklmnopqrstuvwxyz",
            min_size=4,
            max_size=20,
        ).filter(lambda t: len(derive_search_title(t)) >= 2),
        "will_succeed": st.booleans(),
    }
)

_isolation_entries_strategy = st.lists(
    _isolation_entry_spec, min_size=2, max_size=6
).filter(
    # Ensure at least one succeeds and at least one fails, and titles are unique
    lambda entries: (
        any(e["will_succeed"] for e in entries)
        and any(not e["will_succeed"] for e in entries)
        and len({e["title"] for e in entries}) == len(entries)
    )
)

# A minimal valid PNG (1x1 pixel, fully valid)
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n"  # PNG signature
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02"
    b"\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx"
    b"\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@given(entries=_isolation_entries_strategy)
@settings(max_examples=100, deadline=None)
def test_failure_isolation(entries: list) -> None:
    """Property 35: Failures are isolated and re-selectable.

    When some entries fail (IGDB returns empty matches) and some succeed
    (IGDB returns a match with a valid cover), the Artwork_Fetcher:
    1. Both successful and failed entries appear in the report
    2. Failed entries don't prevent successful entries from being written
    3. Failed entries retain their original icon_file = NULL in the DB after the run

    **Validates: Requirements 7.9, 7.12**
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        # Build entries all without icons (so they are all selected)
        db_entries = [{"title": e["title"], "has_icon": False} for e in entries]
        conn, entry_rows = _make_db_and_dirs(db_entries, tmp_dir)

        # Build a lookup from title -> will_succeed (titles are unique per filter)
        title_to_succeed = {e["title"]: e["will_succeed"] for e in entries}
        # Also build title -> entry row for later verification
        title_to_row = {row["title"]: row for row in entry_rows}

        def mock_post_raw(endpoint: str, body: str):
            """Mock igdb.post_raw: entries that should succeed get a matching
            game with covers; entries that should fail get empty matches.

            We identify which entry is being processed by extracting the
            search title from the request body.
            """
            mock_resp = MagicMock()

            if "covers" in endpoint or "where game" in body:
                # Covers request for a succeeding entry
                mock_resp.status_code = 200
                mock_resp.json.return_value = [
                    {"image_id": "testimg", "width": 300, "height": 400}
                ]
                return mock_resp

            # This is a search request - determine which entry by matching
            # the search body against known titles
            should_succeed = False
            for title, will_succeed in title_to_succeed.items():
                search_title = derive_search_title(title)
                if search_title in body:
                    should_succeed = will_succeed
                    if will_succeed:
                        # Return a match whose name == search_title → similarity 1.0
                        mock_resp.status_code = 200
                        mock_resp.json.return_value = [
                            {"id": 9999, "name": search_title, "cover": 123}
                        ]
                        return mock_resp
                    break

            # Failing entry: return empty matches → "no match found"
            mock_resp.status_code = 200
            mock_resp.json.return_value = []
            return mock_resp

        def mock_requests_get(*args, **kwargs):
            """Mock requests.get to return valid PNG data for successful entries."""
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.headers = {"Content-Length": str(len(_MINIMAL_PNG))}
            mock_resp.iter_content = MagicMock(return_value=[_MINIMAL_PNG])
            mock_resp.close = MagicMock()
            return mock_resp

        try:
            with (
                patch("monocle.install_artwork.igdb.post_raw", side_effect=mock_post_raw),
                patch("monocle.install_artwork.requests.get", side_effect=mock_requests_get),
                patch("monocle.install_artwork._limiter.acquire"),
                patch("monocle.install_artwork.scan_all"),
            ):
                report = run_fetch(conn, overwrite=False)

            # --- Assertion 1: Both successful and failed entries appear in the report ---
            assert len(report.entries) == len(entries), (
                f"Expected {len(entries)} outcomes in report, got {len(report.entries)}"
            )
            assert report.total == len(entries), (
                f"Expected total={len(entries)}, got total={report.total}"
            )

            # There should be both updated entries and failed entries
            assert report.failed > 0, (
                f"Expected at least 1 failed entry, got failed={report.failed}"
            )
            assert report.updated > 0 or report.overwritten > 0, (
                f"Expected at least 1 successful entry (updated or overwritten), "
                f"got updated={report.updated}, overwritten={report.overwritten}"
            )

            # --- Assertion 2: Failed entries don't prevent successful entries from being written ---
            # Check that entries expected to succeed have an Icon file on disk
            for title, will_succeed in title_to_succeed.items():
                if will_succeed:
                    row = title_to_row[title]
                    entry_path = Path(row["path"])
                    icon_files = [
                        f for f in entry_path.iterdir()
                        if f.name.lower() in ("icon.png", "icon.jpg")
                    ]
                    assert len(icon_files) > 0, (
                        f"Entry '{title}' was expected to succeed but no Icon file "
                        f"was written at {entry_path}"
                    )

            # --- Assertion 3: Failed entries retain icon_file = NULL in the DB ---
            for title, will_succeed in title_to_succeed.items():
                if not will_succeed:
                    row = title_to_row[title]
                    entry_id = row["id"]
                    db_row = conn.execute(
                        "SELECT icon_file FROM install_entries WHERE id = ?",
                        (entry_id,),
                    ).fetchone()
                    # icon_file should still be NULL (unchanged from the initial state)
                    icon_val = db_row[0] if db_row else "ROW_MISSING"
                    assert icon_val is None, (
                        f"Failed entry '{title}' (id={entry_id}) should have "
                        f"icon_file=NULL but got icon_file={icon_val!r}"
                    )

            # Also confirm the report includes failure reasons for failed entries
            # and the fetch report is returned as a successful response (AC 7.12)
            failed_outcomes = [o for o in report.entries if o.status == "failed"]
            for outcome in failed_outcomes:
                assert outcome.reason is not None, (
                    f"Failed entry '{outcome.title}' has no reason in the report"
                )
                assert len(outcome.reason) > 0, (
                    f"Failed entry '{outcome.title}' has an empty reason"
                )

        finally:
            conn.close()
