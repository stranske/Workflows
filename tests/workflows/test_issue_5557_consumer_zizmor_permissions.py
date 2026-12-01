"""Issue #5557 regression and acceptance tests for consumer-template workflow permissions.

Static assertions cover the seven in-scope consumer template workflows, their root
counterparts, and reusable-workflow caller/callee permission contracts unconditionally.
Zizmor checks run when a zizmor CLI (or pipx) is available and skip otherwise.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ROOT_WORKFLOWS = ROOT / ".github/workflows"
TEMPLATE_WORKFLOWS = ROOT / "templates/consumer-repo/.github/workflows"
ZIZMOR_CONFIG = ROOT / ".github/zizmor.yml"
DEFAULT_ZIZMOR_SCOPES = (
    ".github/workflows",
    "templates/consumer-repo/.github/workflows",
    "templates/integration-repo/.github/workflows",
)
TARGET_WORKFLOWS = (
    "agents-80-pr-event-hub.yml",
    "agents-81-gate-followups.yml",
    "agents-keepalive-loop-reporter.yml",
    "agents-keepalive-sweep.yml",
    "agents-verify-to-new-pr.yml",
    "autofix.yml",
    "maint-coverage-guard.yml",
)
ROOT_COUNTERPART_WORKFLOWS = (
    "agents-keepalive-loop-reporter.yml",
    "agents-keepalive-sweep.yml",
    "agents-verify-to-new-pr.yml",
    "autofix.yml",
    "maint-coverage-guard.yml",
)
CALLER_WORKFLOWS = (
    "agents-80-pr-event-hub.yml",
    "agents-81-gate-followups.yml",
    "autofix.yml",
)
# Root workflows whose job grants agents-81/agents-80 mirror for the same callees.
ROOT_CALLER_WORKFLOWS = (
    "agents-keepalive-loop.yml",
    "agents-autofix-loop.yml",
    "agents-bot-comment-handler.yml",
)
WRITE_SCOPES = frozenset({"actions", "contents", "issues", "pull-requests"})
WORKFLOW_LEVEL_WRITE = re.compile(
    r"^\s+(actions|contents|issues|pull-requests):\s+write\s*$", re.MULTILINE
)
AGENTS_80 = TEMPLATE_WORKFLOWS / "agents-80-pr-event-hub.yml"


def _workflow_level_permissions(path: Path) -> dict[str, str]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    block = document.get("permissions") or {}
    if isinstance(block, str):
        if block == "write-all":
            return dict.fromkeys(WRITE_SCOPES, "write")
        return {}
    if not isinstance(block, dict):
        return {}
    return {str(key): str(value) for key, value in block.items()}


def _build_deliberate_break_agents_80(source_text: str) -> str:
    """Restore only the original workflow-level `actions: write` line (literal A4).

    `resolve` inherits the workflow-level `permissions: {contents: read}` block, so
    restoring `actions: write` at workflow level immediately triggers zizmor's
    `excessive-permissions` error without modifying any job.
    """
    with_workflow_write = source_text.replace(
        "permissions:\n  contents: read\n",
        "permissions:\n  actions: write\n  contents: read\n",
        1,
    )
    assert with_workflow_write != source_text, "failed to inject workflow-level actions: write"
    return with_workflow_write


def _zizmor_subprocess_env() -> dict[str, str]:
    """Drop empty GitHub token vars so zizmor does not reject '' (Actions runners set these)."""
    env = {key: value for key, value in os.environ.items() if value != ""}
    env.pop("GH_TOKEN", None)
    env.pop("GITHUB_TOKEN", None)
    return env


def _zizmor_argv() -> list[str]:
    """Prefer a global install; fall back to pipx (Health 51 / keepalive runners)."""
    candidate = shutil.which("zizmor")
    if candidate:
        return [candidate]
    pipx = shutil.which("pipx")
    if pipx:
        return [pipx, "run", "zizmor"]
    raise RuntimeError("zizmor CLI not installed (install zizmor or pipx)")


def _consumer_excessive_permissions_count(
    zizmor_command: list[str],
    *,
    cwd: Path | None = None,
    scopes: tuple[str, ...] = DEFAULT_ZIZMOR_SCOPES,
) -> int:
    workdir = cwd or ROOT
    sarif = subprocess.run(
        [
            *zizmor_command,
            "--config",
            str(ZIZMOR_CONFIG),
            "--format",
            "sarif",
            *scopes,
        ],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=True,
        env=_zizmor_subprocess_env(),
    )
    payload = json.loads(sarif.stdout)
    pattern = re.compile(r"^templates/consumer-repo/")
    return sum(
        1
        for result in payload["runs"][0]["results"]
        if result.get("ruleId") == "zizmor/excessive-permissions"
        and result.get("level") == "error"
        and pattern.search(result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"])
    )


_ACCESS_RANK = {"none": 0, "read": 1, "write": 2}


def _merge_max_access(required: dict[str, str], permissions: object) -> None:
    """Merge scopes by maximum access (none < read < write), independent of job order."""
    if not isinstance(permissions, dict):
        return
    for scope, access in permissions.items():
        key = str(scope)
        value = str(access)
        if _ACCESS_RANK.get(value, 0) >= _ACCESS_RANK.get(required.get(key, "none"), 0):
            required[key] = value


def _callee_required_permissions(callee_path: Path) -> dict[str, str]:
    callee_doc = yaml.safe_load(callee_path.read_text(encoding="utf-8"))
    required: dict[str, str] = {}
    _merge_max_access(required, callee_doc.get("permissions"))
    for job in (callee_doc.get("jobs") or {}).values():
        if not isinstance(job, dict):
            continue
        _merge_max_access(required, job.get("permissions"))
    return required


@pytest.mark.parametrize(
    "job_permissions",
    [
        ({"contents": "read"}, {"contents": "none"}),
        ({"contents": "none"}, {"contents": "read"}),
    ],
)
def test_callee_required_permissions_keep_read_regardless_of_job_order(
    tmp_path: Path, job_permissions: tuple[dict[str, str], dict[str, str]]
) -> None:
    """A later `none` grant must not hide an earlier job's `read` requirement (either order)."""
    first, second = job_permissions
    callee = tmp_path / "reusable-callee.yml"
    callee.write_text(
        yaml.safe_dump(
            {
                "on": {"workflow_call": {}},
                "jobs": {
                    "a": {"permissions": first, "runs-on": "ubuntu-latest", "steps": []},
                    "b": {"permissions": second, "runs-on": "ubuntu-latest", "steps": []},
                    "c": {
                        "permissions": {"issues": "write"},
                        "runs-on": "ubuntu-latest",
                        "steps": [],
                    },
                    "d": {
                        "permissions": {"issues": "read"},
                        "runs-on": "ubuntu-latest",
                        "steps": [],
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    assert _callee_required_permissions(callee) == {"contents": "read", "issues": "write"}


@pytest.mark.parametrize("workflow_name", TARGET_WORKFLOWS)
def test_consumer_workflow_level_permissions_exclude_write_scopes(workflow_name: str) -> None:
    """A1 static half: the seven scoped consumer workflows keep workflow-level grants read-only."""
    permissions = _workflow_level_permissions(TEMPLATE_WORKFLOWS / workflow_name)
    assert permissions, f"missing workflow-level permissions in {workflow_name}"
    assert not any(value == "write" for value in permissions.values()), permissions


@pytest.mark.parametrize("workflow_name", ROOT_COUNTERPART_WORKFLOWS)
def test_root_counterpart_workflow_level_permissions_exclude_write_scopes(
    workflow_name: str,
) -> None:
    """Root counterparts mirror read-only workflow-level permissions."""
    permissions = _workflow_level_permissions(ROOT_WORKFLOWS / workflow_name)
    assert permissions, f"missing workflow-level permissions in root {workflow_name}"
    assert not any(value == "write" for value in permissions.values()), permissions


def _reusable_callers(paths: tuple[Path, ...]) -> list[tuple[Path, str, str, dict]]:
    """Return (caller path, job id, callee filename, job) for every reusable-workflow call."""
    callers = []
    for path in paths:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job_id, job in (document.get("jobs") or {}).items():
            uses = job.get("uses") if isinstance(job, dict) else None
            if not isinstance(uses, str) or "reusable-" not in uses:
                continue
            callee_name = uses.split("/")[-1].split("@")[0]
            callers.append((path, str(job_id), callee_name, job))
    return callers


def _caller_permission_gaps(job: dict, callee_path: Path) -> list[tuple[str, str, object]]:
    """Return (scope, required, granted) for callee scopes the caller job's own grant misses.

    The caller must declare its own `permissions:` mapping; a job that inherits the
    workflow-level block is reported as missing every scope the callee requires.
    """
    granted = job.get("permissions")
    if not isinstance(granted, dict):
        granted = {}
    gaps = []
    for scope, access in _callee_required_permissions(callee_path).items():
        have = granted.get(scope)
        if _ACCESS_RANK.get(str(have), 0) < _ACCESS_RANK.get(access, 0):
            gaps.append((scope, access, have))
    return gaps


REUSABLE_CALLERS = _reusable_callers(
    tuple(TEMPLATE_WORKFLOWS / name for name in CALLER_WORKFLOWS)
    + tuple(ROOT_WORKFLOWS / name for name in ROOT_CALLER_WORKFLOWS)
)


@pytest.mark.parametrize(
    ("caller_path", "job_id", "callee_name", "job"),
    REUSABLE_CALLERS,
    ids=[f"{path.relative_to(ROOT)}:{job_id}" for path, job_id, _, _ in REUSABLE_CALLERS],
)
def test_reusable_caller_job_grant_covers_callee_permissions(
    caller_path: Path, job_id: str, callee_name: str, job: dict
) -> None:
    """Task 4: each reusable caller job grants every scope its callee declares."""
    callee_path = ROOT_WORKFLOWS / callee_name
    assert callee_path.is_file(), f"missing callee {callee_name} referenced by {caller_path}"
    assert isinstance(
        job.get("permissions"), dict
    ), f"{caller_path.name}:{job_id} must declare its own permissions for {callee_name}"
    assert _caller_permission_gaps(job, callee_path) == [], (caller_path.name, job_id, callee_name)


def test_reusable_caller_check_covers_every_named_callee_family() -> None:
    """Task 4: the caller check exercises pr-context, pr-meta, bot-comment and every *-run callee."""
    template_callees = {
        callee for path, _, callee, _ in REUSABLE_CALLERS if path.is_relative_to(TEMPLATE_WORKFLOWS)
    }
    expected = {
        "reusable-pr-context.yml",
        "reusable-20-pr-meta.yml",
        "reusable-bot-comment-handler.yml",
        *(path.name for path in ROOT_WORKFLOWS.glob("reusable-*-run.yml")),
    }
    assert expected - template_callees == set()


@pytest.mark.parametrize(
    "caller_job",
    [
        # Drops actions: write that reusable-20-pr-meta declares.
        {
            "uses": "stranske/Workflows/.github/workflows/reusable-20-pr-meta.yml@main",
            "permissions": {
                "contents": "read",
                "issues": "write",
                "pull-requests": "write",
                "checks": "read",
            },
        },
        # Inherits the workflow-level block instead of declaring a job grant.
        {"uses": "stranske/Workflows/.github/workflows/reusable-20-pr-meta.yml@main"},
    ],
    ids=["missing-scope", "inherits-workflow-level"],
)
def test_caller_permission_gaps_flags_underprivileged_caller(caller_job: dict) -> None:
    """Deliberate break: an under-granted or inheriting caller job is reported."""
    gaps = _caller_permission_gaps(caller_job, ROOT_WORKFLOWS / "reusable-20-pr-meta.yml")
    assert ("actions", "write", None) in gaps


def test_agents_81_job_permissions_match_root_least_privilege() -> None:
    """Task 1: agents-81 jobs grant only the write scopes required by each job's APIs/callees."""
    followups = yaml.safe_load(
        (TEMPLATE_WORKFLOWS / "agents-81-gate-followups.yml").read_text(encoding="utf-8")
    )
    keepalive_root = yaml.safe_load(
        (ROOT_WORKFLOWS / "agents-keepalive-loop.yml").read_text(encoding="utf-8")
    )
    autofix_root = yaml.safe_load(
        (ROOT_WORKFLOWS / "agents-autofix-loop.yml").read_text(encoding="utf-8")
    )

    assert followups["permissions"] == {"contents": "read"}

    followups_jobs = followups["jobs"]
    # keepalive_authority_state.js prepare/finalize/release write via the Contents API
    # under secrets.GITHUB_TOKEN, so evaluate and preflight need contents: write.
    for job_id in ("evaluate", "preflight"):
        expected = {**keepalive_root["jobs"][job_id]["permissions"], "contents": "write"}
        assert followups_jobs[job_id]["permissions"] == expected, job_id

    for job_id in (
        "run-codex",
        "run-claude",
        "run-cursor",
        "run-muse",
        "run-gemini",
        "finish",
    ):
        assert (
            followups_jobs[job_id]["permissions"] == keepalive_root["jobs"][job_id]["permissions"]
        ), job_id

    for job_id in (
        "prepare",
        "autofix",
        "autofix-claude",
        "autofix-cursor",
        "autofix-muse",
        "needs-attention",
        "metrics",
    ):
        assert (
            followups_jobs[job_id]["permissions"] == autofix_root["jobs"][job_id]["permissions"]
        ), job_id


def test_agents_80_read_only_and_handoff_jobs_do_not_overgrant() -> None:
    """Task 1: agents-80 read-only jobs omit write scopes and keepalive_handoff grants only actions:write."""
    hub = yaml.safe_load(
        (TEMPLATE_WORKFLOWS / "agents-80-pr-event-hub.yml").read_text(encoding="utf-8")
    )
    assert hub["permissions"] == {"contents": "read"}
    jobs = hub["jobs"]

    # resolve inherits workflow-level read-only permissions (contents: read).
    assert "permissions" not in jobs["resolve"]
    for job_id in ("resolve", "pr_context"):
        perms = jobs[job_id].get("permissions", hub["permissions"])
        assert not any(access == "write" for access in perms.values()), (job_id, perms)

    assert jobs["keepalive_handoff"]["permissions"] == {
        "contents": "read",
        "actions": "write",
    }


def _job_dispatches_workflow(job: dict) -> bool:
    return any(
        "createWorkflowDispatch" in str((step.get("with") or {}).get("script", ""))
        for step in job.get("steps") or []
        if isinstance(step, dict)
    )


@pytest.mark.parametrize(
    "sweep_path",
    [
        TEMPLATE_WORKFLOWS / "agents-keepalive-sweep.yml",
        ROOT_WORKFLOWS / "agents-keepalive-sweep.yml",
    ],
    ids=["template", "root"],
)
def test_keepalive_sweep_grants_actions_write_only_to_dispatching_jobs(sweep_path: Path) -> None:
    """Task 3: actions: write lives on exactly the sweep jobs that dispatch the keepalive loop."""
    sweep = yaml.safe_load(sweep_path.read_text(encoding="utf-8"))
    assert "actions" not in _workflow_level_permissions(sweep_path)

    dispatching = []
    for job_id, job in sweep["jobs"].items():
        perms = job.get("permissions", sweep["permissions"])
        if _job_dispatches_workflow(job):
            dispatching.append(job_id)
            assert perms.get("actions") == "write", (job_id, perms)
        else:
            assert perms.get("actions") != "write", (job_id, perms)
    assert dispatching, f"expected a loop-dispatching job in {sweep_path}"


def test_deliberate_break_mutation_reintroduces_workflow_level_write() -> None:
    """Deliberate-break helper injects workflow-level actions: write with an inheriting job."""
    mutated = _build_deliberate_break_agents_80(AGENTS_80.read_text(encoding="utf-8"))
    parsed = yaml.safe_load(mutated)
    assert parsed["permissions"]["actions"] == "write"
    assert "permissions" not in parsed["jobs"]["resolve"]
    assert WORKFLOW_LEVEL_WRITE.search(mutated)


@pytest.fixture()
def zizmor_cli() -> list[str]:
    try:
        return _zizmor_argv()
    except RuntimeError as error:
        pytest.skip(str(error))


def test_zizmor_consumer_template_excessive_permissions_count_is_zero(
    zizmor_cli: list[str],
) -> None:
    """A1: fleet scan reports zero error-level excessive-permissions in consumer templates."""
    assert _consumer_excessive_permissions_count(zizmor_cli) == 0


def test_zizmor_deliberate_break_pre_fix_agents_80_raises_count(
    zizmor_cli: list[str], tmp_path: Path
) -> None:
    """A4: restoring workflow-level actions: write on an inheriting job raises count >= 1."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    mutated_path = tmp_path / "templates/consumer-repo/.github/workflows/agents-80-pr-event-hub.yml"
    mutated_path.parent.mkdir(parents=True)
    mutated_path.write_text(
        _build_deliberate_break_agents_80(AGENTS_80.read_text(encoding="utf-8")),
        encoding="utf-8",
    )
    broken = _consumer_excessive_permissions_count(
        zizmor_cli,
        cwd=tmp_path,
        scopes=("templates/consumer-repo/.github/workflows",),
    )
    assert broken >= 1, f"expected deliberate-break count >= 1, got {broken}"
    assert _consumer_excessive_permissions_count(zizmor_cli) == 0


def test_health_74_template_drift_exits_zero() -> None:
    """A3: Health 74 checker exits 0 (scripts/consumer_sync/check_template_drift.py)."""
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_template_drift.py")],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        check=True,
    )
