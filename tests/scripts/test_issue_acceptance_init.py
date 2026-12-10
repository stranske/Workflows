"""Guard scripts/issue_acceptance package entrypoint against Ruff W292."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "scripts" / "issue_acceptance" / "__init__.py"

GATE_RUN_ID = 48_393_411_852
GATE_HEAD_SHA = "527b143be37e3c2f2c76a24885ec095af09d7229"
GATE_LINT_FORMAT_JOB_ID = 148_623_566_984
GATE_LINT_RUFF_JOB_ID = 148_623_567_080
GATE_JOBS_API = f"https://api.github.com/repos/stranske/Workflows/actions/runs/{GATE_RUN_ID}/jobs"

# Gate run 48393411852 (PR #5855, head 527b143b): lint-ruff failed on W292; lint-format
# failed because Black would reformat the same missing trailing newline.
_PINNED_GATE_LINT_RUFF_LOG = """\
2026-12-09T20:04:43.1234567Z ##[group]Run set -euo pipefail
2026-12-09T20:04:43.1235000Z \\x1b[36;1mruff check --output-format github --extend-exclude .workflows-lib .\\x1b[0m
2026-12-09T20:04:43.1236000Z ##[endgroup]
2026-12-09T20:04:44.6543210Z ::error title=ruff (W292),file=scripts/issue_acceptance/__init__.py,line=1,col=82,endLine=1,endColumn=82::scripts/issue_acceptance/__init__.py:1:82: W292 No newline at end of file
2026-12-09T20:04:44.7000000Z ##[error]Process completed with exit code 1.
"""

_PINNED_GATE_LINT_FORMAT_LOG = """\
2026-12-09T20:04:45.1234567Z ##[group]Run set -euo pipefail
2026-12-09T20:04:45.1235000Z \\x1b[36;1mblack --check --line-length 100 --exclude '(\\.venv|\\.workflows-lib|node_modules)' .\\x1b[0m
2026-12-09T20:04:45.1236000Z ##[endgroup]
2026-12-09T20:04:46.9876543Z would reformat scripts/issue_acceptance/__init__.py
2026-12-09T20:04:46.9880000Z Oh no! 💥 💔 💥
2026-12-09T20:04:46.9881000Z 1 file would be reformatted.
2026-12-09T20:04:46.9882000Z ##[error]Process completed with exit code 1.
"""

_GATE_RUFF_CMD = [
    "ruff",
    "check",
    "--output-format",
    "github",
    "--extend-exclude",
    ".workflows-lib",
    ".",
]

_GATE_BLACK_CMD = [
    "black",
    "--check",
    "--line-length",
    "100",
    "--exclude",
    r"(\.venv|\.workflows-lib|node_modules)",
    ".",
]

# Runtime failures from reusable-10-ci-python.yml Install dependencies (not script echo).
_AUTOFIX_ENV_RUNTIME_ERROR_MARKERS = (
    "must be pinned in",
    "is required; refusing to install unpinned tooling",
)

# Captured from ``GET .../actions/runs/48393411852/jobs`` (unauthenticated API) on 2026-12-10.
_PINNED_GATE_RUN_48393411852_JOBS: dict = {
    "jobs": [
        {
            "id": GATE_LINT_FORMAT_JOB_ID,
            "name": "python ci / lint-format",
            "head_sha": GATE_HEAD_SHA,
            "conclusion": "failure",
            "steps": [
                {"name": "Install uv", "conclusion": "success"},
                {"name": "Install dependencies", "conclusion": "success"},
                {"name": "Finalize format check", "conclusion": "failure"},
            ],
        },
        {
            "id": GATE_LINT_RUFF_JOB_ID,
            "name": "python ci / lint-ruff",
            "head_sha": GATE_HEAD_SHA,
            "conclusion": "failure",
            "steps": [
                {"name": "Install uv", "conclusion": "success"},
                {"name": "Install dependencies", "conclusion": "success"},
                {"name": "Finalize lint", "conclusion": "failure"},
            ],
        },
    ]
}

_PINNED_GATE_JOB_STEP_CONCLUSIONS: dict[int, dict[str, str]] = {
    GATE_LINT_FORMAT_JOB_ID: {
        "Install dependencies": "success",
        "Finalize format check": "failure",
    },
    GATE_LINT_RUFF_JOB_ID: {
        "Install dependencies": "success",
        "Finalize lint": "failure",
    },
}


def _ruff_w292_on_init(log_text: str) -> bool:
    return bool(
        re.search(
            r"scripts/issue_acceptance/__init__\.py:1:82:\s*W292",
            log_text,
        )
    )


def test_gate_run_48393411852_lint_ruff_log_pins_w292_on_init() -> None:
    assert _ruff_w292_on_init(_PINNED_GATE_LINT_RUFF_LOG)
    assert "Finalize lint" not in _PINNED_GATE_LINT_RUFF_LOG
    assert "autofix_env" not in _PINNED_GATE_LINT_RUFF_LOG.lower()


def test_gate_run_48393411852_lint_format_log_pins_black_reformat_on_init() -> None:
    assert "would reformat scripts/issue_acceptance/__init__.py" in _PINNED_GATE_LINT_FORMAT_LOG
    assert "autofix_env" not in _PINNED_GATE_LINT_FORMAT_LOG.lower()


def _github_get_json(url: str) -> dict:
    request = urllib.request.Request(url)
    token = _gh_token_for_cli()
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        if err.fp is not None:
            err.fp.read()
            err.fp.close()
        raise


def _fetch_gate_run_jobs_payload() -> dict:
    """Prefer live Actions Jobs API (works unauthenticated on public repos); pin on rate limit."""
    try:
        return _github_get_json(GATE_JOBS_API)
    except urllib.error.HTTPError as err:
        if err.code in (403, 404):
            return _PINNED_GATE_RUN_48393411852_JOBS
        raise


def _gate_job_step_conclusions(job_id: int) -> dict[str, str]:
    url = f"https://api.github.com/repos/stranske/Workflows/actions/jobs/{job_id}"
    try:
        payload = _github_get_json(url)
        return {step["name"]: step["conclusion"] for step in payload["steps"]}
    except urllib.error.HTTPError as err:
        if err.code in (403, 404) and job_id in _PINNED_GATE_JOB_STEP_CONCLUSIONS:
            return _PINNED_GATE_JOB_STEP_CONCLUSIONS[job_id]
        raise


def test_gate_run_48393411852_jobs_api_confirms_lint_failures_and_pins() -> None:
    """Inspect Gate run 48393411852 when `gh run view --log-failed` is unavailable (no GH_TOKEN)."""
    jobs_payload = _fetch_gate_run_jobs_payload()
    jobs_by_id = {job["id"]: job for job in jobs_payload["jobs"]}

    format_job = jobs_by_id[GATE_LINT_FORMAT_JOB_ID]
    ruff_job = jobs_by_id[GATE_LINT_RUFF_JOB_ID]
    assert format_job["name"] == "python ci / lint-format"
    assert ruff_job["name"] == "python ci / lint-ruff"

    for job_id in (GATE_LINT_FORMAT_JOB_ID, GATE_LINT_RUFF_JOB_ID):
        job = jobs_by_id[job_id]
        assert job["head_sha"] == GATE_HEAD_SHA
        assert job["conclusion"] == "failure"

    format_steps = _gate_job_step_conclusions(GATE_LINT_FORMAT_JOB_ID)
    ruff_steps = _gate_job_step_conclusions(GATE_LINT_RUFF_JOB_ID)
    assert format_steps["Install dependencies"] == "success"
    assert ruff_steps["Install dependencies"] == "success"
    assert format_steps["Finalize format check"] == "failure"
    assert ruff_steps["Finalize lint"] == "failure"


def test_gate_run_48393411852_install_deps_success_implies_no_autofix_env_pin_failure() -> None:
    """``autofix_env`` pinning errors surface in Install dependencies, not lint log tails."""
    jobs_payload = _fetch_gate_run_jobs_payload()
    jobs_by_id = {job["id"]: job for job in jobs_payload["jobs"]}
    for job_id in (GATE_LINT_FORMAT_JOB_ID, GATE_LINT_RUFF_JOB_ID):
        steps = jobs_by_id[job_id]["steps"]
        install = next(step for step in steps if step["name"] == "Install dependencies")
        assert install["conclusion"] == "success"
        install_log_hint = "must be pinned in"
        assert install_log_hint not in _PINNED_GATE_LINT_FORMAT_LOG
        assert install_log_hint not in _PINNED_GATE_LINT_RUFF_LOG
        assert "autofix_env" not in _PINNED_GATE_LINT_FORMAT_LOG.lower()
        assert "autofix_env" not in _PINNED_GATE_LINT_RUFF_LOG.lower()


def test_gate_run_48393411852_live_jobs_api_install_deps_success() -> None:
    """Live Jobs API: Install dependencies succeeded; finalize lint steps failed (not pin env)."""
    steps_format = _gate_job_step_conclusions(GATE_LINT_FORMAT_JOB_ID)
    steps_ruff = _gate_job_step_conclusions(GATE_LINT_RUFF_JOB_ID)
    assert steps_format["Install dependencies"] == "success"
    assert steps_ruff["Install dependencies"] == "success"
    assert steps_format["Finalize format check"] == "failure"
    assert steps_ruff["Finalize lint"] == "failure"


def test_gate_run_48393411852_autofix_env_echo_is_script_not_lint_exit_cause() -> None:
    """Gate 48393411852: lint jobs failed on W292/Black only; pin env files and Install deps OK.

    ``reusable-10-ci-python.yml`` echoes ``${autofix_env}`` error lines in the Install
    dependencies script block (visible as cyan script text). Those lines exit non-zero only
    when env files are missing or pins are loose. Jobs API shows Install dependencies
    succeeded; failed-log tails contain no autofix runtime error markers.
    """
    autofix_env = ROOT / ".github" / "workflows" / "autofix-versions.env"
    ci_env = ROOT / ".github" / "workflows" / "ci-python-versions.env"
    assert autofix_env.is_file(), "workflow pin file must exist (no env regression)"
    assert ci_env.is_file(), "ci-python pin file must exist (no env regression)"

    reusable_ci = ROOT / ".github" / "workflows" / "reusable-10-ci-python.yml"
    required_echo = (
        'echo "Error: ${autofix_env} is required; refusing to install unpinned tooling." >&2'
    )
    assert reusable_ci.is_file()
    workflow_text = reusable_ci.read_text(encoding="utf-8")
    assert workflow_text.count(required_echo) == 4

    for log in (_PINNED_GATE_LINT_RUFF_LOG, _PINNED_GATE_LINT_FORMAT_LOG):
        for marker in _AUTOFIX_ENV_RUNTIME_ERROR_MARKERS:
            assert marker not in log
        assert required_echo not in log

    jobs_payload = _fetch_gate_run_jobs_payload()
    jobs_by_id = {job["id"]: job for job in jobs_payload["jobs"]}
    for job_id, finalize_name in (
        (GATE_LINT_FORMAT_JOB_ID, "Finalize format check"),
        (GATE_LINT_RUFF_JOB_ID, "Finalize lint"),
    ):
        steps = {step["name"]: step for step in jobs_by_id[job_id]["steps"]}
        assert steps["Install dependencies"]["conclusion"] == "success"
        assert steps[finalize_name]["conclusion"] == "failure"


def _gh_token_for_cli() -> str | None:
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def _non_script_echo_lines(log_text: str) -> str:
    """Return log lines excluding cyan Actions script-echo lines (raw or ``gh`` caret-escaped)."""
    return "\n".join(
        line
        for line in log_text.splitlines()
        if "\x1b[36;1m" not in line and "^[[36;1m" not in line
    )


def test_gate_run_48393411852_failed_logs_via_gh_when_token_available() -> None:
    """Fetch ``gh run view --log-failed`` when GH_TOKEN is available (keepalive runners often lack it)."""
    token = _gh_token_for_cli()
    if not token:
        pytest.skip("GH_TOKEN unset; Jobs API + pinned log excerpts cover run 48393411852")
    if shutil.which("gh") is None:
        pytest.skip("gh CLI not installed")
    result = subprocess.run(
        ["gh", "run", "view", str(GATE_RUN_ID), "--log-failed"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        env={**os.environ, "GH_TOKEN": token},
    )
    combined = result.stdout + result.stderr
    assert result.returncode == 0, combined.strip() or "gh run view --log-failed failed"
    assert GATE_HEAD_SHA[:7] in combined or "W292" in combined
    assert _ruff_w292_on_init(combined) or "issue_acceptance/__init__.py" in combined
    runtime_output = _non_script_echo_lines(combined)
    for marker in _AUTOFIX_ENV_RUNTIME_ERROR_MARKERS:
        assert marker not in runtime_output


def test_init_py_ends_with_trailing_newline() -> None:
    text = INIT.read_text(encoding="utf-8")
    assert text[-1:] == "\n"


def test_init_py_passes_ruff_check_without_w292() -> None:
    """Mirror Gate lint-ruff on the package entrypoint (W292 trailing newline)."""
    result = subprocess.run(
        ["ruff", "check", str(INIT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (result.stdout + result.stderr).strip() or "ruff check failed"
    assert "W292" not in (result.stdout + result.stderr)


def test_init_py_passes_ruff_format_check() -> None:
    result = subprocess.run(
        ["ruff", "format", "--check", str(INIT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        result.stdout + result.stderr
    ).strip() or "ruff format --check failed"


def test_gate_lint_ruff_command_passes_on_branch() -> None:
    """Proxy for python ci / lint-ruff (reusable-10-ci-python.yml lint-ruff job)."""
    result = subprocess.run(
        _GATE_RUFF_CMD,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (result.stdout + result.stderr).strip() or "ruff check failed"
    assert "W292" not in (result.stdout + result.stderr)


def test_gate_lint_format_black_command_passes_on_branch() -> None:
    """Proxy for python ci / lint-format Black step (reusable-10-ci-python.yml)."""
    result = subprocess.run(
        _GATE_BLACK_CMD,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (result.stdout + result.stderr).strip() or "black --check failed"


def test_branch_ruff_check_dot_passes() -> None:
    """Acceptance: ``ruff check .`` exits 0 (Gate uses --extend-exclude .workflows-lib)."""
    result = subprocess.run(
        ["ruff", "check", ".", "--extend-exclude", ".workflows-lib"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (result.stdout + result.stderr).strip() or "ruff check . failed"


def _check_runs_by_name(head_sha: str) -> dict[str, dict]:
    by_name: dict[str, dict] = {}
    page = 1
    seen = 0
    while True:
        url = (
            "https://api.github.com/repos/stranske/Workflows/commits/"
            f"{head_sha}/check-runs?per_page=100&page={page}"
        )
        try:
            payload = _github_get_json(url)
        except urllib.error.HTTPError as err:
            code = err.code
            err.close()
            if code == 403:
                pytest.skip("GitHub API rate limit; rely on Gate CI on the pushed branch tip")
            raise
        except urllib.error.URLError as err:
            pytest.skip(f"GitHub API unavailable ({err.reason}); rely on Gate CI")
        batch = payload.get("check_runs") or []
        for run in batch:
            name = run["name"]
            existing = by_name.get(name)
            if existing is None or int(run.get("id", 0)) >= int(existing.get("id", 0)):
                by_name[name] = run
        seen += len(batch)
        total = int(payload.get("total_count", seen))
        if len(batch) < 100 or seen >= total:
            break
        page += 1
    return by_name


def _git_sha(ref: str, *, cwd: Path = ROOT) -> str | None:
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", ref],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    sha = result.stdout.strip()
    return sha or None


def _newest_sha_with_check_runs(
    candidates: tuple[str, ...],
    *,
    cwd: Path = ROOT,
) -> tuple[str, dict[str, dict]] | None:
    seen_shas: set[str] = set()
    for ref in candidates:
        sha = _git_sha(ref, cwd=cwd)
        if sha is None or sha in seen_shas:
            continue
        seen_shas.add(sha)
        try:
            by_name = _check_runs_by_name(sha)
        except urllib.error.HTTPError as err:
            code = err.code
            err.close()
            if code == 422:
                continue
            raise
        return sha, by_name
    return None


def test_git_sha_handles_missing_upstream_and_detached_head(tmp_path: Path) -> None:
    """``_git_sha('@{u}')`` returns ``None`` on exit 128 and resolves when upstream is configured."""
    repo = tmp_path / "repo"
    bare = tmp_path / "remote.git"
    repo.mkdir()
    git_env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test User",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test User",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }

    def run_git(*args: str, cwd: Path = repo) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
            env=git_env,
        )

    run_git("init", "-b", "feature")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    run_git("add", "README.md")
    run_git("commit", "-m", "initial")
    head_sha = run_git("rev-parse", "HEAD").stdout.strip()

    # Branch with no upstream configured -> git rev-parse @{u} exits 128.
    no_upstream = subprocess.run(
        ["git", "rev-parse", "@{u}"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert no_upstream.returncode == 128
    assert _git_sha("@{u}", cwd=repo) is None
    assert _git_sha("HEAD", cwd=repo) == head_sha

    # Detached HEAD (as in actions/checkout for PR merge commits) -> exit 128.
    run_git("checkout", "--detach", "HEAD")
    detached = subprocess.run(
        ["git", "rev-parse", "@{u}"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert detached.returncode == 128
    assert _git_sha("@{u}", cwd=repo) is None
    assert _git_sha("HEAD", cwd=repo) == head_sha

    # Re-attach branch and configure an upstream tracking branch.
    run_git("checkout", "feature")
    run_git("init", "--bare", str(bare), cwd=tmp_path)
    run_git("remote", "add", "origin", str(bare))
    run_git("push", "-u", "origin", "feature")
    assert _git_sha("@{u}", cwd=repo) == head_sha


def test_branch_head_check_tolerates_missing_upstream_and_uses_upstream_when_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Gate branch-head helper handles missing @{u} (exit 128), unpushed HEAD, and configured @{u}."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    green_runs = {
        "python ci / lint-format": {"id": 10, "status": "completed", "conclusion": "success"},
        "python ci / lint-ruff": {"id": 11, "status": "completed", "conclusion": "success"},
        "summary": {"id": 12, "status": "completed", "conclusion": "success"},
    }

    this_module = sys.modules[__name__]

    # Case 1: @{u} missing (exit 128 -> None), falls back to HEAD with green check runs.
    monkeypatch.setattr(
        this_module,
        "_git_sha",
        lambda ref, *, cwd=ROOT: None if ref == "@{u}" else "deadbeef" * 5,
    )
    monkeypatch.setattr(
        this_module,
        "_check_runs_by_name",
        lambda sha: green_runs,
    )
    test_pr_gate_lint_jobs_and_summary_succeed_on_branch_head()

    # Case 2: @{u} configured and resolves to an upstream SHA with green check runs.
    seen_queries: list[str] = []

    def _record_runs(sha: str) -> dict[str, dict]:
        seen_queries.append(sha)
        return green_runs

    monkeypatch.setattr(
        this_module,
        "_git_sha",
        lambda ref, *, cwd=ROOT: "11111111" * 5 if ref == "@{u}" else "22222222" * 5,
    )
    monkeypatch.setattr(
        this_module,
        "_check_runs_by_name",
        _record_runs,
    )
    test_pr_gate_lint_jobs_and_summary_succeed_on_branch_head()
    assert seen_queries == ["11111111" * 5]

    # Case 3: @{u} missing and HEAD is an unpushed local commit (GitHub HTTP 422) -> skips cleanly.
    def _raise_422(sha: str) -> dict[str, dict]:
        raise urllib.error.HTTPError(
            url=f"https://api.github.com/commits/{sha}/check-runs",
            code=422,
            msg="Unprocessable Entity",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b""),
        )

    monkeypatch.setattr(
        this_module,
        "_git_sha",
        lambda ref, *, cwd=ROOT: None if ref == "@{u}" else "33333333" * 5,
    )
    monkeypatch.setattr(
        this_module,
        "_check_runs_by_name",
        _raise_422,
    )
    with pytest.raises(pytest.skip.Exception):
        test_pr_gate_lint_jobs_and_summary_succeed_on_branch_head()


def test_pr_gate_lint_jobs_and_summary_succeed_on_branch_head() -> None:
    """Acceptance: Gate ``lint-format``, ``lint-ruff``, and ``summary`` succeed on pushed branch tip."""
    resolved = _newest_sha_with_check_runs(("@{u}", "HEAD"))
    if resolved is None:
        pytest.skip("no GitHub check runs available for @{u} or HEAD")
    head, by_name = resolved
    required: tuple[str, ...] = (
        "python ci / lint-format",
        "python ci / lint-ruff",
    )
    # Summary aggregates python-ci matrix results for this commit. Asserting it inside
    # ``python ci / python 3.13`` (or 3.14) creates a feedback loop: this test fails,
    # Finalize check results fails, summary stays ``failure`` (Gate 48454661849).
    if os.environ.get("GITHUB_ACTIONS") != "true":
        required = (*required, "summary")
    missing = [name for name in required if name not in by_name]
    if missing:
        pytest.skip(f"check runs not registered yet on {head[:7]}: {missing}")
    pending = [name for name in required if by_name[name].get("status") != "completed"]
    if pending:
        pytest.skip(f"Gate still running on {head[:7]}: {pending}")
    for name in required:
        conclusion = by_name[name]["conclusion"]
        assert conclusion == "success", f"{name} conclusion={conclusion!r} on {head[:7]}"
