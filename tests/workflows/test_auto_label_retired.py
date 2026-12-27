"""Guardrails keeping the retired Auto-Label workflow and matchers removed (#6174)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from scripts.sync_manifest_compiler import DirectorySourceInventory, compile_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"
GUARD_ALLOWLIST_PATHS = (
    REPO_ROOT / ".github" / "scripts" / "agents-guard.js",
    REPO_ROOT / "templates" / "consumer-repo" / ".github" / "scripts" / "agents-guard.js",
    REPO_ROOT / ".github" / "workflows" / "agents-guard.yml",
    REPO_ROOT / "templates" / "consumer-repo" / ".github" / "workflows" / "agents-guard.yml",
    REPO_ROOT / "templates" / "consumer-repo" / "overrides" / "pr46-legacy" / "agents-guard.yml",
)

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


def _split_guard_legacy_allow_removed(
    guard_text: str,
) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """Split standalone and inline guard legacy-removal allowlists from other lines."""
    inside: list[tuple[int, str]] = []
    outside: list[tuple[int, str]] = []
    in_allowlist = False
    saw_open = False
    saw_close = False
    for line_no, line in enumerate(guard_text.splitlines(), start=1):
        if not in_allowlist and line.strip() in {
            "const LEGACY_ALLOW_REMOVED_PATHS = [",
            "const legacyAllowRemovedPaths = new Set([",
        }:
            in_allowlist = True
            saw_open = True
            continue
        if in_allowlist:
            if line.strip() in {"];", "]);"}:
                in_allowlist = False
                saw_close = True
            else:
                inside.append((line_no, line))
            continue
        outside.append((line_no, line))
    assert (
        saw_open and saw_close and not in_allowlist
    ), "Expected closed legacy-removal allowlist in guard"
    return inside, outside


@pytest.mark.parametrize(
    ("opening", "closing"),
    [
        ("const LEGACY_ALLOW_REMOVED_PATHS = [", "];"),
        ("const legacyAllowRemovedPaths = new Set([", "]);"),
    ],
)
def test_guard_allowlist_split_keeps_outside_references_visible(opening: str, closing: str) -> None:
    inside, outside = _split_guard_legacy_allow_removed(
        f"  {opening}\n    'agents-auto-label',\n  {closing}\n  agents-auto-label\n"
    )
    assert [line.strip() for _, line in inside] == ["'agents-auto-label',"]
    assert [line.strip() for _, line in outside] == ["agents-auto-label"]


def test_no_label_suggester_is_delivered() -> None:
    """Neither workflow nor label matcher files exist or are delivered; all are in removals."""
    for target in RETIRED_TARGETS:
        root_path = REPO_ROOT / target
        assert (
            not root_path.exists() and not root_path.is_symlink()
        ), f"Retired root file still exists: {target}"
        template_path = REPO_ROOT / "templates" / "consumer-repo" / target
        assert (
            not template_path.exists() and not template_path.is_symlink()
        ), f"Retired consumer template file still exists: {target}"

    assert (
        REPO_ROOT / "scripts" / "langchain" / "semantic_matcher.py"
    ).is_file(), "semantic_matcher.py must remain because issue_dedup.py still imports it"

    _assert_retired_manifest_targets(MANIFEST_PATH)


def _assert_retired_manifest_targets(manifest_path: Path, *, repo_root: Path = REPO_ROOT) -> None:
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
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
                delivered_paths.add(source.strip().rstrip("/"))
            if isinstance(target, str):
                delivered_paths.add(target.strip().rstrip("/"))
            requires = item.get("requires")
            if isinstance(requires, list):
                for req in requires:
                    if isinstance(req, str):
                        delivered_paths.add(req.strip().rstrip("/"))

    for target in RETIRED_TARGETS:
        assert target not in delivered_paths, f"Manifest still delivers retired target: {target}"

    removals_by_target = {
        entry["target"]: entry
        for entry in manifest.get("removals", [])
        if isinstance(entry, dict) and isinstance(entry.get("target"), str)
    }
    for target in RETIRED_TARGETS:
        assert target in removals_by_target, f"Manifest removals missing retired target: {target}"

    directories = DirectorySourceInventory(repo_root)
    plan = compile_manifest(manifest_path, repo_root=repo_root, directories=directories).to_plan()
    planned_targets = {entry["target"] for entry in plan["entries"]}
    for entry in plan["entries"]:
        if entry["is_directory"]:
            source = repo_root / entry["resolved_source"]
            target_dir = Path(entry["target"])
            planned_targets.update(
                (target_dir / child.relative_to(source)).as_posix()
                for child in directories.files(source)
            )
    planned_removals_by_target = {entry["target"]: entry for entry in plan["removals"]}
    for target in RETIRED_TARGETS:
        assert target not in planned_targets, f"Sync plan still delivers retired target: {target}"
        assert target in planned_removals_by_target
        removal = planned_removals_by_target[target]
        expected_repo = SKIPPED_TEST_CONSUMERS.get(target)
        expected_skips = [expected_repo] if expected_repo else []
        assert removal.get("skip_repos", []) == expected_skips, (
            f"Unexpected consumer exclusions for removal of {target}: "
            f"expected {expected_skips}, got {removal.get('skip_repos', [])}"
        )
        if expected_repo:
            assert (
                removal["skip_reasons"][expected_repo] or ""
            ).strip(), f"Removal for {target} must document why {expected_repo} is excluded"


@pytest.mark.parametrize("target", RETIRED_TARGETS)
@pytest.mark.parametrize("padding", ["", " "], ids=["literal-path", "padded-path"])
@pytest.mark.parametrize("field", ["source", "target", "requires"])
def test_retirement_check_rejects_restored_delivery_entry(
    tmp_path: Path, target: str, padding: str, field: str
) -> None:
    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    section = "workflows" if target.startswith(".github/workflows/") else "scripts"
    retired_path = f"{padding}{target}{padding}"
    if field == "source":
        manifest[section].append({"source": retired_path, "description": "Restore retired source"})
    else:
        item = manifest[section][0]
        if field == "target":
            item["target"] = retired_path
        else:
            item.setdefault("requires", []).append(retired_path)
    modified_manifest = tmp_path / MANIFEST_PATH.name
    modified_manifest.write_text(yaml.safe_dump(manifest), encoding="utf-8")

    with pytest.raises(
        AssertionError, match=rf"^Manifest still delivers retired target: {re.escape(target)}"
    ):
        _assert_retired_manifest_targets(modified_manifest)


def test_retirement_check_rejects_delivery_via_directory(tmp_path: Path) -> None:
    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    target = "scripts/langchain/label_matcher.py"
    source_dir = tmp_path / "script-bundle"
    source_dir.mkdir()
    (source_dir / Path(target).name).write_text("# Test fixture\n", encoding="utf-8")
    modified_manifest = tmp_path / MANIFEST_PATH.name
    modified_manifest.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "scripts": [
                    {
                        "source": source_dir.name,
                        "target": Path(target).parent.as_posix(),
                        "is_directory": True,
                        "description": "Copy a script bundle",
                    }
                ],
                "removals": manifest["removals"],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(
        AssertionError, match=rf"^Sync plan still delivers retired target: {re.escape(target)}"
    ):
        _assert_retired_manifest_targets(modified_manifest, repo_root=tmp_path)


def test_retirement_check_rejects_skipping_workflow_removal(tmp_path: Path) -> None:
    target = ".github/workflows/agents-auto-label.yml"
    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    removal = next(entry for entry in manifest["removals"] if entry["target"] == target)
    removal["skip_repos"] = [{"repo": "stranske/Template", "reason": "Keep the workflow"}]
    modified_manifest = tmp_path / MANIFEST_PATH.name
    modified_manifest.write_text(yaml.safe_dump(manifest), encoding="utf-8")

    with pytest.raises(
        AssertionError, match=rf"^Unexpected consumer exclusions for removal of {re.escape(target)}"
    ):
        _assert_retired_manifest_targets(modified_manifest)


def test_nothing_references_the_retired_files() -> None:
    """Only sync-manifest removals (and the guard removal allowlist) cite retired files."""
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

    removal_entries = [entry for entry in manifest.get("removals", []) if isinstance(entry, dict)]
    removal_targets = {
        entry["target"] for entry in removal_entries if isinstance(entry.get("target"), str)
    }
    assert set(RETIRED_TARGETS) <= removal_targets

    unexpected_removal_hits = [
        entry.get("target")
        for entry in removal_entries
        if entry.get("target") not in RETIRED_TARGETS
        and any(token in yaml.safe_dump(entry) for token in RETIRED_TOKENS)
    ]
    assert unexpected_removal_hits == []

    for guard_path in GUARD_ALLOWLIST_PATHS:
        guard_text = guard_path.read_text(encoding="utf-8")
        rel_guard = guard_path.relative_to(REPO_ROOT).as_posix()
        for token in ("label_matcher", "integration_layer"):
            assert token not in guard_text, f"Found retired token {token!r} in {rel_guard}"
        inside_allowlist, outside_allowlist = _split_guard_legacy_allow_removed(guard_text)
        guard_outside_hits = [
            f"{rel_guard}:{line_no}: {line.strip()}"
            for line_no, line in outside_allowlist
            if any(token in line for token in RETIRED_TOKENS)
        ]
        assert guard_outside_hits == []
        guard_inside_code_hits = [
            line.strip()
            for _, line in inside_allowlist
            if not line.lstrip().startswith("//") and any(token in line for token in RETIRED_TOKENS)
        ]
        assert guard_inside_code_hits == ["'.github/workflows/agents-auto-label.yml',"]

    allowed_paths = {MANIFEST_PATH, *GUARD_ALLOWLIST_PATHS}
    stray_references: list[str] = []
    for folder in (".github", "templates", "scripts"):
        for path in sorted((REPO_ROOT / folder).rglob("*")):
            if not path.is_file():
                continue
            if path in allowed_paths:
                continue
            if "node_modules" in path.parts or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            hits = [token for token in RETIRED_TOKENS if token in text]
            if hits:
                rel = path.relative_to(REPO_ROOT).as_posix()
                stray_references.append(f"{rel} ({', '.join(hits)})")

    assert stray_references == []
