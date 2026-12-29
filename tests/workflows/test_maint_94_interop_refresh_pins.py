from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / "templates/consumer-repo/.github/workflows/maint-94-interop-refresh-pins.yml"
SYNC_MANIFEST = ROOT / ".github/sync-manifest.yml"

SHA_DOC = "deadbeef00000000000000000000000000000001"
SHA_INV = "deadbeef00000000000000000000000000000002"
SHA_MOSAIC = "deadbeef00000000000000000000000000000003"

REFRESH_BRANCH = "maint-94/interop-refresh-pins"
REFRESH_COMMIT_SUBJECT = "chore: refresh interop upstream pin copies from main"

PINS_SHAPE_PINS = {
    "pins": [
        {"name": "doc-lineage", "repo": "stranske/Doc-Lineage", "commit": "a" * 40},
        {"name": "inv-man-intake", "repo": "stranske/Inv-Man-Intake", "commit": "b" * 40},
    ]
}

PINS_SHAPE_PRODUCERS = {
    "importer": {"repo": "stranske/Manager-Mosaic", "commit": "c" * 40},
    "producers": [
        {"name": "doc-lineage", "repo": "stranske/Doc-Lineage", "commit": "a" * 40},
        {"name": "inv-man-intake", "repo": "stranske/Inv-Man-Intake", "commit": "b" * 40},
    ],
}


def _workflow_steps() -> list[dict]:
    document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return document["jobs"]["interop-refresh-pins"]["steps"]


def _step_run(step_name: str) -> str:
    for step in _workflow_steps():
        if step.get("name") == step_name:
            return str(step["run"])
    raise AssertionError(f"missing step {step_name!r}")


def _write_git_stub(bin_dir: Path) -> None:
    git = bin_dir / "git"
    git.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
if [[ "${{1:-}}" == "remote" && "${{2:-}}" == "set-url" ]]; then
  exit 0
fi
if [[ "${{1:-}}" == "fetch" ]]; then
  if [[ "${{MAINT94_FETCH_FAIL:-}}" == "1" ]]; then
    exit 1
  fi
  if [[ -n "${{MAINT94_TEST_ORIGIN:-}}" ]]; then
  if [[ "${{2:-}}" == "origin" ]]; then
    remote="${{MAINT94_TEST_ORIGIN}}"
    shift 2
  else
    remote="${{MAINT94_TEST_ORIGIN}}"
    shift 1
  fi
    for realgit in /usr/bin/git /opt/homebrew/bin/git; do
      if command -v "$realgit" >/dev/null; then
        exec "$realgit" -c "safe.directory=*" fetch "$remote" "$@"
      fi
    done
    exit 127
  fi
  exit 0
fi
if [[ "${{1:-}}" == "push" ]]; then
  if [[ -z "${{MAINT94_TEST_ORIGIN:-}}" ]]; then
    exit 0
  fi
fi
if [[ "${{1:-}}" == "ls-remote" ]]; then
  url="${{2:-}}"
  case "$url" in
    *Doc-Lineage*) echo "{SHA_DOC} refs/heads/main" ;;
    *Inv-Man-Intake*) echo "{SHA_INV} refs/heads/main" ;;
    *Manager-Mosaic*) echo "{SHA_MOSAIC} refs/heads/main" ;;
    *) exit 1 ;;
  esac
  exit 0
fi
command -v /usr/bin/git >/dev/null && exec /usr/bin/git "$@"
command -v /opt/homebrew/bin/git >/dev/null && exec /opt/homebrew/bin/git "$@"
exit 127
""",
        encoding="utf-8",
    )
    git.chmod(git.stat().st_mode | stat.S_IEXEC)


def _write_refresh_stub(scripts_dir: Path, *, exit_code: int) -> None:
    scripts_dir.mkdir(parents=True, exist_ok=True)
    refresh = scripts_dir / "refresh_upstream_fixtures.py"
    refresh.write_text(
        f"""#!/usr/bin/env python3
import json
import sys
from pathlib import Path

