from __future__ import annotations

import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator
from scripts.sync_manifest_compiler import (
    PLAN_SCHEMA,
    ManifestCompileError,
    compile_manifest,
    resolve_source_path,
)


def write_manifest(root: Path, text: str) -> Path:
    path = root / ".github" / "sync-manifest.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_source(root: Path, source: str, *, template: bool, content: str = "content\n") -> Path:
    base = root / "templates" / "consumer-repo" if template else root
    path = base / source
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_template_owned_entry_compiles_to_typed_plan(tmp_path: Path) -> None:
    write_source(tmp_path, ".github/workflows/autofix.yml", template=True)
    manifest = write_manifest(
        tmp_path,
        """version: 1
workflows:
  - source: .github/workflows/autofix.yml
    description: Autofix
""",
    )

    compiled = compile_manifest(manifest)
    entry = compiled.section("workflows")[0]
    plan = compiled.to_plan()

    assert entry.resolved_source == ("templates/consumer-repo/.github/workflows/autofix.yml")
    assert entry.source_tree == "template"
    assert plan["entries"][0]["source_tree"] == "template"
    assert entry.target == entry.source
    assert entry.delivery == "copy"
    assert entry.content_sha256.startswith("sha256:")
    assert entry.effect_fingerprint.startswith("sha256:")
    assert plan["schema"] == PLAN_SCHEMA
    assert plan["plan_id"].startswith("sha256:")


def test_root_owned_entry_uses_documented_precedence(tmp_path: Path) -> None:
    root_source = write_source(tmp_path, "scripts/tool.py", template=False, content="root\n")
    write_source(tmp_path, "scripts/tool.py", template=True, content="template\n")
    manifest = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/tool.py
    target: scripts/renamed.py
    description: Tool
    delivery: copy
""",
    )

    entry = compile_manifest(manifest).section("scripts")[0]

    assert entry.resolved_source == "scripts/tool.py"
    assert entry.source_tree == "root"
    assert entry.target == "scripts/renamed.py"
    assert entry.content_sha256.endswith(
        __import__("hashlib").sha256(root_source.read_bytes()).hexdigest()
    )


def test_template_owned_entry_prefers_template_when_both_exist(
    tmp_path: Path,
) -> None:
    write_source(tmp_path, ".github/workflows/ci.yml", template=False, content="root\n")
    write_source(
        tmp_path,
        ".github/workflows/ci.yml",
        template=True,
        content="template\n",
    )
    manifest = write_manifest(
        tmp_path,
        """version: 1
workflows:
  - source: .github/workflows/ci.yml
    description: CI
""",
    )

    entry = compile_manifest(manifest).section("workflows")[0]
    assert entry.resolved_source.startswith("templates/consumer-repo/")


def test_missing_source_fails_before_plan_emission(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """version: 1
workflows:
  - source: .github/workflows/missing.yml
    description: Missing
""",
    )

    with pytest.raises(ManifestCompileError, match="not deliverable"):
        compile_manifest(manifest)


def test_workflow_source_never_falls_back_to_root(tmp_path: Path) -> None:
    """Template-owned workflows must fail rather than silently use a root twin."""
    root = Path(__file__).parents[2]
    compiled = compile_manifest(root / ".github" / "sync-manifest.yml", repo_root=root)

    workflows = compiled.section("workflows")
    assert workflows
    assert all(
        entry.resolved_source.startswith("templates/consumer-repo/")
        for entry in workflows
        if entry.source_tree == "template"
    )
    followups = next(
        entry
        for entry in workflows
        if entry.target == ".github/workflows/agents-81-gate-followups.yml"
    )
    assert followups.source == ".github/workflows/agents-81-gate-followups.yml"
    assert followups.source_tree == "template"

    source = ".github/workflows/reusable-pr-context.yml"
    write_source(tmp_path, source, template=False, content="root-only twin\n")
    template_source = write_source(tmp_path, source, template=True, content="template source\n")
    manifest = write_manifest(
        tmp_path,
        """version: 1
