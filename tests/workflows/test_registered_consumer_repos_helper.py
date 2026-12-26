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
    # T1: REGISTERED_CONSUMER_REPOS in maint-68-sync-consumer-repos.yml
    assert MANAGER_DIAGNOSTICS in extract_repos(Path(REPO_MANIFEST), require_block=True)

    # T2: fleet_model_pins.json
    pins = json.loads(Path("config/fleet_model_pins.json").read_text(encoding="utf-8"))
    assert MANAGER_DIAGNOSTICS in pins["repos"]

    # T3: langsmith_fleet_allowlist.json
    allowlist = json.loads(
        Path("config/langsmith_fleet_allowlist.json").read_text(encoding="utf-8")
    )
    assert MANAGER_DIAGNOSTICS in {entry["repo"] for entry in allowlist["repos"]}

    # T4: source_of_truth_docs.yml
    sources = yaml.safe_load(Path("config/source_of_truth_docs.yml").read_text(encoding="utf-8"))
    assert MANAGER_DIAGNOSTICS in sources["repos"]

    # T5: repo_review_registry.json, repo_review_profiles.json, and ACTIVE_CODE_REPOS
    registry = json.loads(Path("config/repo_review_registry.json").read_text(encoding="utf-8"))
    assert MANAGER_DIAGNOSTICS in {r["repo"] for r in registry["repos"]}
    profiles = json.loads(Path("config/repo_review_profiles.json").read_text(encoding="utf-8"))
    assert MANAGER_DIAGNOSTICS in profiles
    # Check ACTIVE_CODE_REPOS in test_repo_review_registry_active_code_repos.py
    active_code_test = Path(
        "tests/scripts/repo_review/test_repo_review_registry_active_code_repos.py"
    ).read_text(encoding="utf-8")
    assert MANAGER_DIAGNOSTICS in active_code_test

    # T6: README.md consumer list
    readme = Path("README.md").read_text(encoding="utf-8")
    assert MANAGER_DIAGNOSTICS in readme

    # T7: renovate-presets/consumer-managed-paths.json
    renovate = json.loads(
        Path("renovate-presets/consumer-managed-paths.json").read_text(encoding="utf-8")
    )
    match_repos = set()
    for rule in renovate["packageRules"]:
        match_repos.update(rule.get("matchRepositories", []))
    assert MANAGER_DIAGNOSTICS in match_repos