record = Path("recorded_refresh.jsonl")
record.open("a", encoding="utf-8").write(json.dumps(sys.argv[1:]) + "\\n")
raise SystemExit({exit_code})
""",
        encoding="utf-8",
    )
    refresh.chmod(refresh.stat().st_mode | stat.S_IEXEC)


def _write_fake_gh(bin_dir: Path) -> Path:
    log = bin_dir / "gh-calls.txt"
    state = bin_dir / "gh-state.txt"

    gh = bin_dir / "gh"
    gh.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
log="{log}"
state="{state}"
for arg in "$@"; do
  if [[ "$arg" == "--ready" ]]; then
    echo "unknown flag: --ready" >&2
    exit 1
  fi
done
printf '%s\\n' "$@" >>"$log"
if [[ "${{1:-}}" == "pr" && "${{2:-}}" == "create" ]]; then
  echo created >"$state"
  exit 0
fi
if [[ "${{1:-}}" == "pr" && "${{2:-}}" == "edit" ]]; then
  exit 0
fi
if [[ "${{1:-}}" == "pr" && "${{2:-}}" == "ready" ]]; then
  exit 0
fi
if [[ "${{1:-}}" == "pr" && "${{2:-}}" == "view" ]]; then
  if [[ "${{MAINT94_GH_VIEW_FAIL:-}}" == "1" ]]; then
    echo "gh pr view failed" >&2
    exit 1
  fi
  args=("$@")
  for i in "${{!args[@]}}"; do
    if [[ "${{args[i]}}" == --jq && "${{args[i+1]:-}}" == -r && "${{args[i+2]:-}}" == .body ]]; then
      echo "accepts at most 1 arg(s), received 2" >&2
      exit 1
    fi
  done
  jq_expr=""
  for arg in "$@"; do
    if [[ "$arg" == --jq* ]]; then
      jq_expr="${{arg#--jq}}"
      jq_expr="${{jq_expr#=}}"
    fi
  done
  if [[ -z "$jq_expr" ]]; then
    for i in "${{!args[@]}}"; do
      if [[ "${{args[i]}}" == --jq ]]; then
        jq_expr="${{args[i+1]:-}}"
      fi
    done
  fi
  if [[ "$jq_expr" == .body ]]; then
    echo "${{MAINT94_STUB_PR_BODY:-}}"
    exit 0
  fi
  if [[ "$jq_expr" == .headRefOid ]]; then
    echo "${{MAINT94_STUB_HEAD_SHA:-deadbeef00000000000000000000000000000099}}"
    exit 0
  fi
  if [[ "$jq_expr" == .isDraft || "$*" == *isDraft* ]]; then
    if [[ "${{MAINT94_STUB_IS_DRAFT:-false}}" == true ]]; then
      echo true
    else
      echo false
    fi
  fi
  exit 0
fi
if [[ "${{1:-}}" == "pr" && "${{2:-}}" == "list" ]]; then
  if [[ -n "${{MAINT94_STUB_OPEN_PR:-}}" ]]; then
    echo "${{MAINT94_STUB_OPEN_PR}}"
    exit 0
  fi
  if [[ -f "$state" ]]; then
    echo "1"
  fi
  exit 0
fi
if [[ "${{1:-}}" == "pr" && "${{2:-}}" == "merge" ]]; then
  exit 0
fi
exit 0
""",
        encoding="utf-8",
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    log.write_text("", encoding="utf-8")
    return log