workflows:
  - source: .github/workflows/reusable-pr-context.yml
    source_tree: template
    description: Reusable PR context
""",
    )

    assert (
        compile_manifest(manifest)
        .section("workflows")[0]
        .resolved_source.startswith("templates/consumer-repo/")
    )
    template_source.unlink()
    try:
        compile_manifest(manifest)
    except ManifestCompileError as exc:
        assert "templates/consumer-repo/.github/workflows/reusable-pr-context.yml" in str(exc)
    else:
        fallback = compile_manifest(manifest).section("workflows")[0]
        pytest.fail(
            "template workflow fell back to the root twin instead of failing: "
            f"{fallback.resolved_source}"
        )


def test_model_policy_sync_documents_workflows_only_commands() -> None:
    root = Path(__file__).parents[2]
    compiled = compile_manifest(root / ".github" / "sync-manifest.yml", repo_root=root)
    docs = {entry.target: entry for entry in compiled.section("docs")}
    policy_entry = docs["docs/MODEL_SELECTION_POLICY.md"]
    assert policy_entry.resolved_source == "docs/MODEL_SELECTION_POLICY.md"
    policy = (root / policy_entry.resolved_source).read_text(encoding="utf-8")
    assert "Run MAINT-78 `capture`, `screen`, and `confirm` from the matching" in policy
    assert "are not installed in consumer checkouts" in policy


def test_model_policy_config_syncs_root_source_exact() -> None:
    root = Path(__file__).parents[2]
    compiled = compile_manifest(root / ".github" / "sync-manifest.yml", repo_root=root)
    llm_config = {entry.target: entry for entry in compiled.section("llm_config")}
    policy_entry = llm_config["config/model_selection_policy.json"]
    assert policy_entry.resolved_source == "config/model_selection_policy.json"
    assert policy_entry.source_tree == "root"
    assert policy_entry.template_sync == "exact"

    root_path = root / "config/model_selection_policy.json"
    template_path = root / "templates/consumer-repo/config/model_selection_policy.json"
    root_digest = hashlib.sha256(root_path.read_bytes()).hexdigest()
    template_digest = hashlib.sha256(template_path.read_bytes()).hexdigest()
    assert root_digest == template_digest
    assert policy_entry.content_sha256 == f"sha256:{root_digest}"


def test_langchain_workflows_and_canonical_requirements_share_delivery_plan() -> None:
    root = Path(__file__).parents[2]
    compiled = compile_manifest(root / ".github" / "sync-manifest.yml", repo_root=root)
    workflows = {entry.target: entry for entry in compiled.section("workflows")}

    for name in (
        "agents-dedup.yml",
        "backplane-conformance.yml",
    ):
        target = f".github/workflows/{name}"
        entry = workflows[target]
        assert entry.source_tree == "template"
        assert entry.resolved_source == f"templates/consumer-repo/{target}"
        if name != "backplane-conformance.yml":
            assert entry.requires == ("tools/requirements-llm.txt",)

    requirements = next(
        entry
        for entry in compiled.section("scripts")
        if entry.target == "tools/requirements-llm.txt"
    )
    assert requirements.source_tree == "root"
    assert requirements.template_sync is None  # root-only since cohesion C1: no template copy
    assert requirements.delivery == "copy"


def test_retired_capability_check_is_removed_and_nothing_loads_it() -> None:
    root = Path(__file__).parents[2]
    planned = compile_manifest(root / ".github" / "sync-manifest.yml", repo_root=root).to_plan()
    entries = {item["target"] for item in planned["entries"]}
    removals = {item["target"] for item in planned["removals"]}
    for retired in (
        ".github/workflows/agents-capability-check.yml",
        "scripts/langchain/capability_check.py",
    ):
        assert retired not in entries
        assert retired in removals
        assert not (root / retired).exists()
        assert not (root / "templates/consumer-repo" / retired).exists()

    users = [
        str(path.relative_to(root))
        for folder in (".github/workflows", ".github/scripts", "scripts", "templates", "tools")
        for path in (root / folder).rglob("*")
        if path.suffix in {".yml", ".yaml", ".js", ".py", ".sh"}
        and "node_modules" not in path.parts
        and any(
            name in path.read_text(encoding="utf-8", errors="ignore")
            for name in ("capability_check", "agents-capability-check")
        )
    ]
    assert users == []


def test_retired_decompose_workflow_is_removed_without_losing_issue_shaping() -> None:
    root = Path(__file__).parents[2]
    planned = compile_manifest(root / ".github" / "sync-manifest.yml", repo_root=root).to_plan()
    entries = {item["target"]: item for item in planned["entries"]}
    removals = {item["target"] for item in planned["removals"]}
    retired = ".github/workflows/agents-decompose.yml"

    assert retired not in entries
    assert retired in removals
    assert not (root / retired).exists()
    assert not (root / "templates/consumer-repo" / retired).exists()
    assert ".github/workflows/agents-issue-optimizer.yml" in entries
    for shared_path in (
        "scripts/langchain/issue_optimizer.py",
        "scripts/langchain/task_decomposer.py",
        "scripts/langchain/prompts/decompose_task.md",
        "tools/requirements-llm.txt",
    ):
        assert entries[shared_path]["resolved_source"] == shared_path
        assert entries[shared_path]["delivery"] == "copy"
        assert shared_path not in removals


def test_retired_autopilot_scripts_are_removed_without_stale_timer_tests() -> None:
    root = Path(__file__).parents[2]
    planned = compile_manifest(root / ".github" / "sync-manifest.yml", repo_root=root).to_plan()
    entries = {item["target"]: item for item in planned["entries"]}
    removals = {item["target"] for item in planned["removals"]}

    retired_targets = (
        ".github/workflows/agents-auto-pilot.yml",
        "scripts/autopilot_summary_environment.py",
        "scripts/autopilot_step_timer.py",
        "scripts/autopilot_metrics_collector.py",
    )
    for target in retired_targets:
        assert target not in entries
        assert target in removals
        assert not (root / target).exists()
        assert not (root / "templates/consumer-repo" / target).exists()

    retired_test_modules = (
        "tests/scripts/test_autopilot_step_timer.py",
        "tests/scripts/test_autopilot_step_timer_failure_handling.py",
        "tests/scripts/test_autopilot_metrics_collector.py",
        "tests/scripts/test_autopilot_metrics_file_io_and_env_handling.py",
    )
    for test_module in retired_test_modules:
        assert not (root / test_module).exists()
        assert not (root / "templates/consumer-repo" / test_module).exists()
        assert test_module not in entries

    retired_module_names = {
        "autopilot_summary_environment",
        "autopilot_step_timer",
        "autopilot_metrics_collector",
    }
    stale_imports: list[tuple[str, str]] = []
    for test_path in sorted((root / "tests").rglob("*.py")):
        source_text = test_path.read_text(encoding="utf-8")
        if not any(name in source_text for name in retired_module_names):
            continue
        tree = ast.parse(source_text, filename=str(test_path))
        rel_path = test_path.relative_to(root).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if any(part in retired_module_names for part in alias.name.split(".")):
                        stale_imports.append((rel_path, alias.name))
            elif isinstance(node, ast.ImportFrom):
                module_name = node.module or ""
                if any(part in retired_module_names for part in module_name.split(".")):
                    stale_imports.append((rel_path, module_name))
                for alias in node.names:
                    if alias.name in retired_module_names:
                        imported = f"{module_name}.{alias.name}" if module_name else alias.name
                        stale_imports.append((rel_path, imported))
    assert stale_imports == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("source", "../secret"),
        ("source", "/absolute"),
        ("source", "a/./b"),
        ("source", "..\\\\secret"),
        ("target", "../../escape"),
        ("target", "./ambiguous"),
        ("target", "."),
    ],
)
def test_unsafe_paths_are_rejected(tmp_path: Path, field: str, value: str) -> None:
    source = "scripts/tool.py"
    write_source(tmp_path, source, template=False)
    target_line = f"    target: {value}\n" if field == "target" else ""
    source_value = value if field == "source" else source
    manifest = write_manifest(
        tmp_path,
        f"version: 1\nscripts:\n  - source: {source_value}\n{target_line}    description: Tool\n",
    )

    with pytest.raises(ManifestCompileError, match="safe repository-relative"):
        compile_manifest(manifest)


@pytest.mark.parametrize("yaml_value", ["123", "null", "false"])
def test_non_string_paths_are_rejected(tmp_path: Path, yaml_value: str) -> None:
    write_source(tmp_path, "scripts/tool.py", template=False)
    manifest = write_manifest(
        tmp_path,
        f"version: 1\nscripts:\n  - source: {yaml_value}\n    description: Tool\n",
    )

    with pytest.raises(ManifestCompileError, match="safe repository-relative"):
        compile_manifest(manifest)


def test_resolver_preserves_legacy_fallback_and_rejects_unsafe_paths(tmp_path: Path) -> None:
    root_file = write_source(tmp_path, "docs/contract.md", template=False)
    assert resolve_source_path("docs/contract.md", None, repo_root=tmp_path) == root_file
    assert resolve_source_path("../outside", None, repo_root=tmp_path) is None
    assert resolve_source_path("/etc/passwd", None, repo_root=tmp_path) is None


def test_sources_escaping_via_symlink_are_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-source.txt"
    outside.write_text("outside\n", encoding="utf-8")
    symlink = tmp_path / "scripts" / "outside.py"
    symlink.parent.mkdir(parents=True)
    symlink.symlink_to(outside)
    manifest = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/outside.py
    description: Outside
""",
    )

    with pytest.raises(ManifestCompileError, match="escapes repository root"):
        compile_manifest(manifest)


