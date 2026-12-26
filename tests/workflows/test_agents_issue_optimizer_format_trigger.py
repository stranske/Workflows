import json
import sys
from pathlib import Path

import pytest
import yaml
from scripts.langchain import issue_dedup

WORKFLOW_PATH = Path(".github/workflows/agents-issue-optimizer.yml")
CONSUMER_WORKFLOW_PATH = Path(
    "templates/consumer-repo/.github/workflows/agents-issue-optimizer.yml"
)
GUARD_PATH = Path(".github/workflows/agents-issue-format-guard.yml")
CONSUMER_GUARD_PATH = Path(
    "templates/consumer-repo/.github/workflows/agents-issue-format-guard.yml"
)
WORKFLOW_CATALOG_PATH = Path("docs/ci/WORKFLOWS.md")
CONSUMER_GUIDE_PATH = Path("templates/consumer-repo/WORKFLOW_USER_GUIDE.md")


def _load_workflow() -> dict:
    assert WORKFLOW_PATH.exists(), "agents-issue-optimizer.yml must exist"
    return yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))


def test_issue_optimizer_triggers_on_labeled_event() -> None:
    workflow = _load_workflow()
    triggers = workflow.get("on") or workflow.get(True) or {}
    issues = triggers.get("issues") or {}
    types = issues.get("types") or []
    assert "labeled" in types


@pytest.mark.parametrize(
    "path", [WORKFLOW_PATH, CONSUMER_WORKFLOW_PATH], ids=["source", "template"]
)
def test_issue_optimizer_filters_before_joining_issue_concurrency(path: Path) -> None:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    job = workflow["jobs"]["optimize_issue"]
    condition = " ".join(job["if"].split())
    assert condition == (
        "github.event_name == 'workflow_dispatch' || "
        "(github.event_name == 'issues' && github.event.action == 'labeled' && "
        """(contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), """
        "github.event.issue.author_association) || "
        """contains(fromJSON('["github-actions[bot]","agents-workflows-bot[bot]","""
        """"stranske-keepalive[bot]","renovate[bot]","dependabot[bot]"]'), """
        "github.event.issue.user.login) || "
        "github.event.sender.login == github.repository_owner || "
        "github.event.sender.login != github.event.issue.user.login) && "
        """contains(fromJSON('["agents:optimize","agents:apply-suggestions","agents:format"]'), """
        "github.event.label.name))"
    )
    assert "concurrency" not in workflow
    group = job["concurrency"]
    assert group["group"] == (
        "agents-issue-optimizer-${{ github.repository }}-${{ "
        "github.event.issue.number || github.event.inputs.issue_number || github.run_id }}"
    )
    assert group["cancel-in-progress"] is False


def test_issue_optimizer_checks_for_format_label() -> None:
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "agents:format" in text
    assert "phase=format" in text


def test_recursion_guard_links_to_managed_recovery_procedures() -> None:
    recovery_anchor = "#issue-format-hold-recovery-procedures"
    root_text = WORKFLOW_PATH.read_text(encoding="utf-8")
    consumer_text = CONSUMER_WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "/blob/${DEFAULT_BRANCH}/templates/consumer-repo/WORKFLOW_USER_GUIDE.md" in root_text
    assert "/blob/${DEFAULT_BRANCH}/WORKFLOW_USER_GUIDE.md" in consumer_text
    for text in (root_text, consumer_text):
        assert recovery_anchor in text
        assert "/blob/${DEFAULT_BRANCH}/Agents.md" not in text

    guide = CONSUMER_GUIDE_PATH.read_text(encoding="utf-8")
    assert "### Issue-format hold recovery procedures" in guide
    assert "Remove `agents:auto-pilot-pause`" in guide


