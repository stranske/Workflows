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
PUBLISH_SUBJECT = "chore: refresh interop upstream pin copies from main"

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
real_git() {{
  if command -v /usr/bin/git >/dev/null; then
    /usr/bin/git "$@"
  elif command -v /opt/homebrew/bin/git >/dev/null; then
    /opt/homebrew/bin/git "$@"
  else
    exit 127
  fi
}}
if [[ "${{1:-}}" == "ls-remote" ]]; then
  url="${{2:-}}"
  case "$url" in
    *Doc-Lineage*) echo "{SHA_DOC} refs/heads/main" ;;
    *Inv-Man-Intake*) echo "{SHA_INV} refs/heads/main" ;;
    *Manager-Mosaic*) echo "{SHA_MOSAIC} refs/heads/main" ;;
    origin)
      real_git "$@"
      exit $? ;;
    *)
      real_git "$@"
      exit $? ;;
  esac
  exit 0
fi
if [[ "${{1:-}}" == "remote" && "${{2:-}}" == "set-url" ]]; then
  exit 0
fi
real_git "$@"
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


def _write_stateful_gh(bin_dir: Path, state_path: Path) -> Path:
    log = bin_dir / "gh-calls.txt"
    helper = bin_dir / "gh_stub_state.py"
    helper.write_text(
        """
import json
import sys
from pathlib import Path

STATE_PATH = Path(sys.argv[1])
argv = sys.argv[2:]


def load_state():
    if STATE_PATH.is_file():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {
        "open_prs": [],
        "next_number": 100,
        "create_is_draft": False,
        "checks": [{"name": "Gate", "bucket": "pass"}],
        "merged": [],
    }


def save_state(state):
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\\n", encoding="utf-8")


def head_prs(state, head):
    return [row for row in state["open_prs"] if row.get("headRefName") == head and row.get("state") == "OPEN"]


def parse_flags(args, names):
    values = {}
    idx = 0
    while idx < len(args):
        token = args[idx]
        if token.startswith("--") and "=" not in token and idx + 1 < len(args):
            key = token[2:]
            if key in names:
                values[key] = args[idx + 1]
                idx += 2
                continue
        if token.startswith("--") and "=" in token:
            key, value = token[2:].split("=", 1)
            if key in names:
                values[key] = value
        idx += 1
    return values


state = load_state()
LOG = STATE_PATH.with_name("gh-calls.txt")
LOG.open("a", encoding="utf-8").write("\\n".join(argv) + "\\n")

if argv[:2] == ["pr", "list"]:
    flags = parse_flags(argv[2:], {"head", "state", "json", "jq"})
    rows = head_prs(state, flags.get("head", ""))
    want_json = flags.get("json", "number")
    fields = [field.strip() for field in want_json.split(",")]
    out = []
    for row in rows:
        item = {field: row.get(field) for field in fields}
        if "commits" in fields and "commits" not in item:
            item["commits"] = []
        out.append(item)
    jq = flags.get("jq", "")
    if jq == ".[0].number // empty":
        print(out[0]["number"] if out else "", end="")
    elif jq == ".[0].number":
        print(out[0]["number"] if out else "")
    else:
        print(json.dumps(out))
    raise SystemExit(0)

if argv[:2] == ["pr", "view"]:
    number = argv[2]
    row = next(row for row in state["open_prs"] if str(row["number"]) == str(number))
    flags = parse_flags(argv[3:], {"json", "jq"})
    want_json = flags.get("json", "")
    jq = flags.get("jq", "")
    keys = [field.strip() for field in want_json.split(",")]
    if len(keys) == 1:
        key = keys[0]
        value = row.get(key)
        if key == "isDraft":
            rendered = "true" if value else "false"
        elif key == "body" and jq.startswith("-r"):
            rendered = value or ""
        else:
            rendered = value if value is not None else ""
        if jq:
            print(rendered)
        else:
            print(json.dumps({key: row.get(key)}))
        raise SystemExit(0)
    print(json.dumps({key: row.get(key) for key in keys}))
    raise SystemExit(0)

if argv[:2] == ["pr", "checks"]:
    number = argv[2]
    _ = next(row for row in state["open_prs"] if str(row["number"]) == str(number))
    print(json.dumps(state.get("checks", [])))
    raise SystemExit(0)

if argv[:2] == ["pr", "create"]:
    flags = parse_flags(argv[2:], {"head", "title", "body-file"})
    number = state["next_number"]
    state["next_number"] = number + 1
    body = ""
    body_file = flags.get("body-file")
    if body_file and Path(body_file).is_file():
        body = Path(body_file).read_text(encoding="utf-8")
    state["open_prs"].append(
        {
            "number": number,
            "headRefName": flags.get("head", ""),
            "headRefOid": state.get("pending_head_sha", ""),
            "baseRefOid": state.get("pending_base_sha", ""),
            "body": body,
            "isDraft": bool(state.get("create_is_draft")),
            "state": "OPEN",
            "commits": [],
        }
    )
    save_state(state)
    raise SystemExit(0)

if argv[:2] == ["pr", "edit"]:
    number = argv[2]
    flags = parse_flags(argv[3:], {"body-file"})
    row = next(row for row in state["open_prs"] if str(row["number"]) == str(number))
    body_file = flags.get("body-file")
    if body_file and Path(body_file).is_file():
        row["body"] = Path(body_file).read_text(encoding="utf-8")
    save_state(state)
    raise SystemExit(0)

if argv[:2] == ["pr", "ready"]:
    number = argv[2]
    row = next(row for row in state["open_prs"] if str(row["number"]) == str(number))
    row["isDraft"] = False
    save_state(state)
    raise SystemExit(0)

if argv[:2] == ["pr", "merge"]:
    number = argv[2]
    row = next(row for row in state["open_prs"] if str(row["number"]) == str(number))
    if row.get("isDraft"):
        print("refusing to merge draft pull request", file=sys.stderr)
        raise SystemExit(1)
    row["state"] = "MERGED"
    state.setdefault("merged", []).append(int(number))
    save_state(state)
    raise SystemExit(0)

print("unhandled gh stub call", argv, file=sys.stderr)
raise SystemExit(1)
""",
        encoding="utf-8",
    )
    gh = bin_dir / "gh"
    gh.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
