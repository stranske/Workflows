"""Guardrails keeping the retired Auto-Label workflow and matchers removed (#6174)."""

from __future__ import annotations

from pathlib import Path

import yaml
from scripts.sync_manifest_compiler import compile_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"

RETIRED_TARGETS = (
    ".github/workflows/agents-auto-label.yml",
    "scripts/langchain/label_matcher.py",
    "scripts/langchain/integration_layer.py",
)

RETIRED_TOKENS = (
    "agents-auto-label",
    "label_matcher",
    "integration_layer",
)

SKIPPED_TEST_CONSUMERS = {
    "scripts/langchain/label_matcher.py": "stranske/Manager-Database",
    "scripts/langchain/integration_layer.py": "stranske/Manager-Database",
}

# Agents Guard keeps retired workflow paths on its canonical deletion allowlist (#6174).
GUARD_REMOVAL_ALLOWLIST_PATHS = {
    ".github/scripts/agents-guard.js",
    ".github/workflows/agents-guard.yml",
    "templates/consumer-repo/.github/scripts/agents-guard.js",
    "templates/consumer-repo/.github/workflows/agents-guard.yml",
    "templates/consumer-repo/overrides/pr46-legacy/agents-guard.yml",
}


def _manifest_lines_outside_removals(manifest_text: str) -> list[tuple[int, str]]:
    """Return ``(line_number, text)`` pairs outside the top-level ``removals:`` block."""
    outside: list[tuple[int, str]] = []
    in_removals = False
    for line_no, line in enumerate(manifest_text.splitlines(), start=1):
        if line and not line[0].isspace() and not line.startswith("#"):
            in_removals = line.startswith("removals:")
        if not in_removals:
            outside.append((line_no, line))
    return outside


def test_no_label_suggester_is_delivered() -> None:
    """Neither workflow nor label matcher files exist or are delivered; all are in removals."""
    for target in RETIRED_TARGETS:
        assert not (REPO_ROOT / target).exists(), f"Retired root file still exists: {target}"
        assert not (
            REPO_ROOT / "templates" / "consumer-repo" / target
        ).exists(), f"Retired consumer template file still exists: {target}"

    assert (
        REPO_ROOT / "scripts" / "langchain" / "semantic_matcher.py"
    ).is_file(), "semantic_matcher.py must remain because issue_dedup.py still imports it"

    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    delivered_paths: set[str] = set()
    for section, items in manifest.items():
        if section in {"removals", "excluded"} or not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            source = item.get("source")
            target = item.get("target")
            if isinstance(source, str):
                delivered_paths.add(source.rstrip("/"))
            if isinstance(target, str):
                delivered_paths.add(target.rstrip("/"))

    for target in RETIRED_TARGETS:
        assert target not in delivered_paths, f"Manifest still delivers retired target: {target}"

    removals_by_target = {
        entry["target"]: entry
        for entry in manifest.get("removals", [])
        if isinstance(entry, dict) and isinstance(entry.get("target"), str)
    }
    for target in RETIRED_TARGETS:
        assert target in removals_by_target, f"Manifest removals missing retired target: {target}"

    for target, expected_repo in SKIPPED_TEST_CONSUMERS.items():
        skip_repos = removals_by_target[target].get("skip_repos") or []
        matching = [
            entry
            for entry in skip_repos
            if isinstance(entry, dict) and entry.get("repo") == expected_repo
        ]
        assert matching, f"Removal for {target} must skip {expected_repo} while its test imports it"
        assert str(matching[0].get("reason") or "").strip()

    plan = compile_manifest(MANIFEST_PATH, repo_root=REPO_ROOT).to_plan()
    planned_entries = {entry["target"] for entry in plan["entries"]}
    planned_removals = {entry["target"] for entry in plan["removals"]}
    for target in RETIRED_TARGETS:
        assert target not in planned_entries
        assert target in planned_removals


def test_nothing_references_the_retired_files() -> None:
    """Only sync-manifest removals under .github/, templates/, and scripts/ cite retired files."""
    manifest_text = MANIFEST_PATH.read_text(encoding="utf-8")
    manifest = yaml.safe_load(manifest_text)

    non_removal_sections = {key: value for key, value in manifest.items() if key != "removals"}
    serialized_non_removals = yaml.safe_dump(non_removal_sections)
    for token in RETIRED_TOKENS:
        assert (
            token not in serialized_non_removals
        ), f"Found retired token {token!r} outside removals in .github/sync-manifest.yml"

    non_removal_line_hits = [
        f".github/sync-manifest.yml:{line_no}: {line.strip()}"
        for line_no, line in _manifest_lines_outside_removals(manifest_text)
        if any(token in line for token in RETIRED_TOKENS)
    ]
    assert non_removal_line_hits == []

    removal_targets = {
        entry["target"]
        for entry in manifest.get("removals", [])
        if isinstance(entry, dict) and isinstance(entry.get("target"), str)
    }
    assert set(RETIRED_TARGETS) <= removal_targets

    stray_references: list[str] = []
    for folder in (".github", "templates", "scripts"):
        for path in sorted((REPO_ROOT / folder).rglob("*")):
            if not path.is_file():
                continue
            if path == MANIFEST_PATH:
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            if rel in GUARD_REMOVAL_ALLOWLIST_PATHS:
                continue
            if "node_modules" in path.parts or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            hits = [token for token in RETIRED_TOKENS if token in text]
            if hits:
                stray_references.append(f"{rel} ({', '.join(hits)})")

    assert stray_references == []