def test_recursion_guard_counts_only_self_dispatched_retries() -> None:
    for path in (WORKFLOW_PATH, CONSUMER_WORKFLOW_PATH):
        text = path.read_text(encoding="utf-8")
        guard = text[text.index("Check optimizer recursion guard") : text.index("Get issue body")]
        assert "--workflow=agents-issue-optimizer.yml" in guard
        assert "--event workflow_dispatch" in guard
        assert "--limit 100" in guard
        assert "and (.displayTitle | endswith($issue))" in guard


@pytest.mark.parametrize("path", [WORKFLOW_PATH, CONSUMER_WORKFLOW_PATH])
@pytest.mark.parametrize(
    ("label", "labels", "read_status", "expected"),
    [
        # Auto-Pilot is retired (#5379): a leftover `agents:auto-pilot` label no longer
        # makes the optimizer skip the issue.
        (
            "agents:optimize",
            "sync\nagents:auto-pilot",
            0,
            "phase=analyze\nissue_number=1768\nshould_run=true",
        ),
        (
            "agents:apply-suggestions",
            "agents:auto-pilot\nsync",
            0,
            "phase=apply\nissue_number=1768\nshould_run=true",
        ),
        ("agents:optimize", "", 0, "phase=analyze\nissue_number=1768\nshould_run=true"),
        ("agents:apply-suggestions", "sync", 0, "phase=apply\nissue_number=1768\nshould_run=true"),
        # The label phase no longer reads labels, so a failing read cannot block it.
        ("agents:apply-suggestions", "", 1, "phase=apply\nissue_number=1768\nshould_run=true"),
    ],
)
def test_label_phase_selects_phase_without_an_owner_label_check(
    path: Path, label: str, labels: str, read_status: int, expected: str | None, tmp_path: Path
) -> None:
    import os
    import subprocess

    steps = yaml.safe_load(path.read_text())["jobs"]["optimize_issue"]["steps"]
    selector = next(step["run"] for step in steps if step.get("id") == "check")
    gh = tmp_path / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        'case " $* " in\n'
        '  *" --repo $GITHUB_REPOSITORY "*) ;;\n'
        "  *) exit 1 ;;\n"
        "esac\n"
        'printf "%s\\n" "$ISSUE_LABELS"\n'
        'exit "$LABEL_READ_STATUS"\n'
    )
    gh.chmod(0o755)
    output = tmp_path / "output"
    output.touch()
    result = subprocess.run(
        ["bash", "-c", selector],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "EVENT_NAME": "issues",
            "LABEL_NAME": label,
            "EVENT_ISSUE_NUMBER": "1768",
            "GITHUB_REPOSITORY": "example/travel",
            "GITHUB_OUTPUT": str(output),
            "ISSUE_LABELS": labels,
            "LABEL_READ_STATUS": str(read_status),
        },
    )
    if expected is None:
        assert result.returncode != 0
        assert output.read_text() == ""
    else:
        assert result.returncode == 0, result.stderr
        assert output.read_text().strip() == expected


def test_format_optimizer_rechecks_live_hold_and_exemption_state() -> None:
    for path in (WORKFLOW_PATH, CONSUMER_WORKFLOW_PATH):
        text = path.read_text(encoding="utf-8")
        assert "format_issue_is_eligible" in text
        assert "format-eligibility.json" in text
        assert 'DISPATCH_PHASE" == "format"' in text
        for label in (
            "agents:auto-pilot-pause",
            "needs-human",
            "tracker:durable",
            "wontfix",
        ):
            assert label in text
        assert "bot-authored issues are exempt" in text


def test_automated_issues_are_exempt_and_release_stale_format_leases() -> None:
    for text in (
        GUARD_PATH.read_text(encoding="utf-8"),
        CONSUMER_GUARD_PATH.read_text(encoding="utf-8"),
    ):
        assert "github.event.label.name == 'automated'" in text
        assert text.count('. == "automated"') >= 1
        assert "Clear stale format lease from exempt issues" in text
        assert "steps.issue.outputs.exempt == 'true'" in text
        assert '--remove-label "agents:format"' in text

    for text in (
        WORKFLOW_PATH.read_text(encoding="utf-8"),
        CONSUMER_WORKFLOW_PATH.read_text(encoding="utf-8"),
    ):
        assert text.count('. == "automated"') >= 1
        assert "issue body explicitly forbids dispatch" in text
        assert "could not re-check issue eligibility; refusing format work" in text

    catalog = WORKFLOW_CATALOG_PATH.read_text(encoding="utf-8")
    assert "durable, wontfix, automated, and bot-authored issues remain exempt" in catalog
    assert "an exempt issue immediately releases any stale `agents:format` lease" in catalog


