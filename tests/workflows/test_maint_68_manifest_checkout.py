"""Maint 68 compiles the manifest from a sparse checkout, so that checkout must hold every source."""

from __future__ import annotations

from pathlib import Path

import yaml
from scripts.sync_manifest_compiler import compile_manifest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/maint-68-sync-consumer-repos.yml"


def _compile_checkout_paths() -> list[str]:
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    (job,) = [
        job
        for job in jobs.values()
        if any("sync_manifest_compiler.py" in str(step.get("run", "")) for step in job["steps"])
    ]
    checkout = next(step for step in job["steps"] if step.get("name") == "Checkout")
    return checkout["with"]["sparse-checkout"].split()


def test_the_compile_checkout_holds_every_manifest_source() -> None:
    """Run 52148768860 failed: #6223 added a prompt under .github/codex, outside the checkout."""
    allowed = _compile_checkout_paths()
    plan = compile_manifest(ROOT / ".github/sync-manifest.yml", repo_root=ROOT).to_plan()
    sources = {entry["resolved_source"] for entry in plan["entries"]}
    assert ".github/codex/prompts/user_review.md" in sources
    missing = sorted(
        source
        for source in sources
        if not any(source == path or source.startswith(f"{path}/") for path in allowed)
    )
    assert missing == [], f"add these to the prepare job's sparse-checkout: {missing}"
