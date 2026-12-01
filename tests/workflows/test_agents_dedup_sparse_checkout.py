"""Duplicate Detection must import its matcher from its own sparse checkout.

``agents-dedup.yml`` checks out only the paths it lists under
``sparse-checkout`` and then imports ``scripts.langchain.issue_dedup``. That
module imports ``semantic_matcher``, which imports ``tools.embedding_provider``.
When ``tools/embedding_provider.py`` was missing from the list, every run on a
newly opened issue died with ``ModuleNotFoundError: No module named
'tools.embedding_provider'``: 119 of 143 decisive outcomes in the December 2026
Maint 66 report (see ``docs/archive/audits/WORKFLOW_AUDIT_2026-12-01.md``).

The test rebuilds the sparse checkout from the workflow's own list in a temp
directory and runs the same import in a fresh interpreter. Every repo-local
module it loads must come from that directory, so an editable install or the
real checkout cannot hide a missing path.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "agents-dedup.yml"
REPO_LOCAL_PACKAGES = ("scripts", "tools")

IMPORT_PROBE = f"""
import json
import sys
from pathlib import Path

sys.path.insert(0, '.')
from scripts.langchain.issue_dedup import (
    IssueRecord,
    build_issue_vector_store,
    find_similar_issues,
)

root = Path.cwd().resolve()
outside = sorted(
    name
    for name, module in list(sys.modules.items())
    if name.split('.')[0] in {REPO_LOCAL_PACKAGES!r}
    and getattr(module, '__file__', None)
    and not Path(module.__file__).resolve().is_relative_to(root)
)
print(json.dumps(outside))
"""


def _sparse_checkout_paths() -> list[str]:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    for step in workflow["jobs"]["dedup"]["steps"]:
        if str(step.get("uses", "")).startswith("actions/checkout@"):
            raw = step["with"]["sparse-checkout"]
            return [line.strip() for line in raw.splitlines() if line.strip()]
    raise AssertionError("agents-dedup.yml has no actions/checkout step")


def _materialize(paths: list[str], dest: Path) -> None:
    for rel in paths:
        source = REPO_ROOT / rel
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(
                source,
                target,
                ignore=shutil.ignore_patterns("__pycache__", "node_modules"),
            )
        elif source.is_file():
            shutil.copy2(source, target)


def _run_probe(cwd: Path) -> subprocess.CompletedProcess[str]:
    # -I keeps PYTHONPATH and the script directory off sys.path; the probe adds
    # '.' itself, exactly as the workflow's inline script does.
    return subprocess.run(
        [sys.executable, "-I", "-c", IMPORT_PROBE],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_sparse_checkout_lists_existing_paths() -> None:
    missing = [rel for rel in _sparse_checkout_paths() if not (REPO_ROOT / rel).exists()]
    assert missing == [], f"agents-dedup.yml sparse-checkout lists missing paths: {missing}"


def test_issue_dedup_imports_from_sparse_checkout_only(tmp_path: Path) -> None:
    _materialize(_sparse_checkout_paths(), tmp_path)

    result = _run_probe(tmp_path)

    assert result.returncode == 0, (
        "Duplicate Detection cannot import its matcher from its sparse checkout:\n"
        f"{result.stderr}"
    )
    outside = json.loads(result.stdout.strip().splitlines()[-1])
    assert outside == [], (
        "Modules loaded from outside the sparse checkout; add them to "
        f"agents-dedup.yml sparse-checkout: {outside}"
    )


@pytest.mark.parametrize("dropped", ["tools/embedding_provider.py", "scripts/langchain"])
def test_probe_detects_a_dropped_dependency(tmp_path: Path, dropped: str) -> None:
    """Guard the guard: removing a needed path must make the probe fail."""
    paths = [rel for rel in _sparse_checkout_paths() if rel != dropped]
    assert len(paths) < len(_sparse_checkout_paths()), f"{dropped} is not in sparse-checkout"
    _materialize(paths, tmp_path)

    result = _run_probe(tmp_path)

    if result.returncode == 0:
        outside = json.loads(result.stdout.strip().splitlines()[-1])
        assert outside, f"Dropping {dropped} went unnoticed by the sparse-checkout probe"
    else:
        assert "ModuleNotFoundError" in result.stderr