def test_directories_with_escaping_symlinks_are_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-child.txt"
    outside.write_text("outside\n", encoding="utf-8")
    directory = tmp_path / "scripts" / "bundle"
    directory.mkdir(parents=True)
    (directory / "safe.py").write_text("safe\n", encoding="utf-8")
    (directory / "outside.py").symlink_to(outside)
    manifest = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/bundle
    description: Bundle
    is_directory: true
""",
    )

    with pytest.raises(ManifestCompileError, match="invalid symlink"):
        compile_manifest(manifest)


def test_directories_with_cyclic_symlinks_are_rejected(tmp_path: Path) -> None:
    directory = tmp_path / "scripts" / "bundle"
    directory.mkdir(parents=True)
    (directory / "safe.py").write_text("safe\n", encoding="utf-8")
    (directory / "first").symlink_to(directory / "second")
    (directory / "second").symlink_to(directory / "first")
    manifest = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/bundle
    description: Bundle
    is_directory: true
""",
    )

    with pytest.raises(ManifestCompileError, match="invalid symlink"):
        compile_manifest(manifest)


def test_duplicate_copy_and_removal_targets_are_rejected(
    tmp_path: Path,
) -> None:
    write_source(tmp_path, "scripts/a.py", template=False)
    write_source(tmp_path, "scripts/b.py", template=False)
    duplicate_copy = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/a.py
    target: scripts/same.py
    description: A
  - source: scripts/b.py
    target: scripts/same.py
    description: B
