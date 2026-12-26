"""Guards against GitHub Actions expressions that fail only on some events.

These are worse than a plain syntax error: the workflow parses, most triggers
work, and one trigger dies before any job starts - so the failure is invisible
until someone happens to use that path.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW_DIRS = (
    Path(".github/workflows"),
    Path("templates/consumer-repo/.github/workflows"),
)

# fromJson() expects a STRING. `github.event.inputs` is an OBJECT on
# workflow_dispatch, so fromJson(github.event.inputs) aborts the run with
# "Unexpected character encountered while parsing value: O" before any job
# starts. It is null on schedule/pull_request, so those paths pass and hide it.
# health-42-actionlint carried this from 2026-06 until 2026-08-23; the dispatch
# path was simply broken. Use the `inputs` context, which covers both
# workflow_call and workflow_dispatch.
_FROMJSON_ON_INPUTS = re.compile(r"fromJson\(\s*github\.event\.inputs")


def _workflow_files() -> list[Path]:
    files: list[Path] = []
    for directory in WORKFLOW_DIRS:
        if directory.is_dir():
            files.extend(sorted(directory.glob("*.yml")))
    return files


def test_no_workflow_passes_github_event_inputs_to_fromjson() -> None:
    offenders: list[str] = []
    for path in _workflow_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            # Comments are prose, not expressions. A note explaining WHY this
            # pattern is forbidden must not itself trip the guard - which it did
            # on the first run of this test.
            if line.lstrip().startswith("#"):
                continue
            if _FROMJSON_ON_INPUTS.search(line):
                offenders.append(f"{path}:{number}")

    assert not offenders, (
        "fromJson(github.event.inputs ...) fails on workflow_dispatch, where "
        "github.event.inputs is an object rather than a JSON string, and the run "
        "dies before any job starts. Use the `inputs` context instead. "
        f"Offenders: {offenders}"
    )


def test_the_guard_actually_scans_workflows() -> None:
    """A guard that silently scans nothing is indistinguishable from a pass."""
    files = _workflow_files()
    assert len(files) > 50, f"expected the fleet's workflows, scanned {len(files)}"


def test_guard_ignores_the_pattern_inside_a_comment(tmp_path) -> None:
    """Explaining the footgun in a comment must not count as committing it."""
    d = tmp_path / ".github" / "workflows"
    d.mkdir(parents=True)
    (d / "note.yml").write_text(
        "jobs:\n"
        "  x:\n"
        "    steps:\n"
        "      # never write fromJson(github.event.inputs || '{}') here\n"
        "      - run: echo ok\n",
        encoding="utf-8",
    )
    live = [
        line
        for line in (d / "note.yml").read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#") and _FROMJSON_ON_INPUTS.search(line)
    ]
    assert live == []


# GitHub evaluates a `run:` text or `with:` value that contains `${{ }}` as ONE
# expression - format('<literal text>', ...) - and rejects any expression longer
# than 21,000 characters. The caller then fails before any job starts, with no
# job log, and every caller of a reusable workflow fails with it. On 2026-12-26
# the Codex runner's `Run Codex` text grew from 20,926 to 21,181 characters and
# took keepalive and autofix down fleet-wide (stranske/Workflows#6282). Measured
# as GitHub expands the literal text: quotes and braces are doubled. 20,000
# leaves headroom so the next edit fails here rather than in production.
_EXPRESSION_LIMIT = 20_000


def _expanded_expression_size(text: str) -> int:
    return len(text) + text.count("'") + text.count("{") + text.count("}")


def _oversized_expression_texts(paths: list[Path], limit: int) -> list[str]:
    import yaml

    offenders: list[str] = []
    for path in paths:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        jobs = document.get("jobs") if isinstance(document, dict) else None
        if not isinstance(jobs, dict):
            continue
        for job_name, job in jobs.items():
            steps = job.get("steps") if isinstance(job, dict) else None
            for index, step in enumerate(steps or []):
                if not isinstance(step, dict):
                    continue
                label = f"{job_name}/{step.get('name') or step.get('id') or f'step {index}'}"
                texts = [("run", step.get("run"))]
                with_block = step.get("with")
                if isinstance(with_block, dict):
                    texts.extend((f"with.{key}", value) for key, value in with_block.items())
                for field, value in texts:
                    if not isinstance(value, str) or "${{" not in value:
                        continue
                    size = _expanded_expression_size(value)
                    if size > limit:
                        offenders.append(f"{path} step '{label}' {field}: {size} characters")
    return offenders


def test_no_expression_text_exceeds_github_limit() -> None:
    offenders = _oversized_expression_texts(_workflow_files(), _EXPRESSION_LIMIT)
    assert not offenders, (
        f"A run:/with: text containing ${{{{ }}}} is evaluated as one expression, and "
        f"GitHub rejects expressions over 21,000 characters before any job starts. "
        f"Keep each under {_EXPRESSION_LIMIT} (quotes and braces counted twice); move "
        f"long comments above run: as YAML comments. Offenders: {offenders}"
    )


def test_expression_size_guard_reports_file_step_and_size(tmp_path) -> None:
    """The guard must fire on an oversized step and name where and how big."""
    workflow = tmp_path / "big.yml"
    body = "\n".join(["          echo '{x}' ${{ github.sha }}"] * 50)
    workflow.write_text(
        "jobs:\n  build:\n    steps:\n      - name: Huge\n        run: |\n" + body + "\n",
        encoding="utf-8",
    )
    offenders = _oversized_expression_texts([workflow], 100)
    assert len(offenders) == 1
    assert str(workflow) in offenders[0]
    assert "build/Huge" in offenders[0]
    assert "characters" in offenders[0]
    # No expression means GitHub never evaluates it: not counted.
    workflow.write_text(workflow.read_text().replace("${{ github.sha }}", ""), encoding="utf-8")
    assert _oversized_expression_texts([workflow], 100) == []
