"""Maint 77 must preserve the durable lifecycle of its evidence issue."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(".github/workflows/maint-77-model-registry-freshness.yml")


def test_model_registry_evidence_issue_is_labeled_durable_on_create_and_refresh() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")

    assert source.count('--add-label "automated"') == 1
    assert source.count('--add-label "tracker:durable"') == 1
    assert source.count('--label "automated,tracker:durable"') == 1


EDIT_ONLY = ["issue list", "issue edit"]
EDIT_AND_COMMENT = ["issue list", "issue edit", "issue comment"]


@pytest.mark.parametrize(
    (
        "freshness_rc",
        "advisory",
        "discovery_rc",
        "added",
        "expected_rc",
        "expected_message",
        "calls",
    ),
    [
        (0, False, 0, [], 0, "findings cleared", []),
        # Round-3 M2: a cadence finding that has not changed rewrites the body only;
        # 21 weekly comments on the same overdue date (since 2026-08) announced nothing.
        (0, True, 0, [], 0, "findings persist", EDIT_ONLY),
        (1, False, 0, [], 0, "findings persist", EDIT_AND_COMMENT),
        (0, False, 1, ["new-model"], 0, "findings persist", EDIT_AND_COMMENT),
        (0, True, 1, ["new-model"], 0, "findings persist", EDIT_AND_COMMENT),
        (0, False, 1, [], 0, "findings persist", EDIT_ONLY),  # removal only
        (2, False, 0, [], 2, "configuration error", []),
        (0, False, 2, [], 2, "configuration error", []),
    ],
    ids=[
        "clear",
        "advisory",
        "structural",
        "catalog-addition",
        "advisory-and-addition",
        "catalog-removal",
        "freshness-error",
        "catalog-error",
    ],
)
def test_tracking_issue_uses_rechecked_findings(
    tmp_path: Path,
    freshness_rc: int,
    advisory: bool,
    discovery_rc: int,
    added: list[str],
    expected_rc: int,
    expected_message: str,
    calls: list[str],
) -> None:
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["tracking-issue"]["steps"]
    reports = next(step for step in steps if step.get("id") == "reports")
    writer = next(step for step in steps if step["name"].startswith("Open or refresh"))
    fixture = tmp_path / "python3"
    fixture.write_text(
        "#!/bin/sh\n"
        'case "$1" in\n'
        '  tools/check_model_registry_freshness.py) printf "%s\\n" "$FRESHNESS_JSON"; exit "$FRESHNESS_RC" ;;\n'
        '  tools/discover_model_catalog.py) echo "the tracker must not re-fetch" >&2; exit 9 ;;\n'
        '  *) exec "$TEST_PYTHON" "$@" ;;\n'
        "esac\n"
    )
    fixture.chmod(0o755)
    gh = tmp_path / "gh"
    gh.write_text(
        '#!/bin/sh\nprintf "%s %s\\n" "$1" "$2" >> "$GH_LOG"\n'
        'if [ "$2" = list ]; then printf "2905\\n"; fi\n'
    )
    gh.chmod(0o755)
    gh_log = tmp_path / "gh.log"
    outputs = tmp_path / "output"
    summary = tmp_path / "summary"
    outputs.touch()
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "TEST_PYTHON": sys.executable,
        "GITHUB_OUTPUT": str(outputs),
        "GITHUB_STEP_SUMMARY": str(summary),
        "GH_LOG": str(gh_log),
        "FRESHNESS_JSON": json.dumps({"advisory": ["review overdue"] if advisory else []}),
        "FRESHNESS_RC": str(freshness_rc),
        "DISCOVERY_JSON": json.dumps(
            {
                "drift": discovery_rc == 1,
                "providers": [{"provider": "openai", "added_candidates": added}],
            }
        ),
        "DISCOVERY_RC": str(discovery_rc),
    }
    # The tracker reads the freshness job's own discovery report (downloaded artifact).
    (tmp_path / "catalog-discovery.json").write_text(
        env["DISCOVERY_JSON"] if discovery_rc < 2 else "not json", encoding="utf-8"
    )
    result = subprocess.run(
        ["bash", "-e", "-c", reports["run"]],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    decision = dict(line.split("=", 1) for line in outputs.read_text().splitlines())
    condition = writer.get("if")
    if condition is not None:
        assert condition == "steps.reports.outputs.has_findings == 'true'"
    if result.returncode == 0 and (condition is None or decision.get("has_findings") == "true"):
        shell = (
            writer["run"]
            .replace("${{ github.server_url }}", "https://github.com")
            .replace("${{ github.repository }}", "stranske/Workflows")
            .replace("${{ github.run_id }}", "37269067774")
        )
        env["NOTIFY"] = decision.get("notify", "")
        subprocess.run(["bash", "-e", "-c", shell], cwd=tmp_path, env=env, check=True)
        body = (tmp_path / "issue_body.md").read_text()
        assert "What clears each finding" in body
    assert writer["env"]["NOTIFY"] == "${{ steps.reports.outputs.notify }}"
    made = gh_log.read_text().splitlines() if gh_log.exists() else []
    assert result.returncode == expected_rc
    assert made == calls
    assert expected_message in result.stdout
    if expected_rc == 0:
        assert expected_message in summary.read_text()


def test_scheduled_runs_record_baselines_through_the_maint_79_merge_path() -> None:
    """The observed catalog becomes the baseline via an auto-merged PR, never a push."""
    workflow = yaml.safe_load(WORKFLOW.read_text())
    jobs = workflow["jobs"]
    discovery = next(s for s in jobs["freshness"]["steps"] if s.get("id") == "discovery")
    assert "--record-baselines" in discovery["run"]
    assert "baselines_changed=true" in discovery["run"]
    assert discovery["if"] == "github.event_name != 'pull_request'"

    record = jobs["record-baselines"]
    assert "github.event_name != 'pull_request'" in record["if"]
    assert "needs.freshness.outputs.baselines_changed == 'true'" in record["if"]
    assert record["permissions"] == {"contents": "read"}

    maint79 = yaml.safe_load(
        Path(".github/workflows/maint-79-verifier-corpus-harvest.yml").read_text()
    )["jobs"]["harvest"]["steps"]
    ours = record["steps"]

    def uses(steps: list[dict], prefix: str) -> str:
        return next(s["uses"] for s in steps if str(s.get("uses", "")).startswith(prefix))

    assert uses(ours, "peter-evans/create-pull-request") == uses(
        maint79, "peter-evans/create-pull-request"
    )
    cpr = next(s for s in ours if s.get("id") == "cpr")
    assert cpr["with"]["token"] == "${{ secrets.OWNER_PR_PAT }}"
    # Health 72 mirrors the registry into the consumer template; the baseline PR must
    # carry both copies or Health 72's sync push moves the head inside the window.
    mirrored = subprocess.run(
        [sys.executable, "scripts/consumer_sync/validate_template_sync.py", "--print-sources"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert "config/model_registry.json" in mirrored
    assert cpr["with"]["add-paths"].split() == [
        "config/model_registry.json",
        "templates/consumer-repo/config/model_registry.json",
    ]
    assert (
        "cp config/model_registry.json templates/consumer-repo/config/model_registry.json"
        in discovery["run"]
    )
    assert "<!-- workflow-source:automation_run -->" in cpr["with"]["body"]
    window = next(s for s in ours if s.get("id") == "review_window")["run"]
    assert "sleep 420" in window
    assert "wait_for_required_checks.sh" in window
    merge = next(s for s in ours if s.get("name") == "Enable auto-merge")["run"]
    theirs = next(s for s in maint79 if s.get("name") == "Enable auto-merge")["run"]
    assert merge == theirs


def test_baseline_waits_for_the_announcement_from_the_same_observation() -> None:
    """Review on #5563: an addition must not become 'known' before it was announced."""
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    record = jobs["record-baselines"]
    assert record["needs"] == ["freshness", "tracking-issue"]
    condition = " ".join(record["if"].split())
    assert "!cancelled()" in condition
    assert "needs.freshness.result == 'success'" in condition
    assert (
        "(needs.tracking-issue.result == 'success' || needs.tracking-issue.result == 'skipped')"
        in condition
    )
    steps = jobs["tracking-issue"]["steps"]
    download = next(s for s in steps if s.get("name") == "Download catalog discovery")
    assert download["with"]["name"] == "model-catalog-discovery-${{ github.run_id }}"
    reports = next(s for s in steps if s.get("id") == "reports")
    assert "discover_model_catalog.py" not in reports["run"]
    assert "env" not in reports  # no provider keys: it does not fetch


