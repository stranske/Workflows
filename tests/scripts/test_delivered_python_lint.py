"""Delivered Python files must pass the stricter lint rules some receivers select.

Workflows itself does not select these rules, so removing an exemption here looks harmless
and then stops the delivery at a receiver. That happened on 31 December 2026 (Workflows#6779,
Travel-Plan-Permission#1899), and again when three exemptions were dropped the same morning.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml
from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).resolve().parents[2]
# ARG001 and ARG002: Travel-Plan-Permission. N818: Template and nine product repositories.
RECEIVER_RULES = "ARG001,ARG002,N818"


def _delivered_python() -> list[str]:
    entries = compile_manifest(ROOT / ".github" / "sync-manifest.yml").to_plan()["entries"]
    return sorted({e["resolved_source"] for e in entries if e["resolved_source"].endswith(".py")})


def _ruff(*paths: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--select", RECEIVER_RULES, *paths],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_delivered_python_passes_the_rules_receivers_select() -> None:
    delivered = _delivered_python()
    assert "tools/llm_registry.py" in delivered
    result = _ruff(*delivered)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_dropped_exemption_is_caught(tmp_path: Path) -> None:
    broken = tmp_path / "llm_registry.py"
    broken.write_text(
        "class NativeCapacityUnavailable(ValueError):\n    pass\n"
        "def f(pr_body):\n    return 1\n",
        encoding="utf-8",
    )
    result = _ruff(str(broken))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "N818" in result.stdout and "ARG001" in result.stdout


def test_packaged_schema_copy_is_delivered_with_its_source() -> None:
    """Portable-Alpha's own test compares the two copies, so one delivery must carry both."""
    source = "docs/contracts/schemas/tracked-variable-v1.schema.json"
    manifest = yaml.safe_load((ROOT / ".github/sync-manifest.yml").read_text(encoding="utf-8"))
    entries = [e for e in manifest["docs"] if e["source"] == source]
    assert {(e["target"], tuple(e.get("include_repos", ()))) for e in entries} == {
        (source, ()),
        (
            "pa_core/contract_schemas/tracked-variable-v1.schema.json",
            ("stranske/Portable-Alpha-Extension-Model",),
        ),
    }