""",
    )
    with pytest.raises(ManifestCompileError, match="duplicate effective target"):
        compile_manifest(duplicate_copy)

    duplicate_removal = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/a.py
    target: scripts/a.py
    description: A
removals:
  - target: scripts/a.py
    description: Remove A
""",
    )
    with pytest.raises(ManifestCompileError, match="duplicate effective target"):
        compile_manifest(duplicate_removal)


def test_manifest_requires_are_typed_and_fail_closed(tmp_path: Path) -> None:
    write_source(tmp_path, "scripts/a.py", template=False)
    write_source(tmp_path, "scripts/b.py", template=False)
    valid = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/a.py
    description: A
    requires:
      - scripts/b.py
  - source: scripts/b.py
    description: B
""",
    )
    plan = compile_manifest(valid).to_plan()
    assert plan["entries"][0]["requires"] == ["scripts/b.py"]

    unknown = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/a.py
    description: A
    requires:
      - scripts/missing.py
""",
    )
    with pytest.raises(ManifestCompileError, match="requires unknown manifest target"):
        compile_manifest(unknown)

    cycle = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/a.py
    description: A
    requires: [scripts/b.py]
  - source: scripts/b.py
    description: B
    requires: [scripts/a.py]
""",
    )
    with pytest.raises(ManifestCompileError, match="manifest requires cycle"):
        compile_manifest(cycle)


def test_directory_hash_and_plan_are_deterministic(tmp_path: Path) -> None:
    directory = tmp_path / "scripts" / "runner_lib"
    directory.mkdir(parents=True)
    (directory / "b.py").write_text("b\n", encoding="utf-8")
    (directory / "a.py").write_text("a\n", encoding="utf-8")
    manifest = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/runner_lib
    description: Runner library
    is_directory: true
""",
    )

    first = compile_manifest(manifest).to_plan()
    second = compile_manifest(manifest).to_plan()

    assert first == second
    assert first["entries"][0]["is_directory"] is True
    assert first["entries"][0]["content_sha256"].startswith("sha256:")


