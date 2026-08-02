# Feature: install-folder-library, Property 26: Search-title derivation is idempotent and strips the specified noise
# Feature: install-folder-library, Property 27: Match selection maximizes similarity with earliest-wins ties
# Feature: install-folder-library, Property 28: Cover selection maximizes width above the floor
# Feature: install-folder-library, Property 29: Written icon name matches the sniffed content type
# Feature: install-folder-library, Property 30: Icon writes are atomic and side-effect free
# Feature: install-folder-library, Property 31: The IGDB request rate stays within the limit without dropping requests
"""Property-based tests for install_artwork pure helpers."""

import re
from pathlib import Path
from unittest.mock import patch

from hypothesis import given, settings
from hypothesis import strategies as st

from monocle.install_artwork import (
    MIN_COVER_WIDTH,
    RateLimiter,
    derive_search_title,
    icon_target_name,
    select_cover,
    select_match,
    similarity,
    sniff_image_kind,
    write_icon_atomic,
)


# Strategy: titles with embedded brackets, version tokens, underscores, hyphens, periods
_TITLE_ALPHABET = (
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    "()[]{}v_-. "
)

_title_strategy = st.text(
    alphabet=_TITLE_ALPHABET,
    min_size=0,
    max_size=120,
)


@given(title=_title_strategy)
@settings(max_examples=100)
def test_search_title_idempotent_and_strips_noise(title: str) -> None:
    """Property 26: Search-title derivation is idempotent and strips the specified noise.

    **Validates: Requirements 6.1**
    """
    result = derive_search_title(title)

    # 1. Idempotence: applying the transformation again yields the same value
    assert derive_search_title(result) == result

    # 2. Noise stripping checks on the result:

    # No bracket segments (...), [...], {...}
    assert re.search(r"\([^)]*\)", result) is None, "result contains (...) segment"
    assert re.search(r"\[[^\]]*\]", result) is None, "result contains [...] segment"
    assert re.search(r"\{[^}]*\}", result) is None, "result contains {...} segment"

    # No version tokens matching v\d (preceded by non-alphanumeric or start)
    assert re.search(r"(?<![a-z0-9])v\d", result) is None, "result contains version token"

    # No underscores, hyphens, or periods (they should be replaced by spaces)
    assert "_" not in result, "result contains underscore"
    assert "-" not in result, "result contains hyphen"
    assert "." not in result, "result contains period"

    # No consecutive spaces
    assert "  " not in result, "result contains consecutive spaces"

    # No leading/trailing whitespace
    assert result == result.strip(), "result has leading/trailing whitespace"

    # All lower-case
    assert result == result.lower(), "result is not all lower-case"


# --- Property 27: Match selection maximizes similarity with earliest-wins ties ---

_match_name_strategy = st.text(
    alphabet=_TITLE_ALPHABET,
    min_size=1,
    max_size=60,
)

_match_strategy = st.fixed_dictionaries(
    {"name": _match_name_strategy, "id": st.integers(min_value=1, max_value=100_000)}
)


@given(
    raw_title=st.text(alphabet=_TITLE_ALPHABET, min_size=1, max_size=80),
    matches=st.lists(_match_strategy, min_size=1, max_size=5),
)
@settings(max_examples=100)
def test_match_selection_maximizes_similarity_earliest_wins(
    raw_title: str, matches: list[dict]
) -> None:
    """Property 27: Match selection maximizes similarity with earliest-wins ties.

    **Validates: Requirements 6.2**
    """
    search_title = derive_search_title(raw_title)

    result = select_match(matches, search_title)

    # select_match should never return None for a non-empty list
    assert result is not None

    selected_match, selected_score = result

    # Independently compute expected: for each match compute similarity, pick highest, earliest wins
    scores = [
        similarity(derive_search_title(m["name"]), search_title) for m in matches
    ]

    # The selected score must equal the maximum score
    max_score = max(scores)
    assert selected_score == max_score

    # The selected match must be the earliest one achieving that max score
    for i, (m, s) in enumerate(zip(matches, scores)):
        if s == max_score:
            assert selected_match is m, (
                f"Expected earliest match at index {i} with score {max_score}, "
                f"but got a different match"
            )
            break


@given(raw_title=st.text(alphabet=_TITLE_ALPHABET, min_size=1, max_size=80))
@settings(max_examples=100)
def test_match_selection_returns_none_for_empty_list(raw_title: str) -> None:
    """Property 27 (empty case): select_match returns None for empty input.

    **Validates: Requirements 6.2**
    """
    search_title = derive_search_title(raw_title)
    result = select_match([], search_title)
    assert result is None



# --- Property 28: Cover selection maximizes width above the floor -----------

_cover_strategy = st.fixed_dictionaries(
    {
        "image_id": st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=4, max_size=10),
        "width": st.integers(min_value=100, max_value=2000),
        "height": st.integers(min_value=100, max_value=2000),
    }
)


