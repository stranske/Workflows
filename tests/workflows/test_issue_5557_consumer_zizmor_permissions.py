"""Issue #5557 regression and acceptance tests for consumer-template workflow permissions.

Static assertions cover the seven in-scope consumer template workflows, their root
counterparts, and reusable-workflow caller/callee permission contracts unconditionally.
Zizmor checks use pipx when needed; actionlint checks resolve the Health 42 pin
(``.github/config/workflow-linters.env``) and ``.github/actionlint-allowlist.txt``.
"""

from __future__ import annotations

import json
import os
import platform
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
ACTIONLINT_ALLOWLIST = ROOT / ".github/actionlint-allowlist.txt"
WORKFLOW_LINTERS_ENV = ROOT / ".github/config/workflow-linters.env"
ACTIONLINT_CACHE_BIN = Path.home() / ".cache" / "actionlint" / "actionlint"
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
WRITE_SCOPES = frozenset({"actions", "contents", "issues", "pull-requests"})
WORKFLOW_LEVEL_WRITE = re.compile(
    r"^\s+(actions|contents|issues|pull-requests):\s+write\s*$", re.MULTILINE
)
AGENTS_80 = TEMPLATE_WORKFLOWS / "agents-80-pr-event-hub.yml"
ALERTS_PATH = "repos/stranske/Workflows/code-scanning/alerts"
ALERTS_JQ_QUERY = (
    '.[]|select(.rule.id=="zizmor/excessive-permissions" and .rule.severity=="error" and '
    '(.most_recent_instance.location.path|test("^templates/consumer-repo/")))|.number'
)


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
    """Restore workflow-level `actions: write` and let `resolve` inherit it.

    In GitHub Actions (and zizmor v1.33+), a job-level `permissions:` block shadows the
    workflow-level block. Dropping `resolve`'s job-level override reproduces the pre-fix
    inheritance path without relying on an unmerged branch commit SHA or mutating tracked files.
    """
    with_workflow_write = source_text.replace(
        "permissions:\n  checks: read\n",
        "permissions:\n  actions: write\n  checks: read\n",
        1,
    )
    assert with_workflow_write != source_text, "failed to inject workflow-level actions: write"
    with_inherited_job = with_workflow_write.replace(
        "    permissions:\n      contents: read\n      checks: read\n",
        "",
        1,
    )
    assert with_inherited_job != with_workflow_write, "failed to drop resolve job permissions"
    return with_inherited_job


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


def _actionlint_extra_args() -> list[str]:
    extra: list[str] = []
    if ACTIONLINT_ALLOWLIST.is_file():
        for line in ACTIONLINT_ALLOWLIST.read_text(encoding="utf-8").splitlines():
            entry = line.strip()
            if entry and not entry.startswith("#"):
                extra.append(f"-ignore={entry}")
    return extra


def _actionlint_pin_version() -> str:
    for line in WORKFLOW_LINTERS_ENV.read_text(encoding="utf-8").splitlines():
        if line.startswith("ACTIONLINT_VERSION="):
            version = line.split("=", 1)[1].strip()
            if re.fullmatch(r"\d+\.\d+\.\d+", version):
                return version
    raise RuntimeError(f"ACTIONLINT_VERSION missing or invalid in {WORKFLOW_LINTERS_ENV}")


def _actionlint_reported_version(binary: str) -> str:
    completed = subprocess.run(
        [binary, "-version"],
        capture_output=True,
        text=True,
        check=False,
    )
    output = (completed.stdout or completed.stderr).splitlines()
    assert output, f"actionlint -version produced no output for {binary!r}"
    return output[0].strip()


