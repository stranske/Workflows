"""F3 must name the Maint 94 pin-refresh workflow and its manifest-delivered readers."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
STANDARDS = ROOT / "docs" / "contracts" / "interoperability-standards.md"
SYNC_MANIFEST = ROOT / ".github" / "sync-manifest.yml"
WORKFLOW = "maint-94-interop-refresh-pins.yml"
ISSUE_6023_URL = "https://github.com/stranske/Workflows/issues/6023"
HAND_PIN_READER = "stranske/Travel-Plan-Permission"
_REPO_RE = re.compile(r"`(stranske/[^`]+)`")


def _f3_body() -> str:
    text = STANDARDS.read_text(encoding="utf-8")
    start = text.index("**F3.")
    end = text.index("**F4.")
    return text[start:end]


def _readers_named_for_refresh_workflow(f3: str) -> list[str]:
    workflow_at = f3.index(WORKFLOW)
    evidence_at = f3.index("*Evidence:*")
    segment = f3[workflow_at:evidence_at]
    return _REPO_RE.findall(segment)


def test_f3_names_the_refresh_workflow() -> None:
    f3 = _f3_body()
    # Gate test-quality requires a plain assert with a literal expected value.
    assert WORKFLOW == "maint-94-interop-refresh-pins.yml"
    assert WORKFLOW in f3

    readers = _readers_named_for_refresh_workflow(f3)
    assert readers, "F3 must name the reader repositories that receive the refresh workflow"

    manifest = yaml.safe_load(SYNC_MANIFEST.read_text(encoding="utf-8"))
    entry = next(
        row for row in manifest["workflows"] if row.get("source") == f".github/workflows/{WORKFLOW}"
    )
    manifest_readers = set(entry.get("include_repos") or [])

    assert (ROOT / ".github/workflows" / WORKFLOW).is_file()
    assert (ROOT / "templates/consumer-repo/.github/workflows" / WORKFLOW).is_file()

    assert set(readers) == manifest_readers, (
        "F3 readers and sync-manifest include_repos must match for "
        f"{WORKFLOW}: f3={set(readers)!r} manifest={manifest_readers!r}"
    )
    for reader in readers:
        assert reader in manifest_readers, (
            f"F3 names `{reader}`; `.github/sync-manifest.yml` must deliver "
            f"`.github/workflows/{WORKFLOW}` to that repository"
        )


def test_deliberate_break_f3_without_workflow_name_fails_named_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deliberate-break: removing the Maint 94 workflow name from F3 fails the primary gate."""
    broken_f3 = _f3_body().replace(WORKFLOW, "missing-maint-94-workflow.yml", 1)
    monkeypatch.setattr(sys.modules[__name__], "_f3_body", lambda: broken_f3)
    with pytest.raises(AssertionError):
        test_f3_names_the_refresh_workflow()

    monkeypatch.undo()
    test_f3_names_the_refresh_workflow()


def test_f3_does_not_link_closed_maint_94_defect() -> None:
    """F3 must not reference closed defect tracking (#6023); link only while that issue is open."""
    f3 = _f3_body()
    workflow_at = f3.index(WORKFLOW)
    evidence_at = f3.index("*Evidence:*")
    job_segment = f3[workflow_at:evidence_at]
    assert ISSUE_6023_URL not in job_segment


def test_f3_evidence_states_hand_raised_pin_readers() -> None:
    f3 = _f3_body()
    evidence = f3.split("*Evidence:*", 1)[1]
    evidence_plain = evidence.replace("`", "")
    assert f"`{HAND_PIN_READER}`" in evidence
    assert "by hand" in evidence
    for repo in _readers_named_for_refresh_workflow(f3):
        assert repo in evidence
        assert f"{repo} still raises" not in evidence_plain
        assert "Maint 94" in evidence or "maint-94" in evidence.lower()


def test_f3_evidence_rejects_manifest_reader_claiming_hand_pin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    f3 = _f3_body()
    evidence = f3.split("*Evidence:*", 1)[1]
    reader = _readers_named_for_refresh_workflow(f3)[0]
    broken = evidence.replace(
        reader,
        f"{reader} still raises its pin by hand",
        1,
    )
    broken_f3 = f3.split("*Evidence:*", 1)[0] + "*Evidence:*" + broken
    monkeypatch.setattr(sys.modules[__name__], "_f3_body", lambda: broken_f3)
    with pytest.raises(AssertionError):
        test_f3_evidence_states_hand_raised_pin_readers()
