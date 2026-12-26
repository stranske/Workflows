from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from scripts.list_registered_consumer_repos import extract_repos
from scripts.select_consumer_sync_phase import select_phase

ROOT = Path(__file__).resolve().parents[2]
CHECKLIST = ROOT / "templates/consumer-repo/docs/SETUP_CHECKLIST.md"
MAINT_68 = ROOT / ".github/workflows/maint-68-sync-consumer-repos.yml"
MANIFEST = ROOT / ".github/sync-manifest.yml"
CANARY_CONFIG = ROOT / "config/consumer_sync_canaries.json"

# Registered consumer that is not a configured canary (issue #6032 reproduction).
EXAMPLE_REPO = "stranske/Doc-Lineage"

_GH_FIELD_RE = re.compile(r'-f\s+(\w+)=(?:"([^"]*)"|(\S+))')


def _maint68_dry_run_command_block(text: str) -> str:
    marker = 'gh workflow run "Maint 68 Sync Consumer Repos"'
    start = text.index(marker)
    lines = text[start:].splitlines()
    for index, line in enumerate(lines):
        if not line.endswith("\\"):
            return "\n".join(lines[: index + 1])
    raise ValueError("unterminated Maint 68 command")


def _parse_gh_fields(block: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for match in _GH_FIELD_RE.finditer(block):
        fields[match.group(1)] = match.group(2) if match.group(2) is not None else match.group(3)
    return fields


def _compiled_plan(output_path: Path) -> dict:
    subprocess.check_call(
        [
            sys.executable,
            "scripts/sync_manifest_compiler.py",
            "--manifest",
            str(MANIFEST),
            "--output-json",
            str(output_path),
        ],
        cwd=ROOT,
    )
    return json.loads(output_path.read_text(encoding="utf-8"))


def _documented_helper_paths(text: str) -> list[str]:
    section_start = text.index("**CI helper scripts required by reusable Python CI**")
    section_end = text.index("If either file is missing", section_start)
    section = text[section_start:section_end]
    return re.findall(r"at `(scripts/[^`]+|tools/[^`]+)`", section)


def test_documented_sync_command_is_accepted(tmp_path: Path) -> None:
    checklist = CHECKLIST.read_text(encoding="utf-8")
    block = _maint68_dry_run_command_block(checklist)
    fields = _parse_gh_fields(block)

    repos_raw = fields.get("repos", "").replace("<your-repo>", EXAMPLE_REPO.split("/", 1)[1])
    repos = [repo.strip() for repo in repos_raw.split(",") if repo.strip()]
    assert repos == [EXAMPLE_REPO]

    phase = fields.get("phase", "canary")  # Maint 68's workflow_dispatch default.

    registered = extract_repos(MAINT_68)
    canaries = json.loads(CANARY_CONFIG.read_text(encoding="utf-8"))["canaries"]
    plan = _compiled_plan(tmp_path / "plan.json")

    result = select_phase(
        plan,
        phase=phase,
        registered_repos=registered,
        canaries=canaries,
        selected_repos=repos,
    )
    assert result["phase"] == "preview"
    prospective_repos = {row["repo"] for row in result["prospective_diffs"]}
    assert repos[0] in prospective_repos


def test_documented_helper_paths_exist() -> None:
    helper_paths = _documented_helper_paths(CHECKLIST.read_text(encoding="utf-8"))
    assert helper_paths == [
        "scripts/sync_test_dependencies.py",
        "tools/resolve_mypy_pin.py",
    ]
    for relative in helper_paths:
        assert (ROOT / relative).is_file(), f"documented helper missing in Workflows: {relative}"