@given(covers=st.lists(_cover_strategy, min_size=1, max_size=5))
@settings(max_examples=100)
def test_cover_selection_maximizes_width_above_floor(covers: list[dict]) -> None:
    """Property 28: Cover selection maximizes width above the floor.

    select_cover returns the widest cover whose width >= MIN_COVER_WIDTH (264),
    or None when no cover meets the minimum.

    **Validates: Requirements 6.3, 6.11**
    """
    result = select_cover(covers)

    # Determine eligible covers independently
    eligible = [c for c in covers if c["width"] >= MIN_COVER_WIDTH]

    if not eligible:
        # No cover meets the minimum width → result must be None (AC 6.11)
        assert result is None, (
            f"Expected None when no cover has width >= {MIN_COVER_WIDTH}, "
            f"but got {result}"
        )
    else:
        # Result must not be None
        assert result is not None, (
            f"Expected a cover with width >= {MIN_COVER_WIDTH}, but got None"
        )

        # Result must be eligible (width >= MIN_COVER_WIDTH)
        assert result["width"] >= MIN_COVER_WIDTH, (
            f"Selected cover width {result['width']} is below minimum {MIN_COVER_WIDTH}"
        )

        # Result must be the widest among eligible covers
        max_width = max(c["width"] for c in eligible)
        assert result["width"] == max_width, (
            f"Expected widest eligible cover (width={max_width}), "
            f"but selected has width={result['width']}"
        )


@settings(max_examples=100)
@given(covers=st.lists(_cover_strategy, min_size=1, max_size=5).filter(
    lambda cs: all(c["width"] < MIN_COVER_WIDTH for c in cs)
))
def test_cover_selection_returns_none_when_all_below_floor(covers: list[dict]) -> None:
    """Property 28 (none-eligible case): select_cover returns None when every
    cover's width is below MIN_COVER_WIDTH.

    **Validates: Requirements 6.11**
    """
    result = select_cover(covers)
    assert result is None, (
        f"Expected None when all covers have width < {MIN_COVER_WIDTH}, "
        f"but got {result}"
    )


# --- Property 29: Written icon name matches the sniffed content type --------

# PNG magic bytes header
_PNG_HEADER = b"\x89PNG\r\n\x1a\n"
# JPEG magic bytes header
_JPEG_HEADER = b"\xff\xd8\xff"

# Strategy: PNG data = PNG header + random trailing bytes
_png_data_strategy = st.builds(
    lambda trail: _PNG_HEADER + trail,
    trail=st.binary(min_size=0, max_size=200),
)

# Strategy: JPEG data = JPEG header + random trailing bytes
_jpeg_data_strategy = st.builds(
    lambda trail: _JPEG_HEADER + trail,
    trail=st.binary(min_size=0, max_size=200),
)

# Strategy: Random bytes that don't start with either magic header
_random_data_strategy = st.binary(min_size=1, max_size=200).filter(
    lambda b: not b.startswith(_PNG_HEADER) and not b.startswith(_JPEG_HEADER)
)


@given(data=_png_data_strategy)
@settings(max_examples=100)
def test_icon_naming_png_magic(data: bytes) -> None:
    """Property 29: Written icon name matches the sniffed content type (PNG case).

    PNG magic bytes → sniff_image_kind returns "png" → icon_target_name returns "Icon.png"

    **Validates: Requirements 6.4, 6.5**
    """
    kind = sniff_image_kind(data)
    assert kind == "png", f"Expected 'png' for PNG header data, got {kind!r}"
    name = icon_target_name(kind)
    assert name == "Icon.png", f"Expected 'Icon.png' for kind='png', got {name!r}"


@given(data=_jpeg_data_strategy)
@settings(max_examples=100)
def test_icon_naming_jpeg_magic(data: bytes) -> None:
    """Property 29: Written icon name matches the sniffed content type (JPEG case).

    JPEG magic bytes → sniff_image_kind returns "jpeg" → icon_target_name returns "Icon.jpg"

    **Validates: Requirements 6.4, 6.5**
    """
    kind = sniff_image_kind(data)
    assert kind == "jpeg", f"Expected 'jpeg' for JPEG header data, got {kind!r}"
    name = icon_target_name(kind)
    assert name == "Icon.jpg", f"Expected 'Icon.jpg' for kind='jpeg', got {name!r}"


@given(data=_random_data_strategy)
@settings(max_examples=100)
def test_icon_naming_unrecognized_bytes(data: bytes) -> None:
    """Property 29: Written icon name matches the sniffed content type (unrecognized case).

    Arbitrary bytes not starting with PNG or JPEG magic → sniff_image_kind returns None.

    **Validates: Requirements 6.4, 6.5**
    """
    kind = sniff_image_kind(data)
    assert kind is None, f"Expected None for non-PNG/non-JPEG data, got {kind!r}"


# --- Property 30: Icon writes are atomic and side-effect free ---------------

_kind_strategy = st.sampled_from(["png", "jpeg"])
_data_strategy = st.binary(min_size=1, max_size=1000)