def test_pruning_changes_only_opted_in_effect_and_requires_exclusive_directory(
    tmp_path: Path,
) -> None:
    write_source(tmp_path, "scripts/lib/tool.py", template=False)
    manifest = write_manifest(
        tmp_path,
        "version: 1\nscripts:\n  - source: scripts/lib\n    description: Library\n    is_directory: true\n",
    )
    original = manifest.read_text()
    legacy = compile_manifest(manifest).to_plan()["entries"][0]
    manifest.write_text(original + "    prune: false\n")
    assert compile_manifest(manifest).to_plan()["entries"][0] == legacy
    manifest.write_text(original + "    prune: true\n")
    opted_in = compile_manifest(manifest).to_plan()["entries"][0]
    assert opted_in["prune"] is True
    assert legacy["effect_fingerprint"] != opted_in["effect_fingerprint"]
    manifest.write_text(
        manifest.read_text() + "  - source: scripts/lib/tool.py\n    description: Other owner\n"
    )
    with pytest.raises(ManifestCompileError, match="overlaps copy target"):
        compile_manifest(manifest)


def test_skip_overwrite_template_sync_and_removal_are_normalized(
    tmp_path: Path,
) -> None:
    write_source(tmp_path, "tools/requirements.txt", template=False)
    manifest = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: tools/requirements.txt
    description: Requirements
    sync_mode: create_only
    template_sync: exact
    skip_repos:
      - repo: owner/skipped
        reason: Intentional exception
    overwrite_repos:
      - owner/template
removals:
  - target: obsolete.txt
    description: Obsolete
""",
    )

    plan = compile_manifest(manifest).to_plan()
    entry = plan["entries"][0]

    assert entry["sync_mode"] == "create_only"
    assert entry["template_sync"] == "exact"
    assert entry["skip_repos"] == ["owner/skipped"]
    assert entry["skip_reasons"] == {"owner/skipped": "Intentional exception"}
    assert entry["overwrite_repos"] == ["owner/template"]
    assert plan["removals"][0]["effect_fingerprint"].startswith("sha256:")


def test_include_repos_is_normalized_and_part_of_effect_identity(tmp_path: Path) -> None:
    write_source(tmp_path, "tools/requirements.txt", template=False)
    selected = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: tools/requirements.txt
    description: Requirements
    include_repos: [owner/selected]
""",
    )
    selected_entry = compile_manifest(selected).to_plan()["entries"][0]
    fleetwide = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: tools/requirements.txt
    description: Requirements
