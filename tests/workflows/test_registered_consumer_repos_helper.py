import json
from pathlib import Path

import yaml
from scripts.list_registered_consumer_repos import extract_repos

ROOT = Path(__file__).resolve().parents[2]
MANAGER_DIAGNOSTICS = "stranske/Manager-Diagnostics"
WORKFLOW_DIR = Path(".github/workflows")
REPO_HELPER = "scripts/list_registered_consumer_repos.py"
REPO_MANIFEST = ".github/workflows/maint-68-sync-consumer-repos.yml"


def test_sparse_checkout_callers_include_registered_repo_manifest():
    offenders = []

    for workflow_path in sorted(WORKFLOW_DIR.glob("*.yml")):
        text = workflow_path.read_text(encoding="utf-8")
        if REPO_HELPER not in text or "sparse-checkout:" not in text:
            continue
        if REPO_MANIFEST not in text:
            offenders.append(str(workflow_path))

    assert offenders == []


def test_manager_diagnostics_is_registered_everywhere() -> None:
    manifest = ROOT / REPO_MANIFEST
    assert MANAGER_DIAGNOSTICS in extract_repos(manifest)

    pins = json.loads((ROOT / "config/fleet_model_pins.json").read_text(encoding="utf-8"))
    assert MANAGER_DIAGNOSTICS in pins["repos"]

    allowlist = json.loads(
        (ROOT / "config/langsmith_fleet_allowlist.json").read_text(encoding="utf-8")
    )
    allowlist_repos = {entry["repo"] for entry in allowlist["repos"]}
    assert MANAGER_DIAGNOSTICS in allowlist_repos

    source_of_truth = yaml.safe_load(
        (ROOT / "config/source_of_truth_docs.yml").read_text(encoding="utf-8")
    )
    assert MANAGER_DIAGNOSTICS in source_of_truth["repos"]