@given(kind=_kind_strategy, data=_data_strategy)
@settings(max_examples=100)
def test_atomic_icon_write_success(kind: str, data: bytes) -> None:
    """Property 30: Icon writes are atomic and side-effect free.

    After a successful write_icon_atomic:
    1. The target file exists with the correct content
    2. No .monocle-icon-*.tmp files remain
    3. Other files in the directory are unchanged (AC 6.7)

    **Validates: Requirements 6.6, 6.7, 7.5**
    """
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        entry_dir = Path(tmpdir) / "entry"
        entry_dir.mkdir()

        # Set up pre-existing files
        pre_existing = {
            "readme.txt": b"some readme content",
            "setup.exe": b"fake binary data here",
            "notes.md": b"# Notes\nSome notes here.",
        }
        for name, content in pre_existing.items():
            (entry_dir / name).write_bytes(content)

        # Capture state of pre-existing files before the write
        pre_state = {}
        for name in pre_existing:
            p = entry_dir / name
            pre_state[name] = p.read_bytes()

        # Perform the atomic write
        target_name = write_icon_atomic(entry_dir, kind, data)

        # 1. Target file exists with correct content
        target_path = entry_dir / target_name
        assert target_path.exists(), f"Target file {target_name} does not exist"
        assert target_path.read_bytes() == data, "Target file content mismatch"

        # Verify correct naming convention
        if kind == "png":
            assert target_name == "Icon.png"
        else:
            assert target_name == "Icon.jpg"

        # 2. No temp files remain
        temp_files = [
            f.name for f in entry_dir.iterdir()
            if f.name.startswith(".monocle-icon-") and f.name.endswith(".tmp")
        ]
        assert temp_files == [], f"Temp files left behind: {temp_files}"

        # 3. Other files are unchanged (AC 6.7)
        for name, orig_content in pre_state.items():
            p = entry_dir / name
            assert p.exists(), f"Pre-existing file {name} was deleted"
            assert p.read_bytes() == orig_content, f"Pre-existing file {name} content changed"


def test_atomic_icon_write_failure_no_temp_remains(tmp_path: Path) -> None:
    """After a simulated write failure, no temp file remains and the original
    file (if any) is unchanged (AC 7.5).

    Uses unittest.mock to simulate a write failure after the temp file is created.

    **Validates: Requirements 7.5**
    """
    entry_dir = tmp_path / "entry"
    entry_dir.mkdir()

    # Place an existing Icon.png that should not be modified
    original_content = b"original icon content"
    (entry_dir / "Icon.png").write_bytes(original_content)

    # Mock os.replace to raise an OSError, simulating a failure after temp creation
    with patch("monocle.install_artwork.os.replace", side_effect=OSError("simulated disk error")):
        raised = False
        try:
            write_icon_atomic(entry_dir, "png", b"new icon data")
        except OSError:
            raised = True

        assert raised, "Expected an OSError from write_icon_atomic"

    # No temp files should remain (write_icon_atomic cleans up on failure)
    temp_files = [
        f.name for f in entry_dir.iterdir()
        if f.name.startswith(".monocle-icon-") and f.name.endswith(".tmp")
    ]
    assert temp_files == [], f"Temp files left behind after failure: {temp_files}"

    # Original Icon.png should be unchanged
    assert (entry_dir / "Icon.png").read_bytes() == original_content, \
        "Original Icon.png was modified after failed write"


# --- Property 31: The IGDB request rate stays within the limit without dropping requests ---


class FakeClock:
    """Injectable clock that tracks time and records sleep calls for deterministic testing."""

    def __init__(self) -> None:
        self._now: float = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self._now += seconds


@given(n=st.integers(min_value=1, max_value=20))
@settings(max_examples=100)
def test_igdb_request_rate_within_limit_no_drops(n: int) -> None:
    """Property 31: The IGDB request rate stays within the limit without dropping requests.

    When N acquire() calls are made to a RateLimiter(4, 1.0):
    1. All N calls complete (none are dropped)
    2. In any rolling 1.0s window of the recorded timestamps, at most 4 timestamps exist

    **Validates: Requirements 6.8**
    """
    fake_clock = FakeClock()
    limiter = RateLimiter(4, 1.0, clock=fake_clock)

    timestamps: list[float] = []

    for _ in range(n):
        limiter.acquire()
        # Record the timestamp at which the acquire completed
        timestamps.append(fake_clock.now())
        # Advance time by a small epsilon to simulate zero-latency calls
        fake_clock._now += 1e-9

    # 1. Exactly N acquisitions completed (no drops)
    assert len(timestamps) == n, (
        f"Expected {n} acquisitions but got {len(timestamps)}"
    )

    # 2. In any rolling 1.0s window, at most 4 timestamps exist
    window = 1.0
    max_allowed = 4
    for i, t in enumerate(timestamps):
        # Count how many timestamps fall in [t, t + window)
        count = sum(1 for ts in timestamps if t <= ts < t + window)
        assert count <= max_allowed, (
            f"Found {count} requests in a 1.0s window starting at t={t:.9f}, "
            f"exceeds the limit of {max_allowed}. Timestamps: {timestamps}"
        )
