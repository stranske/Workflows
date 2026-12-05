from pathlib import Path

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
    entries_by_target = {entry.target: entry for entry in compile_manifest(MANIFEST).all_entries()}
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


def test_pointer_command_names_a_synced_script() -> None:
    scripts = compile_manifest(MANIFEST).section("scripts")
    self_check = next((entry for entry in scripts if entry.target == SELF_CHECK), None)
    assert self_check is not None, f"{SELF_CHECK} must have a scripts manifest entry"
    assert self_check.resolved_source == SELF_CHECK
    assert not self_check.is_directory
    assert not (
        self_check.include_repos or self_check.skip_repos
    ), f"{SELF_CHECK} must sync to all consumers"