""",
    )

    fleetwide_entry = compile_manifest(fleetwide).to_plan()["entries"][0]
    assert selected_entry["include_repos"] == ["owner/selected"]
    assert fleetwide_entry["include_repos"] == []
    assert selected_entry["effect_fingerprint"] != fleetwide_entry["effect_fingerprint"]


@pytest.mark.parametrize(
    ("dependent_scope", "required_scope", "valid"),
    [
        ("include_repos: [owner/A]", "include_repos: [owner/B]", False),
        ("include_repos: [owner/A]", "skip_repos: [owner/A]", False),
        ("", "include_repos: [owner/A]", False),
        ("", "skip_repos: [owner/A]", False),
        ("skip_repos: [owner/A]", "skip_repos: [owner/A]", True),
        ("include_repos: [owner/A]", "include_repos: [owner/A, owner/B]", True),
        ("include_repos: [owner/A]", "", True),
    ],
)
def test_requires_scope_must_cover_every_eligible_consumer(
    tmp_path: Path, dependent_scope: str, required_scope: str, valid: bool
) -> None:
    write_source(tmp_path, "scripts/a.py", template=False)
    write_source(tmp_path, "scripts/b.py", template=False)
    manifest = write_manifest(
        tmp_path,
        "version: 1\nscripts:\n"
        "  - source: scripts/a.py\n    description: A\n    requires: [scripts/b.py]\n"
        + (f"    {dependent_scope}\n" if dependent_scope else "")
        + "  - source: scripts/b.py\n    description: B\n"
        + (f"    {required_scope}\n" if required_scope else ""),
    )
    if valid:
        compile_manifest(manifest)
    else:
        with pytest.raises(ManifestCompileError, match="unavailable"):
            compile_manifest(manifest)


@pytest.mark.parametrize(
    "fragment",
    [
        "include_repos: []",
        "include_repos: owner/repo",
        "include_repos: [owner/repo, owner/repo]",
        "include_repos: [not-a-repo]",
        "include_repos: [owner/repo]\n    skip_repos: [owner/repo]",
    ],
)
def test_invalid_include_repos_fails_closed(tmp_path: Path, fragment: str) -> None:
    write_source(tmp_path, "scripts/tool.py", template=False)
    manifest = write_manifest(
        tmp_path,
        "version: 1\nscripts:\n  - source: scripts/tool.py\n    description: Tool\n"
        f"    {fragment}\n",
    )
    with pytest.raises(ManifestCompileError):
        compile_manifest(manifest)


@pytest.mark.parametrize(
    "fragment",
    [
        "sync_mode: overwrite",
        "template_sync: loose",
        "delivery: runtime",
        "overwrite_repos: owner/repo",
        "skip_repos: owner/repo",
        "is_directory: 'yes'",
        "prune: true",
        "prune: 'false'",
    ],
)
def test_invalid_typed_fields_fail_closed(tmp_path: Path, fragment: str) -> None:
    write_source(tmp_path, "scripts/tool.py", template=False)
    manifest = write_manifest(
        tmp_path,
        "version: 1\nscripts:\n"
        "  - source: scripts/tool.py\n"
        "    description: Tool\n"
        f"    {fragment}\n",
    )
    with pytest.raises(ManifestCompileError):
        compile_manifest(manifest)


def test_cli_emits_deterministic_json_and_github_outputs(
    tmp_path: Path,
) -> None:
    write_source(tmp_path, "scripts/tool.py", template=False)
    manifest = write_manifest(
        tmp_path,
        """version: 1
scripts:
  - source: scripts/tool.py
    description: Tool
