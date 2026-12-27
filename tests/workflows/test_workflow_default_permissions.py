"""Guards root and consumer-template workflows against implicit GITHUB_TOKEN defaults (#6050)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_ROOTS = (
    ROOT / ".github/workflows",
    ROOT / "templates/consumer-repo/.github/workflows",
)


def _workflow_declares_permissions(document: dict) -> bool:
    if "permissions" in document:
        return True
    jobs = document.get("jobs") or {}
    if not jobs:
        return False
    return all(isinstance(job, dict) and "permissions" in job for job in jobs.values())


def test_every_workflow_declares_permissions() -> None:
    offenders: list[str] = []
    for workflow_dir in WORKFLOW_ROOTS:
        for path in sorted(workflow_dir.glob("*.yml")):
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
            if not isinstance(document, dict):
                continue
            if _workflow_declares_permissions(document):
                continue
            jobs = document.get("jobs") or {}
            missing_jobs = [
                job_id
                for job_id, job in jobs.items()
                if not (isinstance(job, dict) and "permissions" in job)
            ]
            offenders.append(
                f"{path.relative_to(ROOT)}: missing workflow-level permissions;"
                f" jobs without permissions: {', '.join(missing_jobs) or '(no jobs)'}"
            )
    assert not offenders, "Workflows must set permissions explicitly:\n" + "\n".join(offenders)
