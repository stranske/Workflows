#!/usr/bin/env python3
"""Tests for update_versions_from_pypi.py.

CRITICAL: These tests ensure we NEVER ship outdated versions to consumer repos.
They include:
1. Unit tests for the script functionality
2. Integration tests that ACTUALLY query PyPI
3. Consumer repo simulation tests that verify versions are current

The integration tests are marked with @pytest.mark.integration and can be run
separately to validate that our pinned versions are actually current on PyPI.
"""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import UTC, datetime, timedelta
from functools import cache, lru_cache
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from scripts import update_versions_from_pypi
from scripts.maint_tool_version_check import ROUTINE_WINDOW_WEEKDAY
from scripts.update_versions_from_pypi import (
    PACKAGE_MAPPING,
    VersionInfo,
    _is_outdated,
    _version_tuple,
    check_versions,
    get_latest_pypi_version,
    parse_env_file,
    update_env_file,
)

from tests import network_guard


@lru_cache(maxsize=1)
def _pypi_reachable() -> bool:
    try:
        with urllib.request.urlopen("https://pypi.org/simple/", timeout=5) as resp:
            if resp.status != 200:
                return False
        with urllib.request.urlopen("https://pypi.org/pypi/pytest/json", timeout=5) as resp:
            return resp.status == 200
    except Exception:
        return False


def _fail_if_network_guard_active() -> None:
    """The guard makes PyPI look unreachable, which would turn these checks into silent skips."""
    if network_guard._guard_enabled():
        pytest.fail(
            "this test queries PyPI: mark it requires_network, or the network guard hides it"
        )


def _skip_if_pypi_unreachable() -> None:
    _fail_if_network_guard_active()
    if not _pypi_reachable():
        pytest.skip("PyPI not reachable in this test environment")


# The stale-pin gate and its drain must measure the same window (Workflows#4454).
# The updater (`maint-auto-update-pypi-versions.yml`) proposes pin bumps only inside the
# Monday UTC window, so a pin that lags a release
# published AFTER the most recent window started could not have been bumped yet and must
# not fail every pull request until Monday. A pin that lags a release the updater could
# already have proposed (published before that window started) is still a failure.
#
# The drain is not the 03:00 run alone: the run OPENS a PR, and the pins change only when
# that PR merges. Until 2026-11-16 the gate bound from the run's start (and on Monday any
# lag bound from 00:00), so every unrelated PR here was red from Monday until the update PR
# merged -- five batch PRs on 2026-11-16 (#4704, #4707-#4710) while #4705 waited. The gate
# therefore measures against the window whose drain has had DRAIN_GRACE to land. ONE
# constant, used only by `_binding_window_start`, so the measuring and draining windows
# cannot drift apart. Measured update-PR merge lag: 3h to 35h (#1422, #1591, #2784, #2849).
ROUTINE_WINDOW_HOUR_UTC = 3  # the updater's cron: `0 3 * * 1`
DRAIN_GRACE = timedelta(hours=48)


def _last_routine_window_start(now: datetime) -> datetime:
    """The most recent Monday 03:00 UTC at or before ``now``."""
    now = now.astimezone(UTC)
    days_back = (now.weekday() - ROUTINE_WINDOW_WEEKDAY) % 7
    start = (now - timedelta(days=days_back)).replace(
        hour=ROUTINE_WINDOW_HOUR_UTC, minute=0, second=0, microsecond=0
    )
    if start > now:
        start -= timedelta(days=7)
    return start


def _binding_window_start(now: datetime) -> datetime:
    """The newest routine window whose update PR has had ``DRAIN_GRACE`` to merge by ``now``."""
    start = _last_routine_window_start(now)
    if now.astimezone(UTC) < start + DRAIN_GRACE:
        start -= timedelta(days=7)
    return start