def _run_step(
    tmp_path: Path,
    step_name: str,
    *,
    pins: dict | None = None,
    env: dict[str, str] | None = None,
    refresh_exit: int = 0,
    setup: bool = True,
) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    summary = tmp_path / "summary.md"
    outputs = tmp_path / "outputs.txt"
    if setup:
        bin_dir.mkdir(exist_ok=True)
        _write_git_stub(bin_dir)
        _write_fake_gh(bin_dir)

        fixtures = tmp_path / "tests/fixtures/upstream"
        fixtures.mkdir(parents=True, exist_ok=True)
        if pins is not None:
            (fixtures / "PINS.json").write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")
        _write_refresh_stub(tmp_path / "scripts", exit_code=refresh_exit)

        if not summary.is_file():
            summary.write_text("", encoding="utf-8")
        if not outputs.is_file():
            outputs.write_text("", encoding="utf-8")
    elif pins is not None:
        fixtures = tmp_path / "tests/fixtures/upstream"
        (fixtures / "PINS.json").write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")
        _write_refresh_stub(tmp_path / "scripts", exit_code=refresh_exit)

    run_env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "GITHUB_STEP_SUMMARY": str(summary),
        "GITHUB_OUTPUT": str(outputs),
        "GITHUB_REPOSITORY": "stranske/Example-Reader",
    }
    if env:
        run_env.update(env)

    if step_name == "find pins":
        script = _step_run("find pins")
    elif step_name == "refresh":
        script = _step_run("refresh")
    elif step_name in {"result", "publish"}:
        script = _step_run("result")
    else:
        raise AssertionError(step_name)

    return subprocess.run(
        ["bash", "-c", script],
        cwd=tmp_path,
        env=run_env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _recorded_refresh_runs(tmp_path: Path) -> list[list[str]]:
    record = tmp_path / "recorded_refresh.jsonl"
    if not record.is_file():
        return []
    return [
        json.loads(line) for line in record.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


@pytest.mark.parametrize(
    ("pins", "expected"),
    [
        (
            PINS_SHAPE_PINS,
            [
                ["--name", "doc-lineage", "--commit", SHA_DOC],
                ["--name", "inv-man-intake", "--commit", SHA_INV],
            ],
        ),
        (
            PINS_SHAPE_PRODUCERS,
            [
                [
                    "--commit",
                    f"importer={SHA_MOSAIC}",
                    "--commit",
                    f"doc-lineage={SHA_DOC}",
                    "--commit",
                    f"inv-man-intake={SHA_INV}",
                ]
            ],
        ),
    ],
)
def test_refresh_workflow_passes_main_shas_from_pins(
    tmp_path: Path, pins: dict, expected: list[list[str]]
) -> None:
    find = _run_step(tmp_path, "find pins", pins=pins)
    assert find.returncode == 0, find.stderr
    assert (tmp_path / "interop-pin-plan.json").is_file()

    refresh = _run_step(tmp_path, "refresh", pins=pins, setup=False)
    assert refresh.returncode == 0, refresh.stderr
    assert _recorded_refresh_runs(tmp_path) == expected


@pytest.mark.parametrize(
    ("refresh_exit", "expect_summary"),
    [
        (0, "unchanged:"),
        (1, "could not run:"),
    ],
    ids=["unchanged_no_pr", "refresh_failure_no_pr"],
)
def test_three_outcomes_print_differently(
    tmp_path: Path, refresh_exit: int, expect_summary: str
) -> None:
    if refresh_exit == 0:
        subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
        subprocess.run(
            ["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True
        )
        subprocess.run(["git", "config", "user.name", "test"], cwd=tmp_path, check=True)
        subprocess.run(["git", "add", "."], cwd=tmp_path, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-m", "seed", "--allow-empty"],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    find = _run_step(tmp_path, "find pins", pins=PINS_SHAPE_PINS)
    assert find.returncode == 0, find.stderr
    if refresh_exit == 0:
        subprocess.run(
            ["git", "add", "tests/fixtures/upstream", "scripts"], cwd=tmp_path, check=True
        )
        subprocess.run(
            ["git", "commit", "-m", "seed reader fixtures"],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    refresh = _run_step(
        tmp_path, "refresh", pins=PINS_SHAPE_PINS, refresh_exit=refresh_exit, setup=False
    )
    if refresh_exit == 0:
        assert refresh.returncode == 0, refresh.stderr
        result = _run_step(
            tmp_path,
            "result",
            env={"GH_TOKEN": "fake-app-token", "REFRESH_BRANCH": "maint-94/interop-refresh-pins"},
            setup=False,
        )
        assert result.returncode == 0, result.stderr
    else:
        assert refresh.returncode != 0

    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert expect_summary in summary
    gh_log = (tmp_path / "bin" / "gh-calls.txt").read_text(encoding="utf-8")
    assert "pr\ncreate" not in gh_log


@pytest.mark.slow
@pytest.mark.requires_network
def test_gh_pr_view_body_jq_shape_2026_12_23(tmp_path: Path) -> None:
    """Regression: gh 2.94 treats -r as --jq expr and .body as extra positional (#6093)."""
    merge_run = _step_run("merge a green refresh")
    assert "--jq -r .body" not in merge_run
    assert 'gh pr view "$PR_NUMBER" --json body --jq .body' in merge_run

    gh_bad = subprocess.run(
        [
            "gh",
            "pr",
            "view",
            "1",
            "-R",
            "stranske/Workflows",
            "--json",
            "body",
            "--jq",
            "-r",
            ".body",
        ],
        capture_output=True,
        text=True,
    )
    assert gh_bad.returncode == 1
    assert "accepts at most 1 arg" in (gh_bad.stdout + gh_bad.stderr)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_gh(bin_dir)
    head_sha = "a" * 40
    marker = f"<!-- maint-94-publication:v1 head={head_sha} -->"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "PR_NUMBER": "42",
        "MAINT94_STUB_PR_BODY": marker,
    }
    valid = subprocess.run(
        [
            "bash",
            "-c",
            'pr_body="$(gh pr view "$PR_NUMBER" --json body --jq .body)"; '
            f'grep -qF "maint-94-publication:v1 head={head_sha}" <<<"$pr_body"',
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    assert valid.returncode == 0, valid.stderr

    invalid = subprocess.run(
        ["bash", "-c", 'gh pr view "$PR_NUMBER" --json body --jq -r .body'],
        env=env,
        capture_output=True,
        text=True,
    )
    assert invalid.returncode == 1


def test_workflow_merge_binds_publication_not_commit_author() -> None:
    merge_run = _step_run("merge a green refresh")
    assert "authors[0].login" not in merge_run
    assert "maint-94-publication:v1" in merge_run
    result_run = _step_run("result")
    assert "maint-94-publication:v1" in result_run
    assert "PUBLISHED_SHA" in result_run


def test_workflow_recovers_draft_refresh_prs_before_handoff() -> None:
    result_run = _step_run("result")
    assert 'target_pr="$existing"' in result_run
    assert 'gh pr edit "$existing" --body-file "$body_file"' in result_run
    assert "--ready" not in result_run
    assert (
        'existing_is_draft="$(gh pr view "$existing" --json isDraft --jq .isDraft)"' in result_run
    )
    assert '[ "$existing_is_draft" = "true" ]' in result_run
    assert 'gh pr ready "$existing"' in result_run
    merge_run = _step_run("merge a green refresh")
    assert 'gh pr view "$PR_NUMBER" --json isDraft' in merge_run
    assert 'gh pr ready "$PR_NUMBER"' in merge_run


def test_workflow_is_pinned_and_limited_to_readers() -> None:
    external_uses = [
        step["uses"]
        for step in _workflow_steps()
        if "uses" in step and not str(step["uses"]).startswith("./")
    ]
    assert external_uses
    assert all(re.fullmatch(r".+@[0-9a-f]{40}", reference) for reference in external_uses)

    result_step = next(step for step in _workflow_steps() if step.get("name") == "result")
    assert result_step["env"]["GH_TOKEN"] == "${{ steps.app_writer.outputs.token }}"
    assert "github.token" not in result_step["env"]["GH_TOKEN"]

    manifest = yaml.safe_load(SYNC_MANIFEST.read_text(encoding="utf-8"))
    entry = next(
        row
        for row in manifest["workflows"]
        if row.get("source") == ".github/workflows/maint-94-interop-refresh-pins.yml"
    )
    assert set(entry["include_repos"]) == {"stranske/Deliverable-Render", "stranske/Manager-Mosaic"}


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _init_bare_origin(tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    _git("init", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    return origin


def _write_upstream_pins(worktree: Path, *, marker: str) -> None:
    fixtures = worktree / "tests/fixtures/upstream"
    fixtures.mkdir(parents=True, exist_ok=True)
    pins = dict(PINS_SHAPE_PINS)
    pins["pins"][0] = {**pins["pins"][0], "commit": marker}
    (fixtures / "PINS.json").write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")
    scripts = worktree / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    _write_refresh_stub(scripts, exit_code=0)


def _setup_recovery_remote(
    tmp_path: Path,
    *,
    main_marker: str,
    branch_marker: str,
) -> tuple[Path, str]:
    origin = _init_bare_origin(tmp_path)
    origin_url = origin.resolve().as_uri()
    work = tmp_path / "remote-seed"
    work.mkdir()
    _git("init", "-b", "main", cwd=work)
    _git("config", "user.email", "test@example.com", cwd=work)
    _git("config", "user.name", "test", cwd=work)
    _write_upstream_pins(work, marker=main_marker)
    _git("add", ".", cwd=work)
    _git("commit", "-m", "seed main", cwd=work)
    if main_marker != branch_marker:
        _git("checkout", "-b", REFRESH_BRANCH, cwd=work)
        _write_upstream_pins(work, marker=branch_marker)
        _git("add", "tests/fixtures/upstream", cwd=work)
        _git("commit", "-m", REFRESH_COMMIT_SUBJECT, cwd=work)
        _git("push", origin_url, REFRESH_BRANCH, cwd=work)
        _git("checkout", "main", cwd=work)
    else:
        _git("checkout", "-b", REFRESH_BRANCH, cwd=work)
        _git("commit", "--allow-empty", "-m", REFRESH_COMMIT_SUBJECT, cwd=work)
        _git("push", origin_url, REFRESH_BRANCH, cwd=work)
        _git("checkout", "main", cwd=work)
        _git("commit", "--allow-empty", "-m", "squash-merge refresh fixtures", cwd=work)
    _git("remote", "add", "origin", origin_url, cwd=work)
    _git("push", "-u", "origin", "main", cwd=work)
    return origin, origin_url


def _run_publication_recovery(
    tmp_path: Path,
    origin: Path,
    origin_url: str,
    *,
    fetch_fail: bool = False,
    seed_stale_refresh_ref: bool = False,
    changed_marker: str | None = None,
) -> subprocess.CompletedProcess[str]:
    work = tmp_path / "reader"
    work.mkdir()
    _git("init", "-b", "main", cwd=work)
    _git("config", "user.email", "test@example.com", cwd=work)
    _git("config", "user.name", "test", cwd=work)
    _git("remote", "add", "origin", origin_url, cwd=work)
    _git("fetch", "origin", "main", cwd=work)
    _git("checkout", "main", cwd=work)
    _git("reset", "--hard", "origin/main", cwd=work)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    _write_git_stub(bin_dir)
    _write_fake_gh(bin_dir)
    _write_refresh_stub(work / "scripts", exit_code=0)
    summary = tmp_path / "summary.md"
    outputs = tmp_path / "outputs.txt"
    summary.write_text("", encoding="utf-8")
    outputs.write_text("", encoding="utf-8")

    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "GITHUB_STEP_SUMMARY": str(summary),
        "GITHUB_OUTPUT": str(outputs),
        "GITHUB_REPOSITORY": "stranske/Example-Reader",
        "GH_TOKEN": "fake-app-token",
        "REFRESH_BRANCH": REFRESH_BRANCH,
        "MAINT94_TEST_ORIGIN": origin_url,
    }
    if fetch_fail:
        env["MAINT94_FETCH_FAIL"] = "1"
    if seed_stale_refresh_ref:
        _git(
            "fetch",
            origin_url,
            f"refs/heads/{REFRESH_BRANCH}:refs/remotes/origin/{REFRESH_BRANCH}",
            cwd=work,
        )

    find_script = _step_run("find pins")
    subprocess.run(["bash", "-c", find_script], cwd=work, env=env, check=True, capture_output=True)
    refresh_script = _step_run("refresh")
    refresh = subprocess.run(
        ["bash", "-c", refresh_script], cwd=work, env=env, capture_output=True, text=True
    )
    assert refresh.returncode == 0, refresh.stderr
    if changed_marker is not None:
        _write_upstream_pins(work, marker=changed_marker)
    result_script = _step_run("result")
    return subprocess.run(
        ["bash", "-c", result_script],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _run_changed_publish_step(
    tmp_path: Path,
    *,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    _seed_publish_fixture_repo(tmp_path)
    find = _run_step(tmp_path, "find pins", pins=PINS_SHAPE_PINS)
    assert find.returncode == 0, find.stderr
    (tmp_path / "tests/fixtures/upstream/publish-delta.txt").write_text(
        "changed\n", encoding="utf-8"
    )
    (tmp_path / "interop-refresh-output.txt").write_text("refresh log\n", encoding="utf-8")
    env = {
        "GH_TOKEN": "fake-app-token",
        "REFRESH_BRANCH": REFRESH_BRANCH,
    }
    if extra_env:
        env.update(extra_env)
    return _run_step(tmp_path, "publish", env=env, setup=False)


def _gh_pr_invocations(tmp_path: Path) -> list[list[str]]:
    log = tmp_path / "bin" / "gh-calls.txt"
    if not log.is_file():
        return []
    lines = [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    invocations: list[list[str]] = []
    index = 0
    while index < len(lines):
        if lines[index] != "pr":
            index += 1
            continue
        end = index + 1
        while end < len(lines) and lines[end] != "pr":
            end += 1
        invocations.append(lines[index:end])
        index = end
    return invocations


def _seed_publish_fixture_repo(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "seed", "--allow-empty"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )


def test_publish_step_uses_only_flags_gh_accepts(tmp_path: Path) -> None:
    publish = _run_changed_publish_step(tmp_path)
    assert publish.returncode == 0, publish.stderr

    gh_log = (tmp_path / "bin" / "gh-calls.txt").read_text(encoding="utf-8")
    assert gh_log.replace("\n", " ").count("pr create") == 1
    assert "--ready" not in gh_log


def test_changed_publish_marks_existing_draft_ready(tmp_path: Path) -> None:
    publish = _run_changed_publish_step(
        tmp_path,
        extra_env={"MAINT94_STUB_OPEN_PR": "42", "MAINT94_STUB_IS_DRAFT": "true"},
    )
    assert publish.returncode == 0, publish.stderr
    calls = _gh_pr_invocations(tmp_path)
    edit_row = next(row for row in calls if row[1] == "edit")
    assert edit_row[2] == "42" and edit_row[3] == "--body-file"
    view_row = next(row for row in calls if row[1] == "view")
    assert view_row[2] == "42"
    assert "isDraft" in view_row
    assert sum(1 for row in calls if row[:3] == ["pr", "ready", "42"]) == 1
    assert not any(row[1] == "create" for row in calls)


def test_changed_publish_preserves_existing_non_draft(tmp_path: Path) -> None:
    publish = _run_changed_publish_step(
        tmp_path,
        extra_env={"MAINT94_STUB_OPEN_PR": "99", "MAINT94_STUB_IS_DRAFT": "false"},
    )
    assert publish.returncode == 0, publish.stderr
    calls = _gh_pr_invocations(tmp_path)
    assert not any(row[1] == "ready" for row in calls)
    assert not any(row[1] == "create" for row in calls)


def test_changed_publish_fails_when_draft_status_query_fails(tmp_path: Path) -> None:
    publish = _run_changed_publish_step(
        tmp_path,
        extra_env={
            "MAINT94_STUB_OPEN_PR": "42",
            "MAINT94_STUB_IS_DRAFT": "true",
            "MAINT94_GH_VIEW_FAIL": "1",
        },
    )
    assert publish.returncode != 0


def test_unchanged_result_ignores_retained_refresh_branch_already_on_main(tmp_path: Path) -> None:
    merged_marker = "c" * 40
    origin, origin_url = _setup_recovery_remote(
        tmp_path, main_marker=merged_marker, branch_marker=merged_marker
    )
    result = _run_publication_recovery(tmp_path, origin, origin_url)
    assert result.returncode == 0, result.stderr
    assert not any(row[1] == "create" for row in _gh_pr_invocations(tmp_path))


def test_unchanged_result_does_not_republish_older_fixtures(tmp_path: Path) -> None:
    origin, origin_url = _setup_recovery_remote(
        tmp_path, main_marker="a" * 40, branch_marker="b" * 40
    )
    result = _run_publication_recovery(tmp_path, origin, origin_url)
    assert result.returncode == 0, result.stderr
    assert not any(row[1] == "create" for row in _gh_pr_invocations(tmp_path))


def test_changed_result_recovers_pushed_refresh_branch_without_pr(tmp_path: Path) -> None:
    desired_marker = "e" * 40
    origin, origin_url = _setup_recovery_remote(
        tmp_path, main_marker="a" * 40, branch_marker=desired_marker
    )
    result = _run_publication_recovery(tmp_path, origin, origin_url, changed_marker=desired_marker)
    assert result.returncode == 0, result.stderr
    assert sum(row[1] == "create" for row in _gh_pr_invocations(tmp_path)) == 1
    reader = tmp_path / "reader"
    published_head = subprocess.check_output(
        ["git", "rev-parse", f"refs/heads/{REFRESH_BRANCH}"], cwd=origin, text=True
    )
    reader_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=reader, text=True)
    assert published_head == reader_head
    published = subprocess.check_output(
        [
            "git",
            "--git-dir",
            str(origin),
            "show",
            f"{REFRESH_BRANCH}:tests/fixtures/upstream/PINS.json",
        ],
        text=True,
    )
    assert json.loads(published)["pins"][0]["commit"] == desired_marker
