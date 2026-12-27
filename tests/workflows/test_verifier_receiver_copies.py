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
from scripts.sync_manifest_compiler import COPY_SYNCED_SECTIONS, compile_manifest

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

# Left out of removal per #6071 Task 1 because stranske/Orchestrator directly
# imports it in tests/test_verifier_context_builder_contract.js (executed by Gate).
CALLER_RETAINED_VERIFIER_FILES: tuple[str, ...] = (".github/scripts/agents_verifier_context.js",)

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


def _consumer_template_workflow_files(plan: dict) -> list[Path]:
    """Collect every YAML workflow file delivered to consumer .github/workflows/."""
    discovered: set[Path] = set(CONSUMER_WORKFLOWS_DIR.glob("*.yml"))
    discovered.update(CONSUMER_WORKFLOWS_DIR.glob("*.yaml"))
    for entry in plan.get("entries", []):
        target = str(entry.get("target") or "")
        if target != ".github/workflows" and not target.startswith(".github/workflows/"):
            continue
        resolved = ROOT / str(entry.get("resolved_source") or "")
        if resolved.is_dir():
            discovered.update(resolved.rglob("*.yml"))
            discovered.update(resolved.rglob("*.yaml"))
        elif resolved.is_file() and resolved.suffix in {".yml", ".yaml"}:
            discovered.add(resolved)
    return sorted(discovered)


def test_shared_verifier_files_are_not_delivered() -> None:
    """No removed shared-verifier file may be delivered or named by a consumer workflow."""
    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert isinstance(manifest, dict)

    assert len(RETIRED_SHARED_VERIFIER_FILES) == 10
    assert len(CALLER_RETAINED_VERIFIER_FILES) == 1
    assert set(RETIRED_SHARED_VERIFIER_FILES).isdisjoint(CALLER_RETAINED_VERIFIER_FILES)

    delivered = _delivered_paths(manifest)
    removals = {
        entry["target"]: entry
        for entry in manifest.get("removals", [])
        if isinstance(entry, dict) and isinstance(entry.get("target"), str)
    }

    still_delivered = sorted(
        {path for path in (*RETIRED_SHARED_VERIFIER_FILES, *removals) if path in delivered}
    )
    assert still_delivered == [], f"Removed file(s) still delivered: {still_delivered}"

    missing_removals = sorted(set(RETIRED_SHARED_VERIFIER_FILES) - removals.keys())
    assert missing_removals == [], f"Retired file(s) missing from removals: {missing_removals}"

    for path in RETIRED_SHARED_VERIFIER_FILES:
        description = str(removals[path].get("description") or "")
        assert description.startswith(
            REMOVAL_WORDING_PREFIX
        ), f"Removal entry for {path} does not use the canonical wording prefix: {description!r}"
        assert removals[path].get("skip_repos") in (
            None,
            [],
        ), f"Retired shared-verifier removal for {path} must reach every registered consumer"
        assert (
            ROOT / path
        ).is_file(), f"Canonical shared-verifier file must remain in Workflows: {path}"
        assert not (
            TEMPLATE_ROOT / path
        ).exists(), f"Retired shared-verifier file must not keep a consumer template copy: {path}"

    required_kept = (*KEPT_CONSUMER_VERIFIER_FILES, *CALLER_RETAINED_VERIFIER_FILES)
    missing_kept = sorted(set(required_kept) - delivered)
    assert missing_kept == [], f"Consumer-reachable verifier file(s) missing: {missing_kept}"
    removed_kept = sorted(set(required_kept) & removals.keys())
    assert removed_kept == [], f"Kept verifier file(s) unexpectedly in removals: {removed_kept}"

    plan = compile_manifest(MANIFEST_PATH, repo_root=ROOT).to_plan()
    compiled_targets = {entry["target"] for entry in plan["entries"]}
    compiled_removals = {entry["target"]: entry for entry in plan["removals"]}
    assert sorted(set(RETIRED_SHARED_VERIFIER_FILES) & compiled_targets) == []
    assert sorted(set(RETIRED_SHARED_VERIFIER_FILES) - compiled_removals.keys()) == []
    assert sorted(set(required_kept) - compiled_targets) == []
    for path in RETIRED_SHARED_VERIFIER_FILES:
        assert compiled_removals[path].get("skip_repos", []) == []

    workflow_files = _consumer_template_workflow_files(plan)
    assert len(workflow_files) > 0, f"No consumer template workflows in {CONSUMER_WORKFLOWS_DIR}"
    override_workflow = TEMPLATE_ROOT / "overrides" / "pr46-legacy" / "agents-guard.yml"
    assert override_workflow in workflow_files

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
            referenced[workflow.relative_to(TEMPLATE_ROOT).as_posix()] = hits

    assert referenced == {}, f"Consumer workflow(s) reference retired file(s): {referenced}"
