"""Check operator documentation against the shared automation configuration."""

import re
from pathlib import Path

import pytest
import yaml
from scripts.consumer_sync.check_consumer_sync_drift import SYNC_COVERAGE_MAX_AGE

ROOT = Path(__file__).resolve().parents[2]
DRIFT_GUIDE = ROOT / "docs/ops/CONSUMER_REPO_MAINTENANCE.md"

# Check both "108-hour delivery grace period" and "coverage lease is 108 hours".
# Bind the number to the lease so schedule gaps and other timeouts can differ.
_LEASE = r"\b(?:coverage\s+(?:lease|window)|drift\s+(?:lease|grace\s+period)|delivery\s+grace\s+period)\b"
_DURATION = r"\b(\d+(?:\.\d+)?)[\s-]*(?:hours?|h)\b"
_LEASE_HOURS = re.compile(
    rf"{_DURATION}\s+{_LEASE}|{_LEASE}(?:\s+(?:is|of|lasts|runs|for|set|to))*\s*[:=]?\s*{_DURATION}",
    re.IGNORECASE,
)


def _core_labels_missing_from_doc(label_guide: str) -> list[str]:
    core_labels = yaml.safe_load((ROOT / ".github/labels-core.yml").read_text(encoding="utf-8"))
    # Label definitions appear in heading text and in the first column of tables.
    entries = re.findall(r"^#{2,6}\s+(.+)$|^\|\s*([^|\n]+)\|", label_guide, re.MULTILINE)
    documented = {
        label
        for heading, table_cell in entries
        for label in re.findall(r"`([^`]+)`", heading or table_cell)
    }
    return sorted({entry["name"] for entry in core_labels} - documented)


def test_core_labels_are_documented() -> None:
    label_guide = (ROOT / "docs/LABELS.md").read_text(encoding="utf-8")
    missing = _core_labels_missing_from_doc(label_guide)
    assert missing == [], f"Core labels missing an entry in docs/LABELS.md: {missing}"


@pytest.mark.parametrize("label", ["sync:delivery-staging", "sync:delivery-ready"])
def test_missing_sync_delivery_label_is_reported(label: str) -> None:
    label_guide = (ROOT / "docs/LABELS.md").read_text(encoding="utf-8")
    broken, removed = re.subn(rf"^\| `{re.escape(label)}` \|[^\n]*\n", "", label_guide, flags=re.M)

    assert removed == 1
    assert _core_labels_missing_from_doc(broken) == [label]


def test_coverage_hours_match_code() -> None:
    expected_hours = SYNC_COVERAGE_MAX_AGE.total_seconds() / 3600
    paths = [
        ROOT / "README.md",
        *ROOT.joinpath("docs").rglob("*.md"),
        *ROOT.joinpath("templates/consumer-repo").rglob("*.md"),
    ]
    claims = {}
    for path in sorted(paths):
        markdown = path.read_text(encoding="utf-8").replace("`", "").replace("*", "")
        hours = [float(before or after) for before, after in _LEASE_HOURS.findall(markdown)]
        if hours:
            claims[path] = hours

    assert claims.get(DRIFT_GUIDE), "The drift coverage guide must state the lease duration"
    mismatches = [
        f"{path.relative_to(ROOT)} says {hours:g} hours"
        for path, durations in claims.items()
        for hours in durations
        if hours != expected_hours
    ]
    assert mismatches == [], f"SYNC_COVERAGE_MAX_AGE is {expected_hours:g} hours: {mismatches}"