def test_format_optimizer_releases_lease_after_eligibility_skip() -> None:
    for path in (WORKFLOW_PATH, CONSUMER_WORKFLOW_PATH):
        text = path.read_text(encoding="utf-8")
        assert "release_format_lease_after_skip" in text
        assert text.count('release_format_lease_after_skip "') == 2
        release_block = text[
            text.index("release_format_lease_after_skip()") : text.index(
                'if [[ "$EVENT_NAME" == "workflow_dispatch" ]]'
            )
        ]
        assert 'any(. == "agents:format")' in release_block
        assert '--remove-label "agents:format"' in release_block
        assert '--repo "$GITHUB_REPOSITORY"' in release_block


def test_issue_optimizer_validates_format_and_apply_bodies() -> None:
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    consumer_text = CONSUMER_WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "python3 .github/scripts/issue_format.py /tmp/formatted_body.md" in text
    assert "python3 .github/scripts/issue_format.py /tmp/updated_body.md" in text
    # Consumer template vendors issue_format.py from the Workflows sparse checkout.
    assert (
        "python workflows-scripts/.github/scripts/issue_format.py /tmp/formatted_body.md"
        in consumer_text
    )
    assert (
        "python workflows-scripts/.github/scripts/issue_format.py /tmp/updated_body.md"
        in consumer_text
    )
    for workflow in (text, consumer_text):
        assert "format_validation_report.md" in workflow
        assert "**Format validation report:**" in workflow
        assert 'gh issue comment "${ISSUE_NUMBER}" --body-file -' in workflow


def test_format_guard_deduplicates_inflight_optimizer_dispatch() -> None:
    guard = GUARD_PATH.read_text(encoding="utf-8")
    consumer = CONSUMER_GUARD_PATH.read_text(encoding="utf-8")
    for text in (guard, consumer):
        assert "Re-fetch before side effects" in text
        assert "no completion marker written so later runs can retry" in text
        assert 'marker="<!-- format-guard:$fingerprint -->"' in text
        assert "comment.user?.login === 'github-actions[bot]'" in text
        assert "comment.user?.id == null || comment.user.id === 41898282" in text
        assert "createTokenAwareRetry" in text
        assert "paginateWithRetry" in text
        assert "github.rest.issues.listComments" in text
        assert "per_page: 100" in text
        assert "format_guard_attempts" in text
        assert "max_format_guard_attempts=3" in text
        assert "format_guard_next_attempt=$((format_guard_attempts + 1))" in text
        assert "FORMAT_GUARD_RETRY_PREFIX" in text
        assert "isCurrentAttemptMarker" in text
        assert ".displayTitle | endswith($issue)" in text
        assert ".displayTitle | contains($issue)" not in text
        assert "agents:auto-pilot-pause" in text
        assert "Automated formatting paused after" in text
        assert "Fix the issue body manually" not in text
        assert "No human action is required" in text
        assert "opener lane (opener-core) rewrites and re-validates paused issues" in text
        assert "<!-- format-guard:attempt-cap -->" in text
        assert text.index("max_format_guard_attempts=3") < text.index(
            "gh workflow run agents-issue-optimizer.yml"
        )
        assert "max_optimizer_crashes=3" in text
        assert "<!-- issue-optimizer:rewrite-failed -->" in text
        assert "agents-issue-optimizer workflow encountered an error" in text
        for cap in (
            '"$rewrite_attempts" -ge "$max_format_guard_attempts"',
            '"$optimizer_crashes" -ge "$max_optimizer_crashes"',
            '"$window_dispatches" -ge "$max_format_guard_dispatches"',
        ):
            assert text.index(cap) < text.index("gh workflow run agents-issue-optimizer.yml")
        # Blocking and drainable quantities print on every run, not only at the cap.
        assert "Format guard budget: real rewrite attempts" in text
        assert "github_token: ${{ github.token }}" in text
        assert "secrets: ${{ toJSON(secrets) }}" not in text
        assert '"$trusted_marker" == true && "$has_format_label" == true' in text
        assert "already routed and in flight; skipping duplicate dispatch" in text
        # Every accepted dispatch records a distinct marker, so a retry after the
        # format lease is released still consumes the bounded retry budget.
        assert text.index("gh workflow run agents-issue-optimizer.yml") < text.index(
            'echo "$attempt_marker"'
        )