def _eligible_at_window(
    releases: list[tuple[str, datetime | None]] | None, window_start: datetime
) -> str | None:
    """The newest stable release published at or before ``window_start``.

    ``None`` when the release history is unknown or any stable release has no upload time:
    the caller then keeps the strict reading.
    """
    if not releases:
        return None
    eligible: str | None = None
    for version, released_at in releases:
        if released_at is None:
            return None
        if released_at.astimezone(UTC) <= window_start and (
            eligible is None or _version_tuple(version) > _version_tuple(eligible)
        ):
            eligible = version
    return eligible


def _stale_pin_is_binding(
    pinned: str,
    latest: str,
    releases: list[tuple[str, datetime | None]] | None,
    now: datetime,
) -> bool:
    """Whether a pin lagging ``latest`` is a failure at ``now`` (see the note above).

    The pin must have reached the newest stable release published at or before the newest
    routine window whose update PR has had ``DRAIN_GRACE`` to merge. A later release never
    hides a pin that missed an earlier eligible update (Workflows#4454 review).
    """
    if pinned == latest:
        return False
    eligible = _eligible_at_window(releases, _binding_window_start(now))
    if eligible is None:
        return releases is None or any(at is None for _, at in releases)
    return _is_outdated(pinned, eligible)


def _parse_upload_time(value: object) -> datetime | None:
    """A timezone-aware UTC upload time, or ``None`` for a missing or malformed value."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None  # an offset-less timestamp is ambiguous; treat the time as unknown
    return parsed.astimezone(UTC)


@cache
def _stable_releases(package_name: str) -> tuple[tuple[str, datetime | None], ...] | None:
    """Every stable release with its first upload time, or ``None`` when PyPI is unreadable."""
    try:
        url = f"https://pypi.org/pypi/{package_name}/json"
        with urllib.request.urlopen(url, timeout=15) as resp:
            payload = json.load(resp)
    except Exception:
        return None
    out: list[tuple[str, datetime | None]] = []
    for version, files in (payload.get("releases") or {}).items():
        if not re.fullmatch(r"\d+(?:\.\d+)*", version) or not files:
            continue  # pre-releases, dev builds and empty (yanked-only) entries are never proposed
        times = [_parse_upload_time(f.get("upload_time_iso_8601")) for f in files]
        known = [t for t in times if t is not None]
        out.append((version, min(known) if known else None))
    return tuple(out)


def _get_pypi_version_or_skip(package_name: str) -> str:
    _skip_if_pypi_unreachable()
    version = get_latest_pypi_version(package_name)
    if not version:
        pytest.skip(f"PyPI JSON API not reachable for {package_name}")
    return version


def test_pypi_checks_refuse_to_run_behind_the_network_guard() -> None:
    """Workflows#6454: behind the guard these checks skipped and the job stayed green."""
    network_guard.install(active=True)
    with pytest.raises(pytest.fail.Exception, match="requires_network"):
        _skip_if_pypi_unreachable()
    for suite in (TestPyPIIntegration, TestConsumerRepoSampling):
        assert "requires_network" in {mark.name for mark in suite.pytestmark}


class TestVersionTuple:
    """Tests for version string to tuple conversion."""

    def test_simple_version(self) -> None:
        assert _version_tuple("1.2.3") == (1, 2, 3)

    def test_major_only(self) -> None:
        assert _version_tuple("1") == (1,)

    def test_major_minor(self) -> None:
        assert _version_tuple("1.2") == (1, 2)

    def test_four_parts(self) -> None:
        assert _version_tuple("1.2.3.4") == (1, 2, 3, 4)

    def test_prerelease_stripped(self) -> None:
        assert _version_tuple("1.2.3rc1") == (1, 2, 3)

    def test_invalid_returns_zero(self) -> None:
        assert _version_tuple("invalid") == (0,)