def test_pinned_models_issue_step_never_adds_automated_or_durable_labels() -> None:
    """The pinned-models issue must stay opener-eligible: no automated or tracker:durable labels."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    job = workflow["jobs"]["pinned-models"]
    assert job["needs"] == "freshness" or job["needs"] == ["freshness"]
    condition = " ".join(str(job["if"]).split())
    assert "schedule" in condition
    assert "workflow_dispatch" in condition
    assert job["permissions"] == {"contents": "read", "issues": "write"}

    steps = job["steps"]
    download = next(s for s in steps if s.get("name") == "Download catalog discovery")
    assert download["with"]["name"] == "model-catalog-discovery-${{ github.run_id }}"

    check_step = next(s for s in steps if s.get("id") == "pins")
    assert "tools/check_model_pins.py" in check_step["run"]
    assert "--catalog-discovery catalog-discovery.json" in check_step["run"]
    assert "--issue-body pin-issue-body.md" in check_step["run"]
    assert "--fleet-root fleet" in check_step["run"]

    issue_steps = [s for s in steps if "pinned-models issue" in str(s.get("name", "")).lower()]
    assert [s["name"] for s in issue_steps] == [
        "Open, update, or close pinned-models issue",
        "Open, update, or close fleet pinned-models issues",
    ]
    for issue_step in issue_steps:
        # A generated label would hide the issue from the opener (opener-liveness-guard.py).
        script = str(issue_step["run"])
        assert "Move pinned models to current catalog versions" in script
        assert "automated" not in script
        assert "tracker:durable" not in script
        assert "--label" not in script
        assert "--add-label" not in script
    fleet_step = issue_steps[1]
    # GITHUB_TOKEN cannot write issues in other repositories; and an issue a person opened
    # with the same title is never edited or closed, only one carrying Maint 77's marker.
    assert fleet_step["env"]["GH_TOKEN"] == "${{ secrets.OWNER_PR_PAT }}"
    assert "maint-77:fleet-pinned-models" in fleet_step["run"]


@pytest.mark.parametrize(
    ("stale_count", "existing_issue", "expected_subcommands"),
    [
        (2, "", ["issue list", "issue create"]),
        (2, "5800", ["issue list", "issue edit"]),
        (0, "5800", ["issue list", "issue close"]),
        (0, "", ["issue list"]),
    ],
    ids=["create-when-stale", "update-when-stale", "close-when-zero-stale", "noop-when-clean"],
)
def test_pinned_models_issue_lifecycle_create_update_and_close(
    tmp_path: Path,
    stale_count: int,
    existing_issue: str,
    expected_subcommands: list[str],
) -> None:
    """Exercise the pinned-models shell step for create, update, close, and clean no-op paths."""
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["pinned-models"]["steps"]
    issue_step = next(
        s for s in steps if s.get("name") == "Open, update, or close pinned-models issue"
    )

    gh = tmp_path / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        'printf "%s %s\\n" "$1" "$2" >> "$GH_CALLS"\n'
        'printf "%s\\n" "$*" >> "$GH_ARGS"\n'
        'if [ "$2" = list ] && [ -n "$EXISTING_ISSUE" ]; then printf "%s\\n" "$EXISTING_ISSUE"; fi\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)
    (tmp_path / "pin-issue-body.md").write_text("## Tasks\n- [ ] Update pin\n", encoding="utf-8")

    gh_calls = tmp_path / "gh.calls"
    gh_args = tmp_path / "gh.args"
    summary = f"pinned models: {stale_count} stale of 31 pins"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "GH_CALLS": str(gh_calls),
        "GH_ARGS": str(gh_args),
        "EXISTING_ISSUE": existing_issue,
        # Stale pins plus fleet declaration gaps; these cases have no gaps.
        "ISSUE_ITEMS": str(stale_count),
        "PIN_SUMMARY": summary,
        "CATALOGS_NOT_READ": "",
    }
    subprocess.run(["bash", "-e", "-c", issue_step["run"]], cwd=tmp_path, env=env, check=True)

    made = gh_calls.read_text(encoding="utf-8").splitlines()
    raw_args = gh_args.read_text(encoding="utf-8")
    assert made == expected_subcommands
    assert "automated" not in raw_args
    assert "tracker:durable" not in raw_args
    if stale_count == 0 and existing_issue:
        assert "pinned models: 0 stale of 31 pins" in raw_args


def _close_step_calls(tmp_path: Path, catalogs_not_read: list[str]) -> tuple[list[str], str]:
    """Run the real check step, then the real issue step, for an open issue and zero stale pins."""
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["pinned-models"]["steps"]
    check = next(s for s in steps if s.get("id") == "pins")
    issue = next(s for s in steps if s.get("name") == "Open, update, or close pinned-models issue")

    report = {
        "stale_count": 0,
        "issue_items": 0,
        "summary": "pinned models: 0 stale of 31 pins",
        "api_catalogs_not_read": catalogs_not_read,
        "fleet": {"summary": "fleet clean"},
    }
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "check_model_pins.py").write_text(
        f"open('pin-check.json', 'w').write({json.dumps(report)!r})\n", encoding="utf-8"
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        'printf "%s %s\\n" "$1" "$2" >> "$GH_CALLS"\n'
        'if [ "$2" = list ]; then echo 5800; fi\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)
    output = tmp_path / "output"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GH_CALLS": str(tmp_path / "gh.calls"),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    subprocess.run(["bash", "-e", "-c", check["run"]], cwd=tmp_path, env=env, check=True)
    outputs = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())
    for name, value in issue["env"].items():
        if "steps.pins.outputs." in value:
            env[name] = outputs[value.split("steps.pins.outputs.")[1].split()[0]]
    ran = subprocess.run(
        ["bash", "-e", "-c", issue["run"]],
        cwd=tmp_path,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return (tmp_path / "gh.calls").read_text(encoding="utf-8").splitlines(), ran.stdout


def test_the_pin_issue_stays_open_when_a_catalog_was_not_read(tmp_path: Path) -> None:
    made, printed = _close_step_calls(tmp_path, ["openai"])
    assert made == ["issue list"]
    assert "#5800 open" in printed
    assert "openai" in printed


def test_the_pin_issue_closes_after_a_complete_read(tmp_path: Path) -> None:
    made, _printed = _close_step_calls(tmp_path, [])
    assert made == ["issue list", "issue close"]


def test_fleet_clone_only_exposes_successful_checkouts(tmp_path: Path) -> None:
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["pinned-models"]["steps"]
    script = next(s["run"] for s in steps if s["name"] == "Clone fleet repositories")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "fleet_model_pins.json").write_text(
        json.dumps({"repos": {"stranske/Alpha": {}, "stranske/Beta": {}}})
    )
    git = tmp_path / "git"
    git.write_text(
        "#!/bin/bash\n" 'mkdir -p "${@: -1}"\n' 'case "${@: -1}" in */Alpha) exit 17 ;; esac\n'
    )
    git.chmod(0o755)
    result = subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert [entry.name for entry in (tmp_path / "fleet").iterdir()] == ["Beta"]
    assert "stranske/Alpha: clone exited 17" in result.stdout
    assert (
        "Cloned 1 of 2 fleet repositories (1 clone failures, 0 publish failures)" in result.stdout
    )


@pytest.mark.skipif(shutil.which("jq") is None, reason="evaluate the GitHub CLI issue filter")
@pytest.mark.parametrize(
    "case",
    [
        "unread-checkout",
        "missing-source",
        "unclassified-source",
        "unread-catalog",
        "unchecked-pin",
        "complete",
        "incidental-marker",
        "extraction-failure",
        "missing-body",
        "github-failure",
        "stale-update",
        "incidental-marker-with-stale",
    ],
)
def test_fleet_pinned_models_issue_lifecycle(tmp_path: Path, case: str) -> None:
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["pinned-models"]["steps"]
    script = next(s["run"] for s in steps if s["name"].endswith("fleet pinned-models issues"))
    alpha = {
        "read": True,
        "stale_count": 0,
        "summary": "pinned models: 0 stale of 1 pins",
        "missing_sources": [],
        "unclassified": [],
        "api_catalogs_not_read": [],
        "unchecked_count": 0,
    }
    incomplete = {
        "unread-checkout": {"read": False},
        "missing-source": {"missing_sources": ["app.py"]},
        "unclassified-source": {"unclassified": ["app.py"]},
        "unread-catalog": {"api_catalogs_not_read": ["openai"]},
    }
    alpha.update(incomplete.get(case, {}))
    if case == "unchecked-pin":
        # A provider with no catalog here (github-models) is permanent: it never holds an
        # issue open, or 12 of 13 fleet issues could never close.
        alpha["unchecked_count"] = 1
    repos = {"stranske/Alpha": alpha}
    marker = "<!-- maint-77:fleet-pinned-models -->"
    issue_body = f"Intro\r\n{marker}\r\nDetails"
    if case.startswith("incidental-marker"):
        issue_body = f"Notes about {marker}\nmaint-77:fleet-pinned-models"
    if case in {"github-failure", "stale-update", "incidental-marker-with-stale", "missing-body"}:
        alpha.update(stale_count=1, missing_sources=["other.py"])
        if case != "missing-body":
            (tmp_path / "fleet-issues").mkdir()
            (tmp_path / "fleet-issues" / "stranske__Alpha.md").write_text(f"{marker}\n")
    if case == "github-failure":
        repos["stranske/Beta"] = {**alpha, "stale_count": 0, "missing_sources": []}
    if case == "extraction-failure":
        # A valid first row may already have been written when the next row fails.
        repos["stranske/Beta"] = {"read": True}
    (tmp_path / "pin-check.json").write_text(json.dumps({"fleet": {"repos": repos}}))
    (tmp_path / "issues.json").write_text(
        json.dumps(
            [
                {
                    "number": 42,
                    "title": "Move pinned models to current catalog versions",
                    "body": issue_body,
                }
            ]
        )
    )
    gh = tmp_path / "gh"
    gh.write_text(
        "#!/bin/bash\n"
        "command=$2\n"
        "shift 2\n"
        'while [ "$#" -gt 0 ]; do\n'
        '  case "$1" in\n'
        "    --repo) repo=$2; shift ;;\n"
        "    --jq) filter=$2; shift ;;\n"
        "  esac\n"
        "  shift\n"
        "done\n"
        'printf "%s %s\\n" "$command" "$repo" >> gh.calls\n'
        'if [ "$command" = edit ] && [ "$FAIL_EDIT" = yes ]; then exit 1; fi\n'
        'if [ "$command" = list ]; then exec jq -r "$filter" issues.json; fi\n'
    )
    gh.chmod(0o755)
    result = subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "FAIL_EDIT": "yes" if case == "github-failure" else "no",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    calls_file = tmp_path / "gh.calls"
    calls = calls_file.read_text().splitlines() if calls_file.exists() else []
    expected_calls = {
        "complete": ["list stranske/Alpha", "close stranske/Alpha"],
        "unchecked-pin": ["list stranske/Alpha", "close stranske/Alpha"],
        "incidental-marker": ["list stranske/Alpha"],
        "incidental-marker-with-stale": ["list stranske/Alpha", "create stranske/Alpha"],
        "stale-update": ["list stranske/Alpha", "edit stranske/Alpha"],
        "github-failure": [
            "list stranske/Alpha",
            "edit stranske/Alpha",
            "list stranske/Beta",
            "close stranske/Beta",
        ],
    }
    assert calls == expected_calls.get(case, []), result
    assert result.returncode == int(
        case in {"extraction-failure", "github-failure", "missing-body"}
    )
    if case == "github-failure":
        assert "stranske/Alpha: could not update #42" in result.stdout
        assert "::error::1 fleet issue reads or writes failed" in result.stdout


def test_clone_fleet_repositories_authenticates_private_repos_via_credential_helper(
    tmp_path: Path,
) -> None:
    """Private fleet repos (e.g. stranske/Counter_Risk) must clone via OWNER_PR_PAT helper."""
    steps = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["pinned-models"]["steps"]
    clone_step = next(s for s in steps if s.get("name") == "Clone fleet repositories")
    assert clone_step["env"]["GH_TOKEN"] == "${{ secrets.OWNER_PR_PAT }}"
    assert clone_step["env"]["GIT_TERMINAL_PROMPT"] == "0"
    script = str(clone_step["run"])
    assert "x-access-token:${" not in script
    assert "credential.helper=" in script

    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "fleet_model_pins.json").write_text(
        json.dumps({"repos": {"stranske/Counter_Risk": {}}}),
        encoding="utf-8",
    )
    git = tmp_path / "git"
    git.write_text(
        "#!/bin/bash\n"
        'printf "%s\\n" "$*" >> git.calls\n'
        'dest="${@: -1}"\n'
        'mkdir -p "$dest"\n',
        encoding="utf-8",
    )
    git.chmod(0o755)
    isolated_home = tmp_path / "home"
    isolated_home.mkdir()
    empty_gitconfig = tmp_path / "empty-gitconfig"
    empty_gitconfig.write_text("", encoding="utf-8")
    result = subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=tmp_path,
        env={
            **os.environ,
            "HOME": str(isolated_home),
            "GIT_CONFIG_GLOBAL": str(empty_gitconfig),
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "GH_TOKEN": "test-secret-token",
            "GIT_TERMINAL_PROMPT": "0",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "fleet" / "Counter_Risk").is_dir()
    calls = (tmp_path / "git.calls").read_text(encoding="utf-8")
    assert "-c credential.helper=" in calls
    assert "https://github.com/stranske/Counter_Risk.git" in calls
    assert "test-secret-token" not in calls