def test_format_guard_rechecks_after_format_lease_release() -> None:
    for path in (GUARD_PATH, CONSUMER_GUARD_PATH):
        text = path.read_text(encoding="utf-8")
        condition = text[text.index("if: >-") : text.index("runs-on: ubuntu-latest")]
        assert "github.event.action == 'unlabeled'" in condition
        assert "github.event.label.name == 'agents:format'" in condition
        # Applying agents:format already starts the optimizer via issues:labeled;
        # the guard must react only when the lease is removed.
        labeled_format = "github.event.action == 'labeled'" in condition and condition.index(
            "github.event.action == 'labeled'"
        ) < condition.index("github.event.label.name == 'agents:format'")
        assert not labeled_format


def test_format_optimizer_dispatches_guard_after_failed_lease_release() -> None:
    for text in (
        WORKFLOW_PATH.read_text(encoding="utf-8"),
        CONSUMER_WORKFLOW_PATH.read_text(encoding="utf-8"),
    ):
        release_idx = text.index("Release failed format lease")
        release_block = text[release_idx : release_idx + 1500]
        remove_idx = release_block.index(
            'gh issue edit "$ISSUE_NUMBER" --remove-label "agents:format"'
        )
        dispatch_idx = release_block.index("gh workflow run agents-issue-format-guard.yml")
        assert remove_idx < dispatch_idx
        assert '-f issue_number="$ISSUE_NUMBER"' in release_block
        assert (
            '|| echo "::warning::could not dispatch format guard retry after lease release"'
            in release_block
        )


def test_format_guard_attempt_marker_sequence_consumes_retry_budget() -> None:
    """Exercise the marker contract used by the workflow's routing step."""
    fingerprint = "abc123def456"
    marker = f"<!-- format-guard:{fingerprint} -->"
    retry_prefix = f"<!-- format-guard:{fingerprint}:attempt:"

    def count_accepted_attempts(comments: list[tuple[str, str]]) -> int:
        return sum(
            author == "github-actions[bot]" and (marker in body or retry_prefix in body)
            for author, body in comments
        )

    comments = [("github-actions[bot]", marker)]
    assert count_accepted_attempts(comments) == 1
    comments.append(("github-actions[bot]", f"{retry_prefix}2 -->"))
    comments.append(("github-actions[bot]", f"{retry_prefix}3 -->"))
    comments.append(("outside-user", f"{retry_prefix}4 -->"))
    assert count_accepted_attempts(comments) == 3


