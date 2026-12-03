"""Run Reusable 18's authored report step without a resident emitter."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import yaml


def main(destination: Path) -> None:
    source = Path(__file__).resolve().parents[3]
    workflow = yaml.safe_load(
        (source / ".github/workflows/reusable-18-autofix.yml").read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["autofix"]["steps"]
    (emit,) = (step for step in steps if step.get("name") == "Emit JSON report (same-repo)")
    (upload,) = (step for step in steps if step.get("name") == "Upload JSON report")
    filename = upload["with"]["path"]
    if emit["shell"] != "bash" or emit["if"] != upload["if"] or filename != "autofix_report.json":
        raise SystemExit("Reusable 18 report contract changed")

    expected = {
        "changed": True,
        "classification": {"total": 0, "allowed": 0, "new": 0},
        "files": ["src/eligible.py"],
    }
    synthetic_pr = "101"
    with tempfile.TemporaryDirectory(prefix="stage4-fallback-", dir=destination.parent) as root:
        fixture = Path(root)
        (fixture / "autofix_report_enriched.json").write_text(
            json.dumps(expected), encoding="utf-8"
        )
        # Start outside both checkouts, so no fixture-local .github script can
        # satisfy the production step's first branch.
        command_env = {
            "PATH": os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"])),
            "WORKFLOWS_SCRIPTS_PATH": str(source),
            "PR_NUMBER": synthetic_pr,
            "REPORT_CHANGED": "true",
            "REPORT_MODE": "clean",
            "REPORT_REMAINING": "0",
            "REPORT_NEW": "0",
            "REPORT_FILE_LIST": "src/eligible.py",
        }
        subprocess.run(
            ["bash", "-e", "-o", "pipefail", "-c", emit["run"]],
            cwd=fixture,
            env=command_env,
            check=True,
        )
        report = json.loads((fixture / filename).read_text(encoding="utf-8"))
        timestamp = report.pop("timestamp_utc", None) if isinstance(report, dict) else None
        if report != {**expected, "pull_request": synthetic_pr} or not timestamp:
            raise SystemExit("Managed fallback did not emit the expected enriched report")
        datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")
        destination.write_bytes((fixture / filename).read_bytes())
    print("Managed fallback emitted the exact synthetic report")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