exec python3 "{helper}" "{state_path}" "$@"
""",
        encoding="utf-8",
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    helper.chmod(helper.stat().st_mode | stat.S_IEXEC)
    if not state_path.is_file():
        state_path.write_text(
            json.dumps(
                {
                    "open_prs": [],
                    "next_number": 100,
                    "create_is_draft": False,
                    "checks": [{"name": "Gate", "bucket": "pass"}],
                    "merged": [],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    log.write_text("", encoding="utf-8")
    return log


def _write_fake_gh(bin_dir: Path) -> Path:
    state_path = bin_dir / "gh-state.json"
    return _write_stateful_gh(bin_dir, state_path)


def _git_run(tmp_path: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True)
    return proc.stdout.strip()


def _init_merge_repo(tmp_path: Path, *, extra_non_upstream: bool = False) -> tuple[str, str]:
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
    _git_run(tmp_path, "init", "-b", "main")
    _git_run(tmp_path, "config", "user.email", "test@example.com")
    _git_run(tmp_path, "config", "user.name", "test")
    upstream = tmp_path / "tests/fixtures/upstream"
    upstream.mkdir(parents=True, exist_ok=True)
    (upstream / "PINS.json").write_text(json.dumps(PINS_SHAPE_PINS) + "\n", encoding="utf-8")
    (upstream / "seed.txt").write_text("v1\n", encoding="utf-8")
    if extra_non_upstream:
        (tmp_path / "README.md").write_text("extra\n", encoding="utf-8")
        _git_run(tmp_path, "add", ".")
    else:
        _git_run(tmp_path, "add", "tests/fixtures/upstream")
    _git_run(tmp_path, "commit", "-m", "base")
    base_sha = _git_run(tmp_path, "rev-parse", "HEAD")
    _git_run(tmp_path, "checkout", "-b", REFRESH_BRANCH)
    (upstream / "seed.txt").write_text("v2\n", encoding="utf-8")
    _git_run(tmp_path, "add", "tests/fixtures/upstream")
    if extra_non_upstream:
        (tmp_path / "README.md").write_text("extra2\n", encoding="utf-8")
        _git_run(tmp_path, "add", "README.md")
    _git_run(tmp_path, "commit", "-m", PUBLISH_SUBJECT)
    head_sha = _git_run(tmp_path, "rev-parse", "HEAD")
    _git_run(tmp_path, "remote", "add", "origin", str(bare))
    _git_run(tmp_path, "push", "-u", "origin", "main", REFRESH_BRANCH)
    return base_sha, head_sha


def _gh_state_green_merge(
    head_sha: str, base_sha: str, *, is_draft: bool = False, pr_number: int = 7
) -> dict:
    return {
        "open_prs": [
            {
                "number": pr_number,
                "headRefName": REFRESH_BRANCH,
                "headRefOid": head_sha,
                "baseRefOid": base_sha,
                "body": f"refresh\n<!-- maint-94-publication:v1 head={head_sha} -->\n",
                "isDraft": is_draft,
                "state": "OPEN",
                "commits": [],
            }
        ],
        "next_number": 100,
        "create_is_draft": False,
        "checks": [{"name": "Gate", "bucket": "pass"}],
        "merged": [],
    }


def _run_step(
    tmp_path: Path,
    step_name: str,
    *,
    pins: dict | None = None,
    env: dict[str, str] | None = None,
    refresh_exit: int = 0,
    setup: bool = True,
    gh_state: dict | None = None,
) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    summary = tmp_path / "summary.md"
    outputs = tmp_path / "outputs.txt"
    if setup:
        bin_dir.mkdir(exist_ok=True)
        _write_git_stub(bin_dir)
        _write_fake_gh(bin_dir)
        if gh_state is not None:
            (bin_dir / "gh-state.json").write_text(
                json.dumps(gh_state, indent=2) + "\n", encoding="utf-8"
            )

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
    elif step_name == "result":
        script = _step_run("result")
    elif step_name == "merge a green refresh":
        script = _step_run("merge a green refresh")
    else:
        raise AssertionError(step_name)

    if not setup and gh_state is not None:
        bin_dir = tmp_path / "bin"
        (bin_dir / "gh-state.json").write_text(
            json.dumps(gh_state, indent=2) + "\n", encoding="utf-8"
        )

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


def test_three_outcomes_print_differently_unchanged(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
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
    subprocess.run(["git", "add", "tests/fixtures/upstream", "scripts"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "seed reader fixtures"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    refresh = _run_step(tmp_path, "refresh", pins=PINS_SHAPE_PINS, refresh_exit=0, setup=False)
    assert refresh.returncode == 0, refresh.stderr

    summary_path = tmp_path / "summary.md"
    result = _run_step(
        tmp_path,
        "result",
        env={"GH_TOKEN": "fake-app-token", "REFRESH_BRANCH": "maint-94/interop-refresh-pins"},
        setup=False,
    )
    assert result.returncode == 0, result.stderr
    summary = summary_path.read_text(encoding="utf-8")
    assert "unchanged:" in summary
    gh_log = (tmp_path / "bin" / "gh-calls.txt").read_text(encoding="utf-8")
    assert "pr\ncreate" not in gh_log


def test_three_outcomes_print_differently_refresh_failure(tmp_path: Path) -> None:
    find = _run_step(tmp_path, "find pins", pins=PINS_SHAPE_PINS)
    assert find.returncode == 0, find.stderr
    refresh = _run_step(tmp_path, "refresh", pins=PINS_SHAPE_PINS, refresh_exit=1, setup=False)
    assert refresh.returncode != 0
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "could not run:" in summary
    gh_log = (tmp_path / "bin" / "gh-calls.txt").read_text(encoding="utf-8")
    assert "pr\ncreate" not in gh_log


def test_workflow_merge_binds_publication_not_commit_author() -> None:
    merge_run = _step_run("merge a green refresh")
    assert "authors[0].login" not in merge_run
    assert "diff-tree" not in merge_run


def test_green_refresh_merge_step_reaches_gh_pr_merge(tmp_path: Path) -> None:
    base_sha, head_sha = _init_merge_repo(tmp_path)
    merge = _run_step(
        tmp_path,
        "merge a green refresh",
        setup=True,
        env={"GH_TOKEN": "fake-app-token", "REFRESH_BRANCH": REFRESH_BRANCH},
        gh_state=_gh_state_green_merge(head_sha, base_sha),
    )
    assert merge.returncode == 0, merge.stderr
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "merged #7" in summary
    state = json.loads((tmp_path / "bin" / "gh-state.json").read_text(encoding="utf-8"))
    assert state["merged"] == [7]
    gh_log = (tmp_path / "bin" / "gh-calls.txt").read_text(encoding="utf-8")
    assert "merge" in gh_log


def test_green_refresh_merge_readies_draft_before_merge(tmp_path: Path) -> None:
    base_sha, head_sha = _init_merge_repo(tmp_path)
    merge = _run_step(
        tmp_path,
        "merge a green refresh",
        setup=True,
        env={"GH_TOKEN": "fake-app-token", "REFRESH_BRANCH": REFRESH_BRANCH},
        gh_state=_gh_state_green_merge(head_sha, base_sha, is_draft=True),
    )
    assert merge.returncode == 0, merge.stderr
    state = json.loads((tmp_path / "bin" / "gh-state.json").read_text(encoding="utf-8"))
    assert state["merged"] == [7]
    gh_log = (tmp_path / "bin" / "gh-calls.txt").read_text(encoding="utf-8")
    lines = gh_log.splitlines()
    assert "ready" in lines and "7" in lines


def test_merge_step_refuses_out_of_scope_paths(tmp_path: Path) -> None:
    base_sha, head_sha = _init_merge_repo(tmp_path, extra_non_upstream=True)
    merge = _run_step(
        tmp_path,
        "merge a green refresh",
        setup=True,
        env={"GH_TOKEN": "fake-app-token", "REFRESH_BRANCH": REFRESH_BRANCH},
        gh_state=_gh_state_green_merge(head_sha, base_sha),
    )
    assert merge.returncode == 0, merge.stderr
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "outside tests/fixtures/upstream" in summary
    state = json.loads((tmp_path / "bin" / "gh-state.json").read_text(encoding="utf-8"))
    assert state["merged"] == []
    gh_log = (tmp_path / "bin" / "gh-calls.txt").read_text(encoding="utf-8")
    assert "merge" not in gh_log


def test_result_step_publishes_changed_refresh_and_readies_draft(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=tmp_path, check=True)
    find = _run_step(tmp_path, "find pins", pins=PINS_SHAPE_PINS)
    assert find.returncode == 0, find.stderr
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", str(bare)], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "seed", "--allow-empty"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    (tmp_path / "interop-refresh-output.txt").write_text("refresh ok\n", encoding="utf-8")
    (tmp_path / "tests/fixtures/upstream/after-refresh.txt").write_text("dirty\n", encoding="utf-8")
    gh_state = {
        "open_prs": [
            {
                "number": 55,
                "headRefName": REFRESH_BRANCH,
                "headRefOid": "",
                "baseRefOid": "",
                "body": "stale",
                "isDraft": True,
                "state": "OPEN",
                "commits": [],
            }
        ],
        "next_number": 100,
        "create_is_draft": True,
        "checks": [{"name": "Gate", "bucket": "pass"}],
        "merged": [],
    }
    result = _run_step(
        tmp_path,
        "result",
        env={"GH_TOKEN": "fake-app-token", "REFRESH_BRANCH": REFRESH_BRANCH},
        setup=False,
        gh_state=gh_state,
    )
    assert result.returncode == 0, result.stderr
    gh_log = (tmp_path / "bin" / "gh-calls.txt").read_text(encoding="utf-8")
    log_lines = gh_log.splitlines()
    assert "edit" in log_lines and "55" in log_lines
    assert "ready" in log_lines and "55" in log_lines
    assert "create" not in gh_log
    state = json.loads((tmp_path / "bin" / "gh-state.json").read_text(encoding="utf-8"))
    body = state["open_prs"][0]["body"]
    assert "maint-94-publication:v1 head=" in body
    assert state["open_prs"][0]["isDraft"] is False


def test_result_step_creates_ready_pr_for_first_publication(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=tmp_path, check=True)
    find = _run_step(tmp_path, "find pins", pins=PINS_SHAPE_PINS)
    assert find.returncode == 0, find.stderr
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", str(bare)], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "seed", "--allow-empty"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    (tmp_path / "interop-refresh-output.txt").write_text("refresh ok\n", encoding="utf-8")
    (tmp_path / "tests/fixtures/upstream/after-refresh.txt").write_text("dirty\n", encoding="utf-8")
    result = _run_step(
        tmp_path,
        "result",
        env={"GH_TOKEN": "fake-app-token", "REFRESH_BRANCH": REFRESH_BRANCH},
        setup=False,
        gh_state={
            "open_prs": [],
            "next_number": 200,
            "create_is_draft": True,
            "checks": [{"name": "Gate", "bucket": "pass"}],
            "merged": [],
        },
    )
    assert result.returncode == 0, result.stderr
    gh_log = (tmp_path / "bin" / "gh-calls.txt").read_text(encoding="utf-8")
    assert "create" in gh_log
    assert "ready" in gh_log
    state = json.loads((tmp_path / "bin" / "gh-state.json").read_text(encoding="utf-8"))
    assert state["open_prs"][0]["body"].startswith("## Interop upstream pin refresh")
    assert "maint-94-publication:v1 head=" in state["open_prs"][0]["body"]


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