def test_format_lease_is_required_and_released_after_failure() -> None:
    guard = GUARD_PATH.read_text(encoding="utf-8")
    consumer_guard = CONSUMER_GUARD_PATH.read_text(encoding="utf-8")
    for text in (guard, consumer_guard):
        assert "could not acquire agents:format lease" in text
        lease_idx = text.index("could not acquire agents:format lease")
        dispatch_idx = text.index("gh workflow run agents-issue-optimizer.yml")
        assert lease_idx < dispatch_idx
        assert "exit 1" in text[lease_idx:dispatch_idx]
        # Dispatch must stay inside the success path after lease acquisition.
        assert '--add-label "agents:format"' in text[:dispatch_idx]
        # Clock capture precedes the dispatch so an accepted-but-errored CLI can be
        # reconciled; lease release stays inside the failure block only after that probe.
        failure_start = text.index("if ! gh workflow run agents-issue-optimizer.yml")
        assert "dispatch_attempted_at=" in text[dispatch_idx - 200 : failure_start]
        failure_end = text.index("\n          fi", failure_start)
        failure_block = text[failure_start:failure_end]
        assert "preserving agents:format lease" in failure_block
        assert '--remove-label "agents:format"' in failure_block
        assert '|| echo "::warning::could not release failed agents:format lease"' in failure_block
        assert "recorded the accepted attempt for the retry cap" in failure_block

    for text in (
        WORKFLOW_PATH.read_text(encoding="utf-8"),
        CONSUMER_WORKFLOW_PATH.read_text(encoding="utf-8"),
    ):
        assert "Release failed format lease" in text
        assert "(failure() || cancelled())" in text
        assert "steps.check.outputs.phase == 'format'" in text
        assert "github.event.inputs.phase == 'format'" in text
        assert "github.event.label.name == 'agents:format'" in text
        assert 'gh issue edit "$ISSUE_NUMBER" --remove-label "agents:format"' in text


def test_format_guard_uses_event_inputs_and_fails_closed_on_revalidation_errors() -> None:
    for text in (
        GUARD_PATH.read_text(encoding="utf-8"),
        CONSUMER_GUARD_PATH.read_text(encoding="utf-8"),
    ):
        assert "github.event.inputs.issue_number ||\n    github.run_id" in text
        assert "github.event.issue.number || github.event.inputs.issue_number" in text
        assert "revalidate_rc=$?" in text
        assert (
            'python3 .github/scripts/issue_format.py body.md > report.md 2> "$error_file"' in text
        )
        # Exit 0: live body now conforms — skip optimizer dispatch.
        assert 'if [[ "$revalidate_rc" -eq 0 ]]; then' in text
        assert "Live body now conforms — skipping optimizer dispatch." in text
        # Exit 1 + stderr: validator crash — fail closed before fingerprint/dispatch.
        assert 'if [[ "$revalidate_rc" -eq 1 && -s "$error_file" ]]; then' in text
        assert "::error::issue-format validator failed unexpectedly during revalidation" in text
        # Other non-zero: propagate; exit 1 with empty stderr continues to fingerprint.
        assert 'if [[ "$revalidate_rc" -ne 1 ]]; then' in text
        assert 'fingerprint="$(sha256sum body.md | cut -c1-12)"' in text

    for text in (
        WORKFLOW_PATH.read_text(encoding="utf-8"),
        CONSUMER_WORKFLOW_PATH.read_text(encoding="utf-8"),
    ):
        assert (
            "github.event.issue.number || github.event.inputs.issue_number || github.run_id" in text
        )


def test_format_guard_revalidates_before_clearing_state_and_skips_closed_issues() -> None:
    for text in (
        GUARD_PATH.read_text(encoding="utf-8"),
        CONSUMER_GUARD_PATH.read_text(encoding="utf-8"),
    ):
        resolve_idx = text.index("- name: Resolve issue")
        setup_idx = text.index("- name: Setup API client")
        assert resolve_idx < setup_idx
        assert (
            "steps.issue.outputs.exempt != 'true' && steps.issue.outputs.held != 'true'"
            in text[setup_idx : setup_idx + 250]
        )
        invalidate_idx = text.index("- name: Invalidate stale format completion")
        route_idx = text.index("- name: Route non-conforming issue to the optimizer")
        invalidate = text[invalidate_idx:route_idx]
        assert "steps.issue.outputs.state == 'OPEN'" in invalidate
        assert "Live body now conforms — preserving agents:formatted." in invalidate
        assert "validator failed unexpectedly during label revalidation" in invalidate
        route = text[route_idx:]
        assert "steps.issue.outputs.state == 'OPEN'" in route
        assert "Issue is now closed — skipping optimizer dispatch." in route