""",
    )
    output = tmp_path / "plan.json"
    github_output = tmp_path / "github-output"
    command = [
        sys.executable,
        "scripts/sync_manifest_compiler.py",
        "--manifest",
        str(manifest),
        "--output-json",
        str(output),
        "--github-output",
        str(github_output),
    ]

    first = subprocess.run(command, capture_output=True, text=True)
    first_bytes = output.read_bytes()
    second = subprocess.run(command, capture_output=True, text=True)

    assert first.returncode == second.returncode == 0
    assert output.read_bytes() == first_bytes
    assert json.loads(output.read_text())["schema"] == PLAN_SCHEMA
    outputs = github_output.read_text(encoding="utf-8")
    assert "plan_id=sha256:" in outputs
    assert "template_hash=" in outputs


def test_real_manifest_compiles_every_declared_copy_entry() -> None:
    root = Path(__file__).parents[2]
    compiled = compile_manifest(root / ".github" / "sync-manifest.yml", repo_root=root)
    plan = compiled.to_plan()
    schema = json.loads(
        (root / "docs" / "contracts" / "schemas" / "consumer-sync-plan-v1.schema.json").read_text(
            encoding="utf-8"
        )
    )

    assert plan["schema"] == PLAN_SCHEMA
    Draft202012Validator(schema).validate(plan)
    legacy_plan = {
        **plan,
        "entries": [
            {key: value for key, value in entry.items() if key != "include_repos"}
            for entry in plan["entries"]
        ],
    }
    Draft202012Validator(schema).validate(legacy_plan)
    declared = yaml.safe_load((root / ".github" / "sync-manifest.yml").read_text(encoding="utf-8"))
    copy_entries = [
        item
        for section, entries in declared.items()
        if isinstance(entries, list) and section not in {"removals", "excluded", "runtime_fetched"}
        for item in entries
    ]
    assert sorted(entry["target"] for entry in plan["entries"]) == sorted(
        entry.get("target", entry["source"]).rstrip("/") for entry in copy_entries
    )
    assert {
        ".github/scripts/autofix_metrics.js",
        "tools/subscription_llm.py",
        ".github/scripts/rate_limit_receipt.js",
        ".github/scripts/rate_limit_receipt.json",
        ".github/scripts/verifier_plan_fingerprint.js",
        ".github/scripts/verification_event.js",
        ".github/scripts/verifier_pending_execution.js",
        ".github/scripts/verifier_correction_consumer.js",
        ".github/scripts/verifier_correction_effects.js",
        ".github/scripts/verifier_correction_artifacts.js",
        ".github/scripts/verifier_correction_decision.js",
        "docs/CI_FAILURE_PLAYBOOK.md",
        "docs/contracts/document-identity-conventions.md",
        "docs/contracts/document-mirror-v1.md",
        "docs/contracts/schemas/document-mirror-v1.schema.json",
    } <= {entry["target"] for entry in plan["entries"]}
    evidence_entries = [
        entry
        for entry in plan["entries"]
        if entry["source"] == "docs/contracts/schemas/evidence-object-v1.schema.json"
    ]
    assert ("docs/contracts/schemas/evidence-object-v1.schema.json", ()) in {
        (entry["target"], tuple(entry["include_repos"])) for entry in evidence_entries
    }
    assert {
        (entry["target"], tuple(entry["include_repos"]))
        for entry in evidence_entries
        if entry["include_repos"]
    } == {
        (
            "src/deliverable_render/store/evidence-object-v1.schema.json",
            ("stranske/Deliverable-Render",),
        ),
        ("src/manager_mosaic/schemas/evidence-object-v1.schema.json", ("stranske/Manager-Mosaic",)),
    }
    tracked_variable_entries = [
        entry
        for entry in plan["entries"]
        if entry["source"] == "docs/contracts/schemas/tracked-variable-v1.schema.json"
    ]
    assert ("docs/contracts/schemas/tracked-variable-v1.schema.json", ()) in {
        (entry["target"], tuple(entry["include_repos"])) for entry in tracked_variable_entries
    }
    assert {
        (entry["target"], tuple(entry["include_repos"]))
        for entry in tracked_variable_entries
        if entry["include_repos"]
    } == {
        (
            "pa_core/contract_schemas/tracked-variable-v1.schema.json",
            ("stranske/Portable-Alpha-Extension-Model",),
        ),
    }
    removals = {entry["target"] for entry in plan["removals"]}
    assert removals == {entry["target"] for entry in declared["removals"]}
    retired_autopilot_targets = {
        ".github/workflows/agents-auto-pilot.yml",
        "scripts/autopilot_summary_environment.py",
        "scripts/autopilot_step_timer.py",
        "scripts/autopilot_metrics_collector.py",
    }
    assert {
        ".github/scripts/sync_tracker_state/index.js",
        ".github/scripts/verifier_correction_runtime.js",
        ".github/scripts/verifier_correction_collector.js",
        ".github/scripts/verifier_correction_profile.py",
        ".github/scripts/verifier_correction_seed.js",
        ".github/scripts/verifier_correction_artifact_sdk/package.json",
        ".github/scripts/verifier_correction_artifact_sdk/package-lock.json",
        "tools/verifier_proof_resource_plan.py",
        "tools/verifier_artifact_capture.py",
        *retired_autopilot_targets,
    } <= removals
    assert retired_autopilot_targets.isdisjoint({entry["target"] for entry in plan["entries"]})
    assert all(entry["source_tree"] in {"root", "template"} for entry in plan["entries"])
    assert all(entry["resolved_source"] for entry in plan["entries"])
    assert len({entry["target"] for entry in plan["entries"]}) == len(plan["entries"])


def test_maint_sync_consumes_compiled_plan_for_paths_and_hash() -> None:
    root = Path(__file__).parents[2]
    workflow = (root / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml").read_text(
        encoding="utf-8"
    )

    assert "--output-json manifest.json" in workflow
    assert "steps.manifest.outputs.template_hash" in workflow
    assert "item['resolved_source']" in workflow
    assert "workflows.consumer-sync-plan/v1" in workflow
    assert "include_repos excludes repo" in workflow
    assert "find templates/consumer-repo -type f" not in workflow
    assert ".github/templates" in workflow
    assert ".github/PULL_REQUEST_TEMPLATE.md" in workflow
    assert ".github/path-classification.yml" in workflow


def test_removal_scope_has_stable_effect_identity_and_old_unconditional_shape(
    tmp_path: Path,
) -> None:
    target = ".github/scripts/retired.js"
    removal = {"target": target, "description": "Retired"}

    def compile_removal(**scope: object) -> dict:
        manifest = write_manifest(
            tmp_path, yaml.safe_dump({"version": 1, "removals": [{**removal, **scope}]})
        )
        return compile_manifest(manifest).to_plan()["removals"][0]

    unconditional = compile_removal()
    assert unconditional == compile_removal(skip_repos=[])
    assert set(unconditional) == {"target", "description", "effect_fingerprint"}

    scoped = compile_removal(skip_repos=["owner/b", {"repo": "owner/a", "reason": "Local tests"}])
    equivalent = compile_removal(
        skip_repos=[{"repo": "owner/a", "reason": "Reason updated"}, "owner/b"]
    )
    assert scoped["skip_repos"] == ["owner/a", "owner/b"]
    assert scoped["skip_reasons"] == {"owner/a": "Local tests", "owner/b": ""}
    assert scoped["effect_fingerprint"] == equivalent["effect_fingerprint"]
    assert scoped["effect_fingerprint"] != unconditional["effect_fingerprint"]

    with pytest.raises(ManifestCompileError, match="skip_repos contains duplicate repositories"):
        compile_removal(skip_repos=["owner/a", {"repo": "owner/a", "reason": "Duplicate"}])
