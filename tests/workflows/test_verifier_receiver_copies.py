"""Verify retired shared-verifier files are removed from consumer delivery (#6071).

The shared verifier runs from ``.workflows-lib`` inside
``.github/workflows/reusable-agents-verifier.yml``, so consumer repositories do
not need local copies of these ten files. ``.github/scripts/agents_verifier_context.js``
remains delivered because ``stranske/Orchestrator`` exercises it directly in
``tests/test_verifier_context_builder_contract.js`` via its Gate pytest suite.
``tools/verifier_gzip_assets.py`` and ``scripts/langchain/verifier_config.py``
remain delivered because consumer workflows reach both.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from scripts.sync_manifest_compiler import COPY_SYNCED_SECTIONS

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / ".github" / "sync-manifest.yml"
TEMPLATE_ROOT = ROOT / "templates" / "consumer-repo"
CONSUMER_WORKFLOWS_DIR = TEMPLATE_ROOT / ".github" / "workflows"

RETIRED_SHARED_VERIFIER_FILES: tuple[str, ...] = (
    "scripts/langchain/pr_verifier.py",
    ".github/scripts/verifier_issue_formatter.js",
    ".github/scripts/verifier_verdict_json.py",
    "tools/verifier_proof_resource_plan.py",
    "tools/verifier_artifact_capture.py",
    "tools/verifier_capture_obligation_manifest.py",
    "tools/verifier_semantic_acceptance.py",
    "tools/verifier_semantic_rules.py",
    "tools/verifier_semantic_execution.py",
    "config/verifier_semantic_rules.json",
)

KEPT_CONSUMER_VERIFIER_FILES: tuple[str, ...] = (
    "tools/verifier_gzip_assets.py",
    "scripts/langchain/verifier_config.py",
)

REMOVAL_WORDING_PREFIX = "Remove receiver-only duplicate; canonical Workflows checkout retains this"


def _delivered_paths(manifest: dict) -> set[str]:
    delivered: set[str] = set()
    for section in COPY_SYNCED_SECTIONS:
        entries = manifest.get(section)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            source = entry.get("source")
            target = entry.get("target")
            if isinstance(source, str) and source.strip():
                delivered.add(source.strip())
            if isinstance(target, str) and target.strip():
                delivered.add(target.strip())
    return delivered


def test_shared_verifier_files_are_not_delivered() -> None:
    """No removed shared-verifier file may be delivered or named by a consumer workflow."""
    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert isinstance(manifest, dict)

    delivered = _delivered_paths(manifest)
    removals = {
        entry["target"]: entry
        for entry in manifest.get("removals", [])
        if isinstance(entry, dict) and isinstance(entry.get("target"), str)
    }

    still_delivered = sorted(
        {path for path in (*RETIRED_SHARED_VERIFIER_FILES, *removals) if path in delivered}
    )
    assert (
        not still_delivered
    ), f"Removed file(s) still present in a delivered manifest section: {still_delivered}"

    missing_removals = sorted(set(RETIRED_SHARED_VERIFIER_FILES) - removals.keys())
    assert (
        not missing_removals
    ), f"Retired shared-verifier file(s) missing from manifest removals: {missing_removals}"

    for path in RETIRED_SHARED_VERIFIER_FILES:
        description = str(removals[path].get("description") or "")
        assert description.startswith(
            REMOVAL_WORDING_PREFIX
        ), f"Removal entry for {path} does not use the canonical wording prefix: {description!r}"
        assert (
            ROOT / path
        ).is_file(), f"Canonical shared-verifier file must remain in Workflows: {path}"
        assert not (
            TEMPLATE_ROOT / path
        ).exists(), f"Retired shared-verifier file must not keep a consumer template copy: {path}"

    missing_kept = sorted(set(KEPT_CONSUMER_VERIFIER_FILES) - delivered)
    assert (
        not missing_kept
    ), f"Consumer-reachable verifier file(s) must remain delivered: {missing_kept}"

    workflow_files = sorted(CONSUMER_WORKFLOWS_DIR.glob("*.yml"))
    assert workflow_files, f"No consumer template workflows found under {CONSUMER_WORKFLOWS_DIR}"

    retired_tokens = {
        token
        for path in RETIRED_SHARED_VERIFIER_FILES
        for token in (path, Path(path).name, Path(path).stem)
    }
    referenced: dict[str, list[str]] = {}
    for workflow in workflow_files:
        text = workflow.read_text(encoding="utf-8")
        hits = sorted(token for token in retired_tokens if token in text)
        if hits:
            referenced[workflow.name] = hits

    assert (
        not referenced
    ), f"Consumer template workflow(s) reference retired shared-verifier file(s): {referenced}"
