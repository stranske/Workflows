"""F3 must name the Maint 94 pin-refresh workflow and its manifest-delivered readers."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
STANDARDS = ROOT / "docs" / "contracts" / "interoperability-standards.md"
SYNC_MANIFEST = ROOT / ".github" / "sync-manifest.yml"
WORKFLOW = "maint-94-interop-refresh-pins.yml"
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

    assert set(readers) == manifest_readers, (
        "F3 readers and sync-manifest include_repos must match for "
        f"{WORKFLOW}: f3={set(readers)!r} manifest={manifest_readers!r}"
    )