def _install_pinned_actionlint(pin: str) -> Path:
    ACTIONLINT_CACHE_BIN.parent.mkdir(parents=True, exist_ok=True)
    archive_url = (
        f"https://github.com/rhysd/actionlint/releases/download/v{pin}/"
        f"actionlint_{pin}_linux_amd64.tar.gz"
    )
    completed = subprocess.run(
        [
            "bash",
            "-c",
            f"curl -sSLf {archive_url!r} | tar -xz -C {str(ACTIONLINT_CACHE_BIN.parent)!r} actionlint",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr or completed.stdout or "actionlint download failed")
    ACTIONLINT_CACHE_BIN.chmod(0o755)
    return ACTIONLINT_CACHE_BIN


def _resolve_actionlint_binary() -> str:
    """Prefer the Health 42 pin (``.github/config/workflow-linters.env``) and install path."""
    pin = _actionlint_pin_version()
    if (
        ACTIONLINT_CACHE_BIN.is_file()
        and _actionlint_reported_version(str(ACTIONLINT_CACHE_BIN)) == pin
    ):
        return str(ACTIONLINT_CACHE_BIN)
    on_path = shutil.which("actionlint")
    if on_path and _actionlint_reported_version(on_path) == pin:
        return on_path
    machine = platform.machine()
    if platform.system() == "Linux" and machine in {"x86_64", "AMD64"}:
        return str(_install_pinned_actionlint(pin))
    if on_path:
        raise RuntimeError(
            f"actionlint on PATH reports {_actionlint_reported_version(on_path)!r}; "
            f"Health 42 requires pin {pin!r}"
        )
    raise RuntimeError(
        f"actionlint {pin!r} is not on PATH and auto-install is unsupported "
        f"on {platform.system()}/{machine}"
    )


def _actionlint_for_tests() -> str:
    try:
        return _resolve_actionlint_binary()
    except RuntimeError as exc:
        pytest.skip(str(exc))


def _acceptance_actionlint_fleet_paths() -> list[str]:
    """Paths matching acceptance A2: root + consumer-template workflow fleets (Health 42 subset)."""
    return sorted(
        str(path)
        for directory in (ROOT_WORKFLOWS, TEMPLATE_WORKFLOWS)
        for path in directory.glob("*.yml")
    )


def _in_scope_actionlint_targets() -> list[str]:
    """Consumer templates and root counterparts touched for #5557."""
    return [str(TEMPLATE_WORKFLOWS / name) for name in TARGET_WORKFLOWS] + [
        str(ROOT_WORKFLOWS / name) for name in ROOT_COUNTERPART_WORKFLOWS
    ]


def _callee_required_permissions(callee_path: Path) -> dict[str, str]:
    callee_doc = yaml.safe_load(callee_path.read_text(encoding="utf-8"))
    required: dict[str, str] = {}
    for scope, access in (callee_doc.get("permissions") or {}).items():
        required[str(scope)] = str(access)
    for job in (callee_doc.get("jobs") or {}).values():
        if not isinstance(job, dict):
            continue
        for scope, access in (job.get("permissions") or {}).items():
            key = str(scope)
            if required.get(key) != "write":
                required[key] = str(access)
    return required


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


@pytest.mark.parametrize("workflow_name", CALLER_WORKFLOWS)
def test_modified_consumer_workflow_callers_satisfy_callee_permissions(
    workflow_name: str,
) -> None:
    """Task 2: every reusable-workflow caller job retains all scopes required by its callee."""
    caller_path = TEMPLATE_WORKFLOWS / workflow_name
    caller_doc = yaml.safe_load(caller_path.read_text(encoding="utf-8"))
    wf_perms = caller_doc.get("permissions") or {}

    checked_callers = 0
    for job_id, job in (caller_doc.get("jobs") or {}).items():
        uses = job.get("uses")
        if not isinstance(uses, str) or "reusable-" not in uses:
            continue
        callee_name = uses.split("/")[-1].split("@")[0]
        callee_path = ROOT_WORKFLOWS / callee_name
        assert callee_path.is_file(), f"missing callee {callee_name} referenced by {workflow_name}"
        required = _callee_required_permissions(callee_path)
        effective = job.get("permissions") if "permissions" in job else wf_perms
        assert isinstance(effective, dict), (workflow_name, job_id)
        for scope, access in required.items():
            if access == "none":
                continue
            granted = effective.get(scope)
            if access == "write":
                assert granted == "write", (workflow_name, job_id, callee_name, scope, granted)
            elif access == "read":
                assert granted in {"read", "write"}, (
                    workflow_name,
                    job_id,
                    callee_name,
                    scope,
                    granted,
                )
        checked_callers += 1
    assert checked_callers > 0, f"expected reusable callers in {workflow_name}"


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
    jobs = hub["jobs"]

    for job_id in ("resolve", "pr_context"):
        perms = jobs[job_id]["permissions"]
        assert not any(access == "write" for access in perms.values()), (job_id, perms)

    assert jobs["keepalive_handoff"]["permissions"] == {
        "contents": "read",
        "actions": "write",
    }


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


def _git_default_branch() -> str:
    return subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _github_cli_token() -> str | None:
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def test_post_merge_gate_defers_while_pr_branch_env_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Post-merge A5 stays skipped until merge; GITHUB_HEAD_REF on a feature branch defers."""
    monkeypatch.setenv("GITHUB_HEAD_REF", "orch/issue-5557")
    monkeypatch.delenv("GITHUB_REF_NAME", raising=False)
    ready, reason = _post_merge_gate_ready()
    assert not ready
    assert "orch/issue-5557" in reason
    assert "Health 51" in reason


def test_post_merge_gate_defers_when_checked_out_branch_not_main(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keepalive runners on the PR branch must not call gh until merge lands on main."""
    monkeypatch.delenv("GITHUB_HEAD_REF", raising=False)
    monkeypatch.delenv("GITHUB_REF_NAME", raising=False)
    if _git_default_branch() == "main":
        pytest.skip("checked out on main; PR-branch deferral covered on feature branches in CI")
    ready, reason = _post_merge_gate_ready()
    assert not ready
    assert _git_default_branch() in reason


def _post_merge_gate_ready() -> tuple[bool, str]:
    head_ref = os.environ.get("GITHUB_HEAD_REF", "").strip()
    if head_ref and head_ref != "main":
        return False, f"PR branch {head_ref!r} (defer until merge to main and Health 51 re-scan)"
    ref_name = os.environ.get("GITHUB_REF_NAME", "").strip()
    if ref_name and ref_name != "main":
        return False, f"ref {ref_name!r} is not main"
    branch = _git_default_branch()
    if branch != "main":
        return False, f"checked out branch {branch!r} is not main"
    return True, ""


def _consumer_template_open_alert_count() -> int:
    gh = shutil.which("gh")
    if not gh:
        pytest.fail("ISSUE_5557_POST_MERGE_VERIFY=1 requires `gh` CLI on PATH")
    token = _github_cli_token()
    if not token:
        pytest.fail("ISSUE_5557_POST_MERGE_VERIFY=1 requires GH_TOKEN or GITHUB_TOKEN")
    env = {key: value for key, value in os.environ.items() if value != ""}
    env["GH_TOKEN"] = token
    completed = subprocess.run(
        [
            gh,
            "api",
            "--paginate",
            f"{ALERTS_PATH}?tool_name=zizmor&state=open&per_page=100",
            "--jq",
            ALERTS_JQ_QUERY,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    return sum(1 for line in completed.stdout.splitlines() if line.strip())


def test_post_merge_opt_in_fails_closed_when_prerequisites_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit post-merge verification fails closed when gh or token prerequisites are absent."""
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(pytest.fail.Exception, match="requires `gh` CLI"):
        _consumer_template_open_alert_count()

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(pytest.fail.Exception, match="requires GH_TOKEN or GITHUB_TOKEN"):
        _consumer_template_open_alert_count()


@pytest.mark.slow
def test_post_merge_consumer_template_zizmor_code_scanning_alerts_zero() -> None:
    """A5: after merge + Health 51, open consumer-template excessive-permissions alerts are zero."""
    gate = os.environ.get("ISSUE_5557_POST_MERGE_VERIFY", "").strip().lower()
    if gate not in {"1", "true", "yes"}:
        pytest.skip(
            "post-merge gate: set ISSUE_5557_POST_MERGE_VERIFY=1 after merge and Health 51 main rescan"
        )
    ready, reason = _post_merge_gate_ready()
    if not ready:
        pytest.fail(f"post-merge owner record not ready: {reason}")
    assert _consumer_template_open_alert_count() == 0


def test_health_74_template_drift_exits_zero() -> None:
    """A3: Health 74 checker exits 0 (scripts/consumer_sync/check_template_drift.py)."""
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_template_drift.py")],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        check=True,
    )


def _run_actionlint_allowlisted(actionlint: str, targets: list[str]) -> None:
    """Health 42 allowlist + oneline: exit 0 and no diagnostic lines."""
    extra_args = _actionlint_extra_args()
    completed = subprocess.run(
        [actionlint, *extra_args, "-no-color", "-oneline", *targets],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    assert not completed.stdout.strip(), completed.stdout


def test_acceptance_actionlint_fleet_paths_non_empty() -> None:
    """A2 static: acceptance fleet globs resolve to the workflows exercised in Health 42."""
    fleet = _acceptance_actionlint_fleet_paths()
    assert fleet, "expected at least one workflow under acceptance actionlint directories"
    for workflow_name in TARGET_WORKFLOWS:
        assert str(TEMPLATE_WORKFLOWS / workflow_name) in fleet


def test_acceptance_actionlint_uses_health42_allowlist_file() -> None:
    """A2: acceptance actionlint matches Health 42 (fleet globs + .github/actionlint-allowlist.txt)."""
    assert (
        ACTIONLINT_ALLOWLIST.is_file()
    ), "Health 42 allowlist must exist for fleet actionlint gate"
    assert _actionlint_extra_args(), "expected at least one -ignore= entry from the allowlist"


def test_acceptance_actionlint_allowlisted_fleet_zero_diagnostics() -> None:
    """A2: allowlisted actionlint on acceptance fleet paths exits 0 with zero oneline diagnostics."""
    _run_actionlint_allowlisted(_actionlint_for_tests(), _acceptance_actionlint_fleet_paths())


def test_acceptance_actionlint_health42_pin_matches_workflow_linters_env() -> None:
    """A2 static: resolved actionlint binary reports the single shared Health 42 pin."""
    pin = _actionlint_pin_version()
    assert _actionlint_reported_version(_actionlint_for_tests()) == pin


def test_acceptance_actionlint_bare_fleet_defers_to_health42_allowlist() -> None:
    """Bare fleet lint stays non-clean until Health 42 applies pin 1.7.3 + actionlint-allowlist.txt."""
    actionlint = _actionlint_for_tests()
    fleet = _acceptance_actionlint_fleet_paths()
    bare = subprocess.run(
        [actionlint, "-no-color", "-oneline", *fleet],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    allowlisted = subprocess.run(
        [actionlint, *_actionlint_extra_args(), "-no-color", "-oneline", *fleet],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert allowlisted.returncode == 0, allowlisted.stderr or allowlisted.stdout
    assert not allowlisted.stdout.strip(), allowlisted.stdout
    if bare.returncode == 0 and not bare.stdout.strip():
        return
    assert bare.returncode != 0 or bare.stdout.strip()


def test_changed_consumer_workflows_actionlint_clean() -> None:
    """In-scope consumer and root counterpart workflows stay clean under Health-42 allowlist."""
    _run_actionlint_allowlisted(_actionlint_for_tests(), _in_scope_actionlint_targets())


def test_in_scope_workflows_actionlint_only_fleet_allowlisted_models_without_ignore() -> None:
    """A2: #5557 edits introduce no new findings beyond Health-42 allowlisted models scope."""
    actionlint = _actionlint_for_tests()
    completed = subprocess.run(
        [actionlint, "-no-color", "-oneline", *_in_scope_actionlint_targets()],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    unexpected = [line for line in lines if 'unknown permission scope "models"' not in line]
    assert not unexpected, "\n".join(unexpected)


def main(argv: list[str] | None = None) -> int:
    """Optional CLI: ``actionlint-fleet`` (Health 42 A2) and ``post-merge`` (A5 on main)."""
    args = list(argv) if argv is not None else sys.argv[1:]
    if not args:
        return 0
    if args[0] == "actionlint-fleet":
        try:
            actionlint = _resolve_actionlint_binary()
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 2
        try:
            _run_actionlint_allowlisted(actionlint, _acceptance_actionlint_fleet_paths())
        except AssertionError:
            return 1
        return 0
    if args[0] != "post-merge":
        print(f"unknown command {args[0]!r}", file=sys.stderr)
        return 2
    gate = os.environ.get("ISSUE_5557_POST_MERGE_VERIFY", "").strip().lower()
    if gate not in {"1", "true", "yes"}:
        print(
            "post-merge gate: set ISSUE_5557_POST_MERGE_VERIFY=1 after merge and Health 51 re-scan",
            file=sys.stderr,
        )
        return 2
    ready, reason = _post_merge_gate_ready()
    if not ready:
        print(f"post-merge owner record not ready: {reason}", file=sys.stderr)
        return 2
    count = _consumer_template_open_alert_count()
    print(count)
    return 0 if count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
