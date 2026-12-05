from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates/consumer-repo"
MANIFEST = ROOT / ".github/sync-manifest.yml"
STANDARDS = "docs/contracts/interoperability-standards.md"
SELF_CHECK = "scripts/interop_self_check.py"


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
    for path in ("AGENTS.md", "CLAUDE.md", ".github/copilot-instructions.md"):
        text = (TEMPLATE / path).read_text(encoding="utf-8")
        assert STANDARDS in text, f"{path} must point to {STANDARDS}"
        assert SELF_CHECK in text, f"{path} must point to {SELF_CHECK}"


def test_pointer_command_names_a_synced_script() -> None:
    manifest = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    targets = {entry.get("target", entry["source"]) for entry in manifest["scripts"]}
    assert SELF_CHECK in targets