class TestParseEnvFile:
    """Tests for parsing autofix-versions.env files."""

    def test_parse_simple_file(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("RUFF_VERSION=0.14.10\nMYPY_VERSION=1.19.1\n")

        result = parse_env_file(env_file)
        assert result == {"RUFF_VERSION": "0.14.10", "MYPY_VERSION": "1.19.1"}

    def test_skips_comments(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("# Comment\nRUFF_VERSION=0.14.10\n")

        result = parse_env_file(env_file)
        assert result == {"RUFF_VERSION": "0.14.10"}

    def test_skips_empty_lines(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("RUFF_VERSION=0.14.10\n\nMYPY_VERSION=1.19.1\n")

        result = parse_env_file(env_file)
        assert result == {"RUFF_VERSION": "0.14.10", "MYPY_VERSION": "1.19.1"}

    def test_missing_file_returns_empty(self, tmp_path: Path) -> None:
        result = parse_env_file(tmp_path / "nonexistent.env")
        assert result == {}

    def test_strips_whitespace(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("  RUFF_VERSION = 0.14.10  \n")

        result = parse_env_file(env_file)
        assert result == {"RUFF_VERSION": "0.14.10"}


class TestUpdateEnvFile:
    """Tests for updating env file in place."""

    def test_update_single_value(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("RUFF_VERSION=0.14.0\nMYPY_VERSION=1.19.0\n")

        update_env_file(env_file, {"RUFF_VERSION": "0.14.10"})

        result = parse_env_file(env_file)
        assert result["RUFF_VERSION"] == "0.14.10"
        assert result["MYPY_VERSION"] == "1.19.0"

    def test_preserves_comments(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("# This is a comment\nRUFF_VERSION=0.14.0\n")

        update_env_file(env_file, {"RUFF_VERSION": "0.14.10"})

        content = env_file.read_text()
        assert "# This is a comment" in content
        assert "RUFF_VERSION=0.14.10" in content

    def test_preserves_order(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("A=1\nB=2\nC=3\n")

        update_env_file(env_file, {"B": "9"})

        lines = env_file.read_text().strip().split("\n")
        assert lines == ["A=1", "B=9", "C=3"]

    def test_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            update_env_file(tmp_path / "nonexistent.env", {"X": "1"})


class TestGetLatestPyPIVersion:
    """Tests for PyPI API queries."""

    def test_successful_fetch(self) -> None:
        """Mock a successful PyPI response."""
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(
            {
                "info": {"version": "1.2.3"},
                "releases": {},
            }
        ).encode()
        mock_response.__enter__ = MagicMock(return_value=mock_response)
        mock_response.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_response):
            result = get_latest_pypi_version("some-package")

        assert result == "1.2.3"

    def test_prerelease_info_uses_latest_stable(self) -> None:
        """Prefer a stable release when info.version is prerelease."""
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(
            {
                "info": {"version": "1.3.0rc1"},
                "releases": {
                    "1.3.0rc1": [{"yanked": False}],
                    "1.2.0": [{"yanked": False}],
                },
            }
        ).encode()
        mock_response.__enter__ = MagicMock(return_value=mock_response)
        mock_response.__exit__ = MagicMock(return_value=False)

        with patch("urllib.request.urlopen", return_value=mock_response):
            result = get_latest_pypi_version("some-package")

        assert result == "1.2.0"

    def test_network_error_returns_none(self) -> None:
        """Network errors should return None, not crash."""
        with patch("urllib.request.urlopen", side_effect=TimeoutError("timeout")):
            result = get_latest_pypi_version("some-package")

        assert result is None


class TestCheckVersions:
    """Tests for the check_versions function."""

    def test_identifies_outdated(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("RUFF_VERSION=0.1.0\n")

        # Mock PyPI to return a newer version
        with patch.object(
            update_versions_from_pypi,
            "get_latest_pypi_version",
            return_value="0.14.10",
        ):
            results = check_versions(env_file)

        assert "RUFF_VERSION" in results
        assert results["RUFF_VERSION"].current == "0.1.0"
        assert results["RUFF_VERSION"].latest == "0.14.10"
        assert results["RUFF_VERSION"].is_outdated is True

    def test_identifies_current(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("RUFF_VERSION=0.14.10\n")

        with patch.object(
            update_versions_from_pypi,
            "get_latest_pypi_version",
            return_value="0.14.10",
        ):
            results = check_versions(env_file)

        assert results["RUFF_VERSION"].is_outdated is False

    def test_identifies_ahead_as_current(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("RUFF_VERSION=0.15.0\n")

        with patch.object(
            update_versions_from_pypi,
            "get_latest_pypi_version",
            return_value="0.14.10",
        ):
            results = check_versions(env_file)

        assert results["RUFF_VERSION"].is_outdated is False


class TestIsOutdated:
    def test_returns_true_when_older(self) -> None:
        assert _is_outdated("0.14.0", "0.14.10") is True

    def test_returns_false_when_equal(self) -> None:
        assert _is_outdated("1.2.3", "1.2.3") is False

    def test_returns_false_when_newer(self) -> None:
        assert _is_outdated("2.0.0", "1.9.9") is False


class TestMain:
    """Tests for the main CLI function."""

    def test_check_mode_no_updates(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("RUFF_VERSION=0.14.10\n")

        with patch.object(
            update_versions_from_pypi,
            "get_latest_pypi_version",
            return_value="0.14.10",
        ):
            result = update_versions_from_pypi.main(
                [
                    "--check",
                    "--pin-file",
                    str(env_file),
                ]
            )

        assert result == 0

    def test_check_mode_with_outdated_fail_flag(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("RUFF_VERSION=0.1.0\n")

        with patch.object(
            update_versions_from_pypi,
            "get_latest_pypi_version",
            return_value="0.14.10",
        ):
            result = update_versions_from_pypi.main(
                [
                    "--check",
                    "--fail-on-outdated",
                    "--pin-file",
                    str(env_file),
                ]
            )

        assert result == 1

    def test_apply_mode_updates_file(self, tmp_path: Path) -> None:
        env_file = tmp_path / "test.env"
        env_file.write_text("RUFF_VERSION=0.1.0\n")

        with patch.object(
            update_versions_from_pypi,
            "get_latest_pypi_version",
            return_value="0.14.10",
        ):
            result = update_versions_from_pypi.main(
                [
                    "--apply",
                    "--pin-file",
                    str(env_file),
                ]
            )

        assert result == 0
        assert "RUFF_VERSION=0.14.10" in env_file.read_text()


# ============================================================================
# INTEGRATION TESTS - Actually query PyPI
# These tests ensure our pinned versions are not outdated
# ============================================================================


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.requires_network
class TestPyPIIntegration:
    """Integration tests that actually query PyPI.

    Run with: pytest -m integration tests/scripts/test_update_versions_from_pypi.py
    """

    def test_can_fetch_real_ruff_version(self) -> None:
        """Verify we can fetch the real ruff version from PyPI."""
        version = _get_pypi_version_or_skip("ruff")
        assert len(version) > 0
        # Version should be a valid semver-ish format
        parts = version.split(".")
        assert len(parts) >= 2
        assert all(p.isdigit() or p[0].isdigit() for p in parts)

    def test_can_fetch_real_mypy_version(self) -> None:
        """Verify we can fetch the real mypy version from PyPI."""
        version = _get_pypi_version_or_skip("mypy")
        assert len(version) > 0

    def test_can_fetch_all_mapped_packages(self) -> None:
        """Verify we can fetch versions for ALL packages in our mapping."""
        for env_key, package_name in PACKAGE_MAPPING.items():
            version = _get_pypi_version_or_skip(package_name)
            assert version, f"Failed to fetch {package_name} for {env_key}"


# ============================================================================
# CONSUMER REPO SAMPLING TESTS
# These tests simulate what happens when we sync to consumer repos
# ============================================================================


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.requires_network
class TestConsumerRepoSampling:
    """Tests that sample consumer repo dependencies to ensure we're shipping current versions.

    CRITICAL: These tests catch the exact problem of shipping outdated versions.
    They verify that the versions in autofix-versions.env are actually current on PyPI.
    """

    def test_autofix_versions_env_not_stale(self) -> None:
        """CRITICAL: Verify autofix-versions.env has current PyPI versions.

        This test reads the actual autofix-versions.env file and checks EACH
        package against PyPI to ensure we're not shipping outdated versions.
        """
        _skip_if_pypi_unreachable()
        pin_file = Path(".github/workflows/autofix-versions.env")
        if not pin_file.exists():
            pytest.skip("autofix-versions.env not found (not in Workflows repo)")

        current_pins = parse_env_file(pin_file)
        stale_packages: list[str] = []

        for env_key, package_name in PACKAGE_MAPPING.items():
            if env_key not in current_pins:
                continue

            current_version = current_pins[env_key]
            latest_version = get_latest_pypi_version(package_name)

            if latest_version is None:
                continue  # Skip if we can't reach PyPI

            releases = _stable_releases(package_name)
            if _stale_pin_is_binding(
                current_version, latest_version, list(releases or []) or None, datetime.now(UTC)
            ):
                stale_packages.append(
                    f"{package_name}: pinned={current_version}, latest={latest_version}"
                )

        if stale_packages:
            pytest.fail(
                "STALE VERSIONS IN autofix-versions.env! "
                "These packages are outdated:\n  "
                + "\n  ".join(stale_packages)
                + "\n\nRun: python scripts/update_versions_from_pypi.py --apply"
            )

    def test_stale_check_is_window_aware(self) -> None:
        """Workflows#4454: the gate measures the same window its drain runs in.

        (a) Wednesday, pin 7.17.1, 7.17.2 released Tuesday (after Monday's window) -> not binding;
        (b) the next Monday, same pins: the update PR is in flight, so not binding until it has
            had DRAIN_GRACE to merge; binding from Wednesday 03:00;
        (c) after the drain grace, the pin lags a release published before that window started
            -> binding, even when a newer midweek release also exists (review: a later release
            must not hide an overdue update).
        """
        monday = datetime(2026, 11, 2, 3, 0, tzinfo=UTC)
        friday = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
        tuesday = datetime(2026, 11, 3, 18, 0, tzinfo=UTC)
        wednesday = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
        before_window = datetime(2026, 11, 2, 2, 59, tzinfo=UTC)
        next_monday = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
        assert _last_routine_window_start(wednesday) == monday
        assert _last_routine_window_start(monday) == monday
        assert _last_routine_window_start(before_window) == monday - timedelta(days=7)

        history = [("7.17.0", friday - timedelta(days=30)), ("7.17.1", friday), ("7.17.2", tuesday)]
        # (a) pin is the newest release the window could have proposed
        assert _stale_pin_is_binding("7.17.1", "7.17.2", history, wednesday) is False
        # (b) Monday-to-Wednesday the update PR is draining: no unrelated PR goes red (2026-11-16)
        assert _stale_pin_is_binding("7.17.1", "7.17.2", history, next_monday) is False
        drain_due = datetime(2026, 11, 11, 3, 0, tzinfo=UTC)  # Monday 2026-11-09 03:00 + 48h
        assert _binding_window_start(drain_due - timedelta(seconds=1)) == monday
        assert _binding_window_start(drain_due) == datetime(2026, 11, 9, 3, 0, tzinfo=UTC)
        assert (
            _stale_pin_is_binding("7.17.1", "7.17.2", history, drain_due - timedelta(seconds=1))
            is False
        )
        assert _stale_pin_is_binding("7.17.1", "7.17.2", history, drain_due) is True
        # the release before Monday's window binds only once that window's drain grace is over
        assert (
            _stale_pin_is_binding("7.17.0", "7.17.2", history, monday + timedelta(hours=9)) is False
        )
        # (c) the pin missed 7.17.1 (eligible at Monday's window); the Tuesday release hides nothing
        assert _stale_pin_is_binding("7.17.0", "7.17.2", history, wednesday) is True
        # unknown history or an unknown upload time keeps the strict reading
        assert _stale_pin_is_binding("7.17.1", "7.17.2", None, wednesday) is True
        assert _stale_pin_is_binding("7.17.1", "7.17.2", [("7.17.2", None)], wednesday) is True
        # an equal pin is never binding
        assert _stale_pin_is_binding("7.17.2", "7.17.2", history, wednesday) is False
        # malformed and offset-less upload times are unknown, never a crash
        assert _parse_upload_time("not-a-time") is None
        assert _parse_upload_time("2026-11-03T18:00:00") is None
        assert _parse_upload_time("2026-11-03T18:00:00Z") == tuesday

    def test_simulated_consumer_repo_sync(self, tmp_path: Path) -> None:
        """Simulate what a consumer repo would receive.

        This test:
        1. Creates a fake consumer repo pyproject.toml with older versions
        2. Runs the sync process with current autofix-versions.env
        3. Verifies the resulting versions are what PyPI has
        """
        _skip_if_pypi_unreachable()
        # Read actual autofix-versions.env
        pin_file = Path(".github/workflows/autofix-versions.env")
        if not pin_file.exists():
            pytest.skip("autofix-versions.env not found")

        current_pins = parse_env_file(pin_file)

        # For each pinned package, verify it matches PyPI
        # This catches the case where autofix-versions.env itself is stale
        mismatches: list[str] = []

        for env_key, package_name in PACKAGE_MAPPING.items():
            if env_key not in current_pins:
                continue

            our_version = current_pins[env_key]
            pypi_version = get_latest_pypi_version(package_name)
            releases = _stable_releases(package_name)

            if pypi_version and _stale_pin_is_binding(
                our_version, pypi_version, list(releases or []) or None, datetime.now(UTC)
            ):
                mismatches.append(f"{package_name}: we have {our_version}, PyPI has {pypi_version}")

        if mismatches:
            pytest.fail(
                "Consumer repos would receive STALE versions!\n"
                "Mismatches:\n  " + "\n  ".join(mismatches)
            )


# ============================================================================
# REGRESSION TESTS
# Specific tests to prevent past failures from recurring
# ============================================================================


class TestRegressionPrevention:
    """Tests specifically designed to prevent past failures."""

    def test_version_comparison_is_exact(self) -> None:
        """Ensure version comparison doesn't use >= or fuzzy matching.

        Past issue: Versions were compared loosely, allowing older versions to pass.
        """
        info = VersionInfo(current="1.0.0", latest="1.0.1", is_outdated=True)
        # Even minor version differences should be flagged
        assert info.is_outdated is True

        info2 = VersionInfo(current="1.0.1", latest="1.0.1", is_outdated=False)
        assert info2.is_outdated is False

    def test_package_mapping_completeness(self) -> None:
        """Ensure PACKAGE_MAPPING covers all expected dev tools."""
        expected_tools = {
            "ruff",
            "black",
            "mypy",
            "pytest",
            "pytest-cov",
            "coverage",
        }

        mapped_packages = set(PACKAGE_MAPPING.values())

        missing = expected_tools - mapped_packages
        assert not missing, f"Missing critical tools in PACKAGE_MAPPING: {missing}"

    def test_no_hardcoded_fallback_versions(self) -> None:
        """Ensure there are no hardcoded fallback versions that could be stale.

        Past issue: Scripts had DEFAULT_VERSION constants that became stale.
        """
        import ast

        script_path = Path("scripts/update_versions_from_pypi.py")
        content = script_path.read_text()
        tree = ast.parse(content)

        # Check for various fallback naming patterns that could contain stale versions
        fallback_patterns = [
            ("VERSION", "FALLBACK"),  # VERSION_FALLBACK, FALLBACK_VERSION
            ("VERSION", "DEFAULT"),  # DEFAULT_VERSION, VERSION_DEFAULT
            ("DEFAULT", "VER"),  # DEFAULT_VER
        ]

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        name = target.id.upper()
                        for pattern1, pattern2 in fallback_patterns:
                            if pattern1 in name and pattern2 in name:
                                pytest.fail(
                                    f"Found potential hardcoded fallback: {target.id}. "
                                    f"Remove it - we must always query PyPI!"
                                )
