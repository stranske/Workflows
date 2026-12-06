import shutil
import subprocess
import sys
from pathlib import Path

from scripts.scope_consumer_sync_plan import select_plan
from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates/consumer-repo"
MANIFEST = ROOT / ".github/sync-manifest.yml"
STANDARDS = "docs/contracts/interoperability-standards.md"
SELF_CHECK = "scripts/interop_self_check.py"
SELF_CHECK_COMMAND = f"python {SELF_CHECK} --producer interop/producer.json"


def test_standards_document_is_synced_and_has_all_parts() -> None:
    docs = compile_manifest(MANIFEST).section("docs")
    entries = [entry for entry in docs if entry.target == STANDARDS]
    assert len(entries) == 1, f"{STANDARDS} must have one docs manifest entry"
    (entry,) = entries
    assert entry.resolved_source == STANDARDS
    assert not (entry.include_repos or entry.skip_repos), f"{STANDARDS} must sync to all consumers"

    text = (ROOT / entry.resolved_source).read_text(encoding="utf-8")
    for part in "ABCDEFGHI":
        assert f"## Part {part} " in text
    _, heading, after_heading = text.partition("| Level | Name | What is true | Measured by |\n")
    assert heading
    levels_table = after_heading.split("\n\n", 1)[0]
    for level in range(5):
        assert f"\n| {level} |" in levels_table
    assert "A level is a label, not a gate" in text


def test_agent_files_point_to_standards_and_self_check() -> None:
    manifest = compile_manifest(MANIFEST)
    entries_by_target = {entry.target: entry for entry in manifest.all_entries()}
    full_plan = manifest.to_plan()
    for path, heading in (
        ("AGENTS.md", "Interoperability"),
        ("CLAUDE.md", "Interoperability"),
        (".github/copilot-instructions.md", "Repository-Specific Notes"),
    ):
        source = TEMPLATE / path
        entry = entries_by_target.get(path)
        assert entry is not None, f"{path} must have a manifest entry"
        assert ROOT / entry.resolved_source == source, f"{path} must sync from {source}"
        assert entry.sync_mode != "create_only", f"{path} must update existing consumer copies"
        text = source.read_text(encoding="utf-8")
        _, marker, after_heading = text.partition(f"\n## {heading}\n")
        assert marker, f"{path} must have the {heading} section"
        section = after_heading.split("\n#", 1)[0]
        assert STANDARDS in section, f"{path}: {heading} must point to {STANDARDS}"
        assert SELF_CHECK_COMMAND in section, f"{path}: {heading} must give the self-check command"

        _, scope = select_plan(
            full_plan,
            mode="source-delta",
            changed_paths=[entry.resolved_source],
            base_sha="1" * 40,
            source_commit="2" * 40,
        )
        dependencies = set(scope["dependency_targets"])
        assert {
            STANDARDS,
            SELF_CHECK,
        } <= dependencies, f"A scoped sync of {path} must include the standards and self-check"


def test_pointer_command_names_a_synced_script(tmp_path: Path) -> None:
    manifest = compile_manifest(MANIFEST)
    scripts = manifest.section("scripts")
    self_check = next((entry for entry in scripts if entry.target == SELF_CHECK), None)
    assert self_check is not None, f"{SELF_CHECK} must have a scripts manifest entry"
    assert self_check.resolved_source == SELF_CHECK
    assert not self_check.is_directory
    assert not (
        self_check.include_repos or self_check.skip_repos
    ), f"{SELF_CHECK} must sync to all consumers"

    plan, _ = select_plan(
        manifest.to_plan(),
        mode="source-delta",
        changed_paths=[self_check.resolved_source],
        base_sha="1" * 40,
        source_commit="2" * 40,
    )
    for entry in plan["entries"]:
        destination = tmp_path / entry["target"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / entry["resolved_source"], destination)

    result = subprocess.run(
        [sys.executable, "-I", SELF_CHECK, "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "--producer" in result.stdout
