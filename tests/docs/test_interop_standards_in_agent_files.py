from pathlib import Path

import yaml
from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates/consumer-repo"
MANIFEST = ROOT / ".github/sync-manifest.yml"
STANDARDS = "docs/contracts/interoperability-standards.md"
SELF_CHECK = "scripts/interop_self_check.py"
SELF_CHECK_COMMAND = f"python {SELF_CHECK} --producer interop/producer.json"


def test_standards_document_is_synced_and_has_all_parts() -> None:
    manifest = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    entries = [entry for entry in manifest["docs"] if entry.get("target") == STANDARDS]
    assert len(entries) == 1
    assert entries[0]["source"] == STANDARDS
    assert entries[0]["source_tree"] == "root"

    text = (ROOT / STANDARDS).read_text(encoding="utf-8")
    for part in "ABCDEFGHI":
        assert f"## Part {part} " in text
    _, heading, after_heading = text.partition("| Level | Name | What is true | Measured by |\n")
    assert heading
    levels_table = after_heading.split("\n\n", 1)[0]
    for level in range(5):
        assert f"\n| {level} |" in levels_table
    assert "A level is a label, not a gate" in text


def test_agent_files_point_to_standards_and_self_check() -> None:
    sources_by_target = {
        entry.target: ROOT / entry.resolved_source
        for entry in compile_manifest(MANIFEST).all_entries()
    }
    for path, heading in (
        ("AGENTS.md", "Interoperability"),
        ("CLAUDE.md", "Interoperability"),
        (".github/copilot-instructions.md", "Repository-Specific Notes"),
    ):
        source = TEMPLATE / path
        assert sources_by_target.get(path) == source, f"{path} must sync from {source}"
        text = source.read_text(encoding="utf-8")
        _, marker, after_heading = text.partition(f"\n## {heading}\n")
        assert marker, f"{path} must have the {heading} section"
        section = after_heading.split("\n#", 1)[0]
        assert STANDARDS in section, f"{path}: {heading} must point to {STANDARDS}"
        assert SELF_CHECK_COMMAND in section, f"{path}: {heading} must give the self-check command"


def test_pointer_command_names_a_synced_script() -> None:
    scripts = compile_manifest(MANIFEST).section("scripts")
    sources_by_target = {entry.target: entry.resolved_source for entry in scripts}
    assert sources_by_target.get(SELF_CHECK) == SELF_CHECK
