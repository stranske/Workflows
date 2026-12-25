import json
from pathlib import Path

import yaml
from scripts.list_registered_consumer_repos import extract_repos

WORKFLOW_DIR = Path(".github/workflows")
REPO_HELPER = "scripts/list_registered_consumer_repos.py"
REPO_MANIFEST = ".github/workflows/maint-68-sync-consumer-repos.yml"
MANAGER_DIAGNOSTICS = "stranske/Manager-Diagnostics"


def test_sparse_checkout_callers_include_registered_repo_manifest():
    offenders = []

    for workflow_path in sorted(WORKFLOW_DIR.glob("*.yml")):
        text = workflow_path.read_text(encoding="utf-8")
        if REPO_HELPER not in text or "sparse-checkout:" not in text:
            continue
        if REPO_MANIFEST not in text:
            offenders.append(str(workflow_path))

    assert offenders == []


def test_manager_diagnostics_is_registered_everywhere():
    assert MANAGER_DIAGNOSTICS in extract_repos(Path(REPO_MANIFEST), require_block=True)

    pins = json.loads(Path("config/fleet_model_pins.json").read_text(encoding="utf-8"))
    assert MANAGER_DIAGNOSTICS in pins["repos"]

    allowlist = json.loads(
        Path("config/langsmith_fleet_allowlist.json").read_text(encoding="utf-8")
    )
    assert MANAGER_DIAGNOSTICS in {entry["repo"] for entry in allowlist["repos"]}

    sources = yaml.safe_load(Path("config/source_of_truth_docs.yml").read_text(encoding="utf-8"))
    assert MANAGER_DIAGNOSTICS in sources["repos"]