def _format_step_script(path: Path) -> str:
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    for step in workflow["jobs"]["optimize_issue"]["steps"]:
        if step.get("name") == "Phase 3 - Format Issue":
            return step["run"]
    raise AssertionError(f"Phase 3 step not found in {path}")


def test_format_phase_records_rewrite_failure_as_completed_attempt() -> None:
    for path in (WORKFLOW_PATH, CONSUMER_WORKFLOW_PATH):
        text = path.read_text(encoding="utf-8")
        workflow = yaml.safe_load(text)
        steps = {step.get("name"): step for step in workflow["jobs"]["optimize_issue"]["steps"]}
        phase3 = steps["Phase 3 - Format Issue"]
        # The marker must be authored by github-actions[bot]: the guard trusts no other.
        assert phase3["env"]["MARKER_TOKEN"] == "${{ github.token }}"
        assert "<!-- issue-optimizer:rewrite-failed -->" in phase3["run"]
        assert "rewrite_failed=true" in phase3["run"]
        assert "steps.format.outputs.rewrite_failed != 'true'" in steps["Manage labels"]["if"]
        release_if = steps["Release failed format lease"]["if"]
        assert release_if.startswith("steps.format.outputs.rewrite_failed == 'true' ||")
        # Real crashes keep the generic failure report the guard counts as a crash.
        assert "The agents-issue-optimizer workflow encountered an error." in text


def _run_format_step(tmp_path: Path, path: Path, result: dict, validator_rc: int = 0):
    import json
    import os
    import shutil
    import subprocess

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    payload = tmp_path / "result.json"
    payload.write_text(json.dumps(result), encoding="utf-8")
    calls = tmp_path / "gh-calls.txt"
    real_python = shutil.which("python3")
    python_stub = (
        "#!/usr/bin/env bash\n"
        'case "$1" in\n'
        f"  *issue_formatter.py) cat '{payload}' ;;\n"
        f"  *issue_format.py) echo 'validator report'; exit {validator_rc} ;;\n"
        f'  *) exec "{real_python}" "$@" ;;\n'
        "esac\n"
    )
    for name in ("python", "python3"):
        (bin_dir / name).write_text(python_stub, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    (bin_dir / "gh").write_text(
        f"#!/usr/bin/env bash\nprintf '%s GH_TOKEN=%s\\n' \"$*\" \"$GH_TOKEN\" >> '{calls}'\n"
        f"cat >> '{calls}'\n",
        encoding="utf-8",
    )
    (bin_dir / "gh").chmod(0o755)
    output = tmp_path / "github_output"
    output.touch()
    completed = subprocess.run(
        ["bash", "-e", "-c", _format_step_script(path).replace("/tmp/", f"{tmp_path}/")],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        env={
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "GITHUB_OUTPUT": str(output),
            "ISSUE_NUMBER": "7",
            "GH_TOKEN": "app-token",
            "MARKER_TOKEN": "workflow-token",
        },
    )
    gh_calls = calls.read_text(encoding="utf-8") if calls.exists() else ""
    return completed, gh_calls, output.read_text(encoding="utf-8")


def test_format_phase_rewrite_failure_exits_green_with_marker(tmp_path: Path) -> None:
    for index, path in enumerate((WORKFLOW_PATH, CONSUMER_WORKFLOW_PATH)):
        case = tmp_path / str(index)
        case.mkdir()
        completed, gh_calls, outputs = _run_format_step(
            case,
            path,
            {
                "formatted_body": None,
                "rewrite_failed": True,
                "rewrite_report": "`Tasks` item must name a concrete file",
                "error": "not agent-processable after 2 rewrite rounds: x",
            },
        )
        assert completed.returncode == 0, completed.stderr
        assert "rewrite_failed=true" in outputs
        assert "issue comment 7 --body-file - GH_TOKEN=workflow-token" in gh_calls
        assert "<!-- issue-optimizer:rewrite-failed -->" in gh_calls
        assert "`Tasks` item must name a concrete file" in gh_calls
        assert "issue edit" not in gh_calls


def test_format_phase_invalid_formatted_body_is_a_rewrite_failure(tmp_path: Path) -> None:
    completed, gh_calls, outputs = _run_format_step(
        tmp_path, WORKFLOW_PATH, {"formatted_body": "## Tasks\n- [ ] x"}, validator_rc=1
    )
    assert completed.returncode == 0, completed.stderr
    assert "rewrite_failed=true" in outputs
    assert "<!-- issue-optimizer:rewrite-failed -->" in gh_calls


def test_format_phase_crash_still_fails_without_marker(tmp_path: Path) -> None:
    completed, gh_calls, outputs = _run_format_step(
        tmp_path, WORKFLOW_PATH, {"formatted_body": None, "error": "boom"}
    )
    assert completed.returncode == 1
    assert "rewrite_failed" not in outputs
    assert "issue-optimizer:rewrite-failed" not in gh_calls


def test_docs_say_paused_issues_go_to_the_opener_lane() -> None:
    phrase = "opener lane (opener-core)"
    guide = " ".join(CONSUMER_GUIDE_PATH.read_text(encoding="utf-8").split())
    catalog = WORKFLOW_CATALOG_PATH.read_text(encoding="utf-8")
    assert "### Format-guard pause" in guide
    assert f"{phrase} rewrites and re-validates paused issues automatically" in guide
    assert f"{phrase} rewrites and re-validates paused issues automatically" in catalog
    assert "tells an operator to repair the issue body" not in catalog


@pytest.mark.parametrize("workflow_path", [WORKFLOW_PATH, CONSUMER_WORKFLOW_PATH])
def test_optimizer_advisory_excludes_self_before_ranking_and_retains_marker(
    workflow_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workflow = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    step = next(
        step
        for step in workflow["jobs"]["optimize_issue"]["steps"]
        if step["name"] == "Advisory issue dedup check"
    )
    advisory = step["run"].split("python - <<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    source = compile(advisory.replace("/tmp/", f"{tmp_path}/"), str(workflow_path), "exec")
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setitem(sys.modules, "issue_dedup", issue_dedup)

    issue_number = 4686
    other_numbers = [4684, 4683, 4682, 4681, 4680]
    (tmp_path / "issue.json").write_text(
        json.dumps({"number": issue_number, "title": "Issue title", "body": "Issue body"}),
        encoding="utf-8",
    )
    (tmp_path / "open_issues.json").write_text(
        json.dumps([{"number": number} for number in [issue_number, *other_numbers]]),
        encoding="utf-8",
    )
    comments = tmp_path / "dedup_comments.json"
    comments.write_text("[]", encoding="utf-8")
    seen = []

    def build_store(candidates):
        numbers = [candidate["number"] for candidate in candidates]
        seen.append(numbers)
        return numbers

    def top_matches(store, query, *, threshold, k):
        assert query == "Issue title\nIssue body"
        assert threshold == 0.82 and k == 5
        return store[:k]

    monkeypatch.setattr(issue_dedup, "build_issue_vector_store", build_store)
    monkeypatch.setattr(issue_dedup, "find_similar_issues", top_matches)
    monkeypatch.setattr(
        issue_dedup,
        "format_similar_issues_comment",
        lambda matches, *, max_items: json.dumps(matches[:max_items]),
    )
    exec(source, {})
    report = tmp_path / "dedup_comment.md"
    assert seen == [other_numbers]
    assert json.loads(report.read_text(encoding="utf-8")) == other_numbers

    report.unlink()
    comments.write_text(json.dumps([{"body": issue_dedup.SIMILAR_ISSUES_MARKER}]), encoding="utf-8")
    with pytest.raises(SystemExit) as outcome:
        exec(source, {})
    assert outcome.value.code == 0
    assert seen == [other_numbers]
    assert not report.exists()
