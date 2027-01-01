"""Tests for scripts/consumer_sync/describe_sync_failure.py (Workflows#6515)."""

from __future__ import annotations

import email.message
import http.server
import os
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml
from scripts.consumer_sync import describe_sync_failure as mod

REPO_ROOT = Path(__file__).resolve().parents[3]
MAINT_68_PATH = REPO_ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"

# Saved job structure from Maint 68 run 48934168206 where 1 of 13 copy jobs failed.
THIRTEEN_COPY_JOBS_ONE_FAILED = [
    {
        "id": 150503000001,
        "name": "Prepare sync from manifest",
        "conclusion": "success",
        "steps": [{"name": "Compile typed consumer sync plan", "conclusion": "success"}],
    },
    {
        "id": 150503000002,
        "name": "Read native no-impact canary receipt",
        "conclusion": "skipped",
        "steps": [],
    },
    {
        "id": 150503000003,
        "name": "Validate sync files",
        "conclusion": "success",
        "steps": [{"name": "Validate YAML", "conclusion": "success"}],
    },
    {
        "id": 150503000004,
        "name": "Sync stranske/Template",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000005,
        "name": "Sync stranske/Counter_Risk",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000006,
        "name": "Sync stranske/Inv-Man-Intake",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503533910,
        "name": "Sync stranske/learning-management-system",
        "conclusion": "failure",
        "steps": [
            {"name": "Clone consumer repo", "conclusion": "success"},
            {"name": "Apply manifest entries", "conclusion": "success"},
            {"name": "Create sync PR", "conclusion": "failure"},
            {"name": "Upload sync result artifact", "conclusion": "success"},
        ],
    },
    {
        "id": 150503000008,
        "name": "Sync stranske/Ready",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000009,
        "name": "Sync stranske/Orchestrator",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000010,
        "name": "Sync stranske/Fine-Art-Archive",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000011,
        "name": "Sync stranske/Manager-Database",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000012,
        "name": "Sync stranske/Doc-Lineage",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000013,
        "name": "Sync stranske/Manager-Mosaic",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000014,
        "name": "Sync stranske/Pension-Data",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000015,
        "name": "Sync stranske/Trend_Model_Project",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000016,
        "name": "Sync stranske/Deliverable-Render",
        "conclusion": "success",
        "steps": [{"name": "Create sync PR", "conclusion": "success"}],
    },
    {
        "id": 150503000017,
        "name": "Create failure issue",
        "conclusion": None,
        "steps": [],
    },
]

# Saved job structure from Maint 68 run 52148768860 that stopped before copying.
STOPPED_BEFORE_COPYING_JOBS = [
    {
        "id": 161254558531,
        "name": "Prepare sync from manifest",
        "conclusion": "failure",
        "steps": [
            {"name": "Checkout", "conclusion": "success"},
            {"name": "Compile typed consumer sync plan", "conclusion": "failure"},
        ],
    },
    {
        "id": 161254558532,
        "name": "Read native no-impact canary receipt",
        "conclusion": "skipped",
        "steps": [],
    },
    {
        "id": 161254558533,
        "name": "Validate sync files",
        "conclusion": "skipped",
        "steps": [],
    },
    {
        "id": 161254558534,
        "name": "Sync ${{ matrix.repo }}",
        "conclusion": "skipped",
        "steps": [],
    },
    {
        "id": 161254558535,
        "name": "Create failure issue",
        "conclusion": None,
        "steps": [],
    },
]

RATE_LIMIT_LOG_TAIL = """\
2026-12-27T20:47:24.6605683Z ##[group]Run repo_full="$TARGET_REPOSITORY"
2026-12-27T20:47:24.6610325Z   *) echo "::error::Consumer repository must use owner/name form: $repo_full"; exit 1 ;;
2026-12-27T20:47:24.6615000Z ##[endgroup]
2026-12-27T20:47:28.2323047Z   GH_TOKEN: ***
2026-12-27T20:47:28.2323274Z ##[endgroup]
2026-12-27T20:47:28.6388342Z GraphQL: API rate limit already exceeded for user ID 23046322.
2026-12-27T20:47:28.6422734Z ##[error]Process completed with exit code 1.
2026-12-27T20:47:28.6507164Z ##[group]Run mkdir -p artifacts/consumer-sync-results
2026-12-27T20:47:28.6507591Z mkdir -p artifacts/consumer-sync-results
2026-12-27T20:47:28.6995095Z ##[endgroup]
2026-12-27T20:47:29.2902266Z Finished uploading artifact content to blob storage!
2026-12-27T20:47:29.9327760Z Post job cleanup.
2026-12-27T20:47:30.2740134Z Token revoked
2026-12-27T20:47:30.3107555Z Cleaning up orphan processes
"""

MANIFEST_ERROR_LOG_TAIL = """\
2026-12-27T17:58:48.0550010Z ##[group]Run python scripts/sync_manifest_compiler.py
2026-12-27T17:58:48.0598150Z   LD_LIBRARY_PATH: /opt/hostedtoolcache/Python/3.14.11/x64/lib
2026-12-27T17:58:48.0598484Z ##[endgroup]
2026-12-27T17:58:48.2919393Z ##[error]2 manifest validation error(s):
2026-12-27T17:58:48.2927757Z   - section 'prompts', entry 6: source '.github/codex/prompts/user_review.md' is not deliverable; searched .github/codex/prompts/user_review.md
2026-12-27T17:58:48.2928744Z   - target '.github/workflows/agents-user-review.yml' requires unknown manifest target '.github/codex/prompts/user_review.md'
2026-12-27T17:58:48.3016159Z ##[error]Process completed with exit code 1.
2026-12-27T17:58:48.3241389Z Post job cleanup.
2026-12-27T17:58:48.5285986Z Cleaning up orphan processes
"""

CLONE_RATE_LIMIT_THEN_UPLOAD_503_LOG = """\
2026-12-27T20:47:24.6605683Z ##[group]Run repo_full="$TARGET_REPOSITORY"
2026-12-27T20:47:24.6615000Z ##[endgroup]
2026-12-27T20:47:28.6388342Z GraphQL: API rate limit already exceeded for user ID 23046322.
2026-12-27T20:47:28.6422734Z ##[error]Process completed with exit code 1.
2026-12-27T20:47:28.6507591Z ##[group]Run mkdir -p artifacts/consumer-sync-results
2026-12-27T20:47:28.6995095Z ##[endgroup]
2026-12-27T20:47:28.7000000Z ##[group]Run actions/upload-artifact@v7
2026-12-27T20:47:28.7100000Z ##[endgroup]
2026-12-27T20:47:29.2902266Z Error: Failed to upload artifact: HTTP 503 Service Unavailable
2026-12-27T20:47:29.9327760Z ##[error]Process completed with exit code 1.
"""

API_422_LOG_TAIL = """\
2026-12-12T05:04:54.9114647Z M\tscripts/api_client.py
2026-12-12T05:04:54.9114972Z M\tscripts/validate_run_contract.py
2026-12-12T05:04:59.4314687Z Error: GitHub API POST /repos/stranske/learning-management-system/git/trees failed (422): tree.sha 53d06b92a93de2c35551f6e16c9a2256d089cd99 is not a valid blob
2026-12-12T05:04:59.4315429Z     at withGithubApiRetry.operation.operation (/home/runner/work/Workflows/Workflows/workflows/.github/scripts/create_signed_sync_commit.js:120:19)
2026-12-12T05:04:59.4316120Z     at process.processTicksAndRejections (node:internal/process/task_queues:104:5)
2026-12-12T05:04:59.4316914Z     at async withGithubApiRetry (/home/runner/work/Workflows/Workflows/workflows/.github/scripts/github-api-with-retry.js:1020:14)
2026-12-12T05:04:59.6719694Z ##[error]Process completed with exit code 1.
2026-12-12T05:04:59.6761721Z ##[group]Run mkdir -p artifacts/consumer-sync-results
2026-12-12T05:04:59.7160350Z ##[endgroup]
2026-12-12T05:05:00.4599211Z Post job cleanup.
"""


def test_names_only_failed_repositories() -> None:
    """List only failed copy-job repos, or state that no repository was reached."""
    one_failed = mod.describe_sync_failure(
        fetch_jobs=lambda: THIRTEEN_COPY_JOBS_ONE_FAILED,
        fetch_log=lambda _job_id: API_422_LOG_TAIL,
    )
    assert one_failed.failed_repositories == ("stranske/learning-management-system",)
    assert one_failed.affected_repos_markdown == (
        "Failed consumer repositories:\n- stranske/learning-management-system"
    )

    issue_one = mod.render_issue_body(
        one_failed,
        failed_jobs_summary="sync (consumer repo updates)",
        trigger_event="workflow_dispatch",
        trigger_ref="main",
        trigger_sha="682fd57a8d48802909d18523d75d53751f658089",
        run_url="https://github.com/stranske/Workflows/actions/runs/48934168206",
        timestamp="2026-12-12 05:05:10 UTC",
    )
    comment_one = mod.render_repeat_comment_body(
        one_failed,
        failed_jobs_summary="sync (consumer repo updates)",
        trigger_event="workflow_dispatch",
        trigger_ref="main",
        trigger_sha="682fd57a8d48802909d18523d75d53751f658089",
        run_url="https://github.com/stranske/Workflows/actions/runs/48934168206",
        timestamp="2026-12-12 05:05:10 UTC",
    )
    for body in (issue_one, comment_one):
        assert "- stranske/learning-management-system" in body
        assert "stranske/Template" not in body
        assert "stranske/Counter_Risk" not in body
        assert "stranske/Orchestrator" not in body
        assert "stranske/Ready" not in body
        assert "stranske/Deliverable-Render" not in body
        assert "Trigger:** `workflow_dispatch` on `main` (682fd57)" in body
        assert "Trigger:** Push to" not in body

    assert "### Common Causes" not in issue_one
    assert "### Prevention" not in issue_one

    stopped_early = mod.describe_sync_failure(
        fetch_jobs=lambda: STOPPED_BEFORE_COPYING_JOBS,
        fetch_log=lambda _job_id: MANIFEST_ERROR_LOG_TAIL,
    )
    assert stopped_early.failed_repositories == ()
    assert stopped_early.any_copy_job_reached is False
    assert stopped_early.affected_repos_markdown == (
        "The run stopped before any repository was reached."
    )

    issue_early = mod.render_issue_body(
        stopped_early,
        failed_jobs_summary="prepare (manifest loading)",
        trigger_event="schedule",
        trigger_ref="main",
        trigger_sha="215923939a592ca8cdc7ce2b8b183f62f1cd5370",
        run_url="https://github.com/stranske/Workflows/actions/runs/52148768860",
        timestamp="2026-12-27 17:58:55 UTC",
    )
    comment_early = mod.render_repeat_comment_body(
        stopped_early,
        failed_jobs_summary="prepare (manifest loading)",
        trigger_event="schedule",
        trigger_ref="main",
        trigger_sha="215923939a592ca8cdc7ce2b8b183f62f1cd5370",
        run_url="https://github.com/stranske/Workflows/actions/runs/52148768860",
        timestamp="2026-12-27 17:58:55 UTC",
    )
    for body in (issue_early, comment_early):
        assert "The run stopped before any repository was reached." in body
        assert "stranske/Orchestrator" not in body
        assert "stranske/Template" not in body
        assert "Trigger:** `schedule` on `main` (2159239)" in body


def test_log_slice_ignores_continue_on_error_nonzero_exit_before_real_failure() -> None:
    """Do not quote an earlier tolerate-failure step when a later step failed the job."""
    # Mirrors maint-68: Reconcile product-edit upstream issues (continue-on-error: true).
    job = {
        "id": 1,
        "name": "sync (consumer repo updates)",
        "conclusion": "failure",
        "steps": [
            {"name": "Reconcile product-edit upstream issues", "conclusion": "success"},
            {"name": "Stage pending upstream issue upserts for cache", "conclusion": "success"},
            {"name": "Fail when sync repositories did not all succeed", "conclusion": "failure"},
        ],
    }
    log = (
        "upstream reconciliation noise\n"
        "##[error]detect_product_edits upstream-issues failed\n"
        "Process completed with exit code 1.\n"
        "staging cache ok\n"
        "Process completed with exit code 0.\n"
        "reading sync report\n"
        "##[error]::Sync failed for these repositories:\n"
        "##[error]::missing sync result: stranske/Example\n"
        "Process completed with exit code 1.\n"
    )
    slice_text = mod.log_text_for_failed_step(log, job)
    assert "missing sync result: stranske/Example" in slice_text
    assert "detect_product_edits upstream-issues failed" not in slice_text

    desc = mod.describe_sync_failure(fetch_jobs=lambda: [job], fetch_log=lambda _job_id: log)
    assert "Fail when sync repositories did not all succeed" in desc.failure_details_markdown
    assert "missing sync result: stranske/Example" in desc.failure_details_markdown
    assert "detect_product_edits upstream-issues failed" not in desc.failure_details_markdown


def test_error_excerpt_matches_named_failed_step_not_later_always_step() -> None:
    """Quote the first failed step's error when a later always() step also fails (Workflows#6896)."""
    jobs = [
        {
            "id": 161320103153,
            "name": "Sync stranske/Orchestrator",
            "conclusion": "failure",
            "steps": [
                {"name": "Clone consumer repo", "conclusion": "failure"},
                {"name": "Upload sync result artifact", "conclusion": "failure"},
            ],
        }
    ]
    desc = mod.describe_sync_failure(
        fetch_jobs=lambda: jobs,
        fetch_log=lambda _job_id: CLONE_RATE_LIMIT_THEN_UPLOAD_503_LOG,
    )
    assert "Clone consumer repo" in desc.failure_details_markdown
    assert (
        "GraphQL: API rate limit already exceeded for user ID 23046322."
        in desc.failure_details_markdown
    )
    assert "HTTP 503" not in desc.failure_details_markdown


def _step(name: str, conclusion: str, started: str, completed: str) -> dict[str, str]:
    return {
        "name": name,
        "conclusion": conclusion,
        "started_at": f"2026-12-27T20:47:{started}Z",
        "completed_at": f"2026-12-27T20:47:{completed}Z",
    }


def _excerpt(steps: list[dict[str, str]], log: str) -> tuple[str, ...]:
    job = {"id": 1, "name": "Sync stranske/Ready", "conclusion": "failure", "steps": steps}
    desc = mod.describe_sync_failure(fetch_jobs=lambda: [job], fetch_log=lambda _job_id: log)
    return desc.failed_jobs[0].error_lines


@pytest.mark.parametrize("timed", [True, False])
def test_excerpt_skips_successful_steps_around_the_failure(timed: bool) -> None:
    """Successful steps print no exit marker, so step positions do not index the log."""
    # Step times from run 52169138827, where three steps share the second 20:47:28.
    steps = [
        _step("Checkout Workflows", "success", "25", "28"),
        _step("Clone consumer repo", "failure", "28", "28"),
        _step("Upload sync result artifact", "success", "28", "29"),
    ]
    if not timed:
        steps = [{"name": s["name"], "conclusion": s["conclusion"]} for s in steps]
    assert _excerpt(steps, RATE_LIMIT_LOG_TAIL.replace("47:24.", "47:28.")) == (
        "GraphQL: API rate limit already exceeded for user ID 23046322.",
    )


def test_excerpt_separates_failures_that_share_a_second() -> None:
    """Tolerated, named, and always() failures in one second keep their own errors."""
    log = """\
2026-12-27T20:47:28.1000000Z ##[group]Run python reconcile.py
2026-12-27T20:47:28.1100000Z ##[endgroup]
2026-12-27T20:47:28.2000000Z ##[error]tolerated reconcile error
2026-12-27T20:47:28.2100000Z ##[error]Process completed with exit code 1.
2026-12-27T20:47:28.3000000Z ##[group]Run gh repo clone
2026-12-27T20:47:28.3100000Z ##[endgroup]
2026-12-27T20:47:28.4000000Z GraphQL: API rate limit already exceeded for user ID 23046322.
2026-12-27T20:47:28.4100000Z ##[error]Process completed with exit code 1.
2026-12-27T20:47:28.5000000Z ##[group]Run actions/upload-artifact@v7
2026-12-27T20:47:28.5100000Z ##[endgroup]
2026-12-27T20:47:28.6000000Z ##[error]Failed to upload artifact: HTTP 503
"""
    steps = [
        _step("Set up job", "success", "28", "28"),
        _step("Reconcile product-edit upstream issues", "success", "28", "28"),
        _step("Clone consumer repo", "failure", "28", "28"),
        _step("Upload sync result artifact", "failure", "28", "28"),
    ]
    assert _excerpt(steps, log) == (
        "GraphQL: API rate limit already exceeded for user ID 23046322.",
    )


def test_excerpt_finds_action_failure_without_exit_marker() -> None:
    """A failed ``uses:`` step logs ``##[error]`` but no exit code (run 52229356814)."""
    log = """\
2026-12-27T20:47:26.0753434Z ##[group]Run ./.github/actions/setup-api-client
2026-12-27T20:47:26.0800000Z ##[endgroup]
2026-12-27T20:47:28.2369736Z ##[group]Run set -euo pipefail
2026-12-27T20:47:28.2400000Z ##[endgroup]
2026-12-27T20:47:28.2798511Z ##[group]Run actions/github-script@v9
2026-12-27T20:47:28.2800000Z ##[endgroup]
2026-12-27T20:47:30.5674807Z ##[error]Unhandled error: HttpError: API rate limit exceeded
2026-12-27T20:47:30.5791000Z ##[group]Run actions/upload-artifact@v7
2026-12-27T20:47:30.5800000Z ##[endgroup]
2026-12-27T20:47:31.1000000Z Error: Failed to upload artifact: HTTP 503
2026-12-27T20:47:31.2000000Z ##[error]Failed to upload artifact: HTTP 503
"""
    steps = [
        _step("Setup promotion health API client", "success", "26", "28"),
        _step("Report sealed plans awaiting promotion", "failure", "28", "30"),
        _step("Upload sync run report", "failure", "30", "31"),
    ]
    assert _excerpt(steps, log) == ("Unhandled error: HttpError: API rate limit exceeded",)


def test_excerpt_reads_failures_outside_an_announced_run_step() -> None:
    """Quote a failed post step, and a step that fails before the runner announces it."""
    log = """\
2026-12-27T20:47:25.0000000Z ##[group]Run actions/checkout@v7
2026-12-27T20:47:25.1000000Z ##[endgroup]
2026-12-27T20:47:28.1000000Z ##[error]The template is not valid.
2026-12-27T20:47:30.0000000Z Post job cleanup.
2026-12-27T20:47:30.1000000Z ##[error]Failed to revoke token
"""
    checkout = _step("Checkout Workflows", "success", "25", "27")
    clone = _step("Clone consumer repo", "failure", "28", "28")
    post = _step("Post Checkout Workflows", "failure", "30", "30")
    assert _excerpt([checkout, clone, post], log) == ("The template is not valid.",)
    assert _excerpt([checkout, post], log) == ("Failed to revoke token",)


@pytest.mark.parametrize(
    ("clone_output", "expected_cause"),
    [
        pytest.param(
            "2026-12-27T20:47:28.6388342Z "
            "GraphQL: API rate limit already exceeded for user ID 23046322.\n"
            "2026-12-27T20:47:28.6422734Z ##[error]Process completed with exit code 1.\n",
            "GraphQL: API rate limit already exceeded for user ID 23046322.",
            id="clone-rate-limit-before-upload",
        ),
        pytest.param("", mod.UNREADABLE_CAUSE_MESSAGE, id="no-clone-error-before-upload"),
    ],
)
def test_alarm_excludes_upload_started_in_unannounced_clones_completion_second(
    clone_output: str, expected_cause: str
) -> None:
    log = (
        "2026-12-27T20:47:25.0000000Z ##[group]Run actions/checkout@v7\n"
        "2026-12-27T20:47:25.1000000Z ##[endgroup]\n"
        f"{clone_output}"
        "2026-12-27T20:47:28.7000000Z ##[group]Run actions/upload-artifact@v7\n"
        "2026-12-27T20:47:28.7100000Z ##[endgroup]\n"
        "2026-12-27T20:47:29.2902266Z ##[error]Failed to upload artifact: HTTP 503\n"
    )
    job = {
        "id": 1,
        "name": "Sync stranske/Ready",
        "conclusion": "failure",
        "steps": [
            _step("Checkout Workflows", "success", "25", "26"),
            _step("Clone consumer repo", "failure", "27", "28"),
            _step("Upload sync result artifact", "failure", "28", "29"),
        ],
    }
    desc = mod.describe_sync_failure(fetch_jobs=lambda: [job], fetch_log=lambda _job_id: log)

    assert "step `Clone consumer repo`" in desc.failure_details_markdown
    assert expected_cause in desc.failure_details_markdown
    assert "HTTP 503" not in desc.failure_details_markdown


def test_excerpt_preserves_composite_inner_step_in_upload_start_second() -> None:
    log = """\
2026-12-27T20:47:26.0000000Z ##[group]Run ./.github/actions/setup-api-client
2026-12-27T20:47:26.1000000Z ##[endgroup]
2026-12-27T20:47:28.1000000Z ##[group]Run actions/github-script@v9
2026-12-27T20:47:28.2000000Z ##[endgroup]
2026-12-27T20:47:28.3000000Z ##[error]Unhandled error: HttpError: API rate limit exceeded
2026-12-27T20:47:28.7000000Z ##[group]Run actions/upload-artifact@v7
2026-12-27T20:47:28.8000000Z ##[endgroup]
2026-12-27T20:47:29.1000000Z ##[error]Failed to upload artifact: HTTP 503
"""
    steps = [
        _step("Setup promotion health API client", "failure", "26", "28"),
        _step("Upload sync run report", "failure", "28", "29"),
    ]
    assert _excerpt(steps, log) == ("Unhandled error: HttpError: API rate limit exceeded",)


def test_unattributable_failure_is_unreadable_not_another_steps_error() -> None:
    """Report an unreadable cause when the log does not show the named step's error."""
    untimed = [
        {"name": "Checkout", "conclusion": "success"},
        {"name": "Reconcile", "conclusion": "success"},
        {"name": "Clone consumer repo", "conclusion": "failure"},
    ]
    assert _excerpt(untimed, CLONE_RATE_LIMIT_THEN_UPLOAD_503_LOG) == ()

    truncated = [_step("Clone consumer repo", "failure", "10", "12")]
    assert _excerpt(truncated, CLONE_RATE_LIMIT_THEN_UPLOAD_503_LOG) == ()


def test_maint68_upload_artifact_always_is_intentional_not_alarm_defect() -> None:
    """Upload sync result artifact runs under always() by design; excerpt scoping is the fix."""
    doc = yaml.safe_load(MAINT_68_PATH.read_text(encoding="utf-8"))
    upload_steps = [
        step
        for job in doc.get("jobs", {}).values()
        for step in job.get("steps", [])
        if step.get("name") == "Upload sync result artifact"
    ]
    assert upload_steps, "expected Upload sync result artifact step in maint-68"
    assert all(step.get("if") == "always()" for step in upload_steps)


def test_error_line_names_the_cause() -> None:
    """Extract the cause and up to two following lines across rate-limit, manifest, and 422 logs."""
    # 1. Exhausted rate limit (run 52169138827 / alarm #6400)
    rate_limit_excerpt = mod.extract_error_excerpt(RATE_LIMIT_LOG_TAIL)
    assert rate_limit_excerpt == ["GraphQL: API rate limit already exceeded for user ID 23046322."]
    assert all("Process completed with exit code" not in line for line in rate_limit_excerpt)

    rate_limit_desc = mod.describe_sync_failure(
        fetch_jobs=lambda: [
            {
                "id": 161320103153,
                "name": "Sync stranske/Orchestrator",
                "conclusion": "failure",
                "steps": [{"name": "Clone consumer repo", "conclusion": "failure"}],
            }
        ],
        fetch_log=lambda _job_id: RATE_LIMIT_LOG_TAIL,
    )
    assert "Sync stranske/Orchestrator" in rate_limit_desc.failure_details_markdown
    assert "Clone consumer repo" in rate_limit_desc.failure_details_markdown
    assert (
        "GraphQL: API rate limit already exceeded for user ID 23046322."
        in rate_limit_desc.failure_details_markdown
    )
    assert "Process completed with exit code" not in rate_limit_desc.failure_details_markdown

    # 2. Manifest error with details on subsequent lines (run 52148768860)
    manifest_excerpt = mod.extract_error_excerpt(MANIFEST_ERROR_LOG_TAIL)
    assert manifest_excerpt == [
        "2 manifest validation error(s):",
        "  - section 'prompts', entry 6: source '.github/codex/prompts/user_review.md' is not deliverable; searched .github/codex/prompts/user_review.md",
        "  - target '.github/workflows/agents-user-review.yml' requires unknown manifest target '.github/codex/prompts/user_review.md'",
    ]
    assert all("Process completed with exit code" not in line for line in manifest_excerpt)

    manifest_desc = mod.describe_sync_failure(
        fetch_jobs=lambda: STOPPED_BEFORE_COPYING_JOBS,
        fetch_log=lambda _job_id: MANIFEST_ERROR_LOG_TAIL,
    )
    assert "Prepare sync from manifest" in manifest_desc.failure_details_markdown
    assert "Compile typed consumer sync plan" in manifest_desc.failure_details_markdown
    assert "2 manifest validation error(s):" in manifest_desc.failure_details_markdown
    assert (
        "source '.github/codex/prompts/user_review.md' is not deliverable"
        in manifest_desc.failure_details_markdown
    )
    assert (
        "requires unknown manifest target '.github/codex/prompts/user_review.md'"
        in manifest_desc.failure_details_markdown
    )
    assert "Process completed with exit code" not in manifest_desc.failure_details_markdown

    # 3. API 422 response (run 48934168206) — caps following lines at 2 and omits exit code
    api_422_excerpt = mod.extract_error_excerpt(API_422_LOG_TAIL)
    assert len(api_422_excerpt) == 3
    assert api_422_excerpt[0] == (
        "Error: GitHub API POST /repos/stranske/learning-management-system/git/trees "
        "failed (422): tree.sha 53d06b92a93de2c35551f6e16c9a2256d089cd99 is not a valid blob"
    )
    assert "create_signed_sync_commit.js:120:19" in api_422_excerpt[1]
    assert "processTicksAndRejections" in api_422_excerpt[2]
    assert all("Process completed with exit code" not in line for line in api_422_excerpt)

    # Also verify gh CLI HTTP 422 response followed by JSON body
    gh_422_log = (
        "2026-12-12T05:05:00.0000000Z gh: Validation Failed (HTTP 422)\n"
        '2026-12-12T05:05:00.0010000Z {"message":"Validation Failed","errors":[{"message":"A pull request already exists"}]}\n'
        "2026-12-12T05:05:00.0020000Z ##[error]Process completed with exit code 1.\n"
    )
    gh_422_excerpt = mod.extract_error_excerpt(gh_422_log)
    assert gh_422_excerpt == [
        "gh: Validation Failed (HTTP 422)",
        '{"message":"Validation Failed","errors":[{"message":"A pull request already exists"}]}',
    ]


def test_alarm_opens_when_the_log_is_unreadable(tmp_path: Path) -> None:
    """Write 'The cause could not be read' and still open/comment on the alarm on API failure."""

    def _rate_limited(_job_id: int | None = None) -> str:
        raise urllib.error.HTTPError(
            url="https://api.github.com/repos/stranske/Workflows/actions/jobs/1/logs",
            code=403,
            msg="API rate limit exceeded",
            hdrs=email.message.Message(),
            fp=None,
        )

    # 1. Job log unreadable while jobs list succeeded
    issue_file = tmp_path / "issue-log-unreadable.md"
    comment_file = tmp_path / "comment-log-unreadable.md"
    rc = mod.main(
        [
            "--failed-jobs",
            "sync (consumer repo updates)",
            "--trigger-event",
            "schedule",
            "--trigger-ref",
            "main",
            "--trigger-sha",
            "95339b7e10000000000000000000000000000000",
            "--run-url",
            "https://github.com/stranske/Workflows/actions/runs/52169138827",
            "--timestamp",
            "2026-12-27 20:48:02 UTC",
            "--issue-body-file",
            str(issue_file),
            "--comment-body-file",
            str(comment_file),
        ],
        fetch_jobs=lambda: [
            {
                "id": 161320103153,
                "name": "Sync stranske/Orchestrator",
                "conclusion": "failure",
                "steps": [{"name": "Clone consumer repo", "conclusion": "failure"}],
            }
        ],
        fetch_log=_rate_limited,
    )
    assert rc == 0
    issue_text = issue_file.read_text(encoding="utf-8")
    comment_text = comment_file.read_text(encoding="utf-8")
    for text in (issue_text, comment_text):
        assert "The cause could not be read" in text
        assert "Sync stranske/Orchestrator" in text
        assert "Clone consumer repo" in text
        assert "- stranske/Orchestrator" in text

    # 2. Jobs endpoint itself unreadable
    jobs_issue_file = tmp_path / "issue-jobs-unreadable.md"
    jobs_comment_file = tmp_path / "comment-jobs-unreadable.md"
    rc_jobs = mod.main(
        [
            "--failed-jobs",
            "sync (consumer repo updates)",
            "--trigger-event",
            "workflow_dispatch",
            "--trigger-ref",
            "main",
            "--trigger-sha",
            "95339b7e10000000000000000000000000000000",
            "--run-url",
            "https://github.com/stranske/Workflows/actions/runs/52169138827",
            "--timestamp",
            "2026-12-27 20:48:02 UTC",
            "--issue-body-file",
            str(jobs_issue_file),
            "--comment-body-file",
            str(jobs_comment_file),
        ],
        fetch_jobs=lambda: _rate_limited(),  # type: ignore[arg-type,return-value]
        fetch_log=_rate_limited,
    )
    assert rc_jobs == 0
    assert "The cause could not be read" in jobs_issue_file.read_text(encoding="utf-8")
    assert "The cause could not be read" in jobs_comment_file.read_text(encoding="utf-8")

    # 3. End-to-end execution of Maint 68's `Create or update failure issue` step
    #    against a local HTTP server returning 403 proves the alarm still opens.
    bash = shutil.which("bash")
    if bash is None:  # pragma: no cover - host dependent
        pytest.skip("bash is required")

    class _RateLimitHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b'{"message":"API rate limit exceeded"}')

        def log_message(self, format: str, *args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RateLimitHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api_url = f"http://127.0.0.1:{server.server_port}"
        doc = yaml.safe_load(MAINT_68_PATH.read_text(encoding="utf-8"))
        notify_job = doc["jobs"]["notify-failure"]
        assert notify_job["permissions"]["actions"] == "read"
        step = next(
            s for s in notify_job["steps"] if s.get("name") == "Create or update failure issue"
        )

        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        gh_log = tmp_path / "gh-calls.log"
        captured_body = tmp_path / "captured-body.md"
        fake_gh = bin_dir / "gh"
        fake_gh.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$*" >> "{gh_log}"\n'
            'while [ "$#" -gt 0 ]; do\n'
            '  if [ "$1" = "--body-file" ]; then\n'
            f'    cp "$2" "{captured_body}"\n'
            "    shift 2\n"
            "  else\n"
            "    shift\n"
            "  fi\n"
            "done\n",
            encoding="utf-8",
        )
        fake_gh.chmod(0o755)

        runner_temp = tmp_path / "runner-temp"
        runner_temp.mkdir()
        base_env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(runner_temp),
            "GITHUB_API_URL": api_url,
            "GITHUB_REPOSITORY": "stranske/Workflows",
            "GITHUB_RUN_ID": "52169138827",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_TOKEN": "stub-token",
            "GH_TOKEN": "stub-token",
            "EXISTING_ISSUE": "",
            "FAILED_JOBS": "sync (consumer repo updates)",
            "RUN_URL": "https://github.com/stranske/Workflows/actions/runs/52169138827",
            "TRIGGER_EVENT": "schedule",
            "TRIGGER_REF": "main",
            "TRIGGER_SHA": "95339b7e10000000000000000000000000000000",
        }
        proc = subprocess.run(
            [bash, "-euo", "pipefail", "-c", step["run"]],
            cwd=REPO_ROOT,
            env=base_env,
            text=True,
            capture_output=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        gh_calls = gh_log.read_text(encoding="utf-8").splitlines()
        assert len(gh_calls) == 1
        assert gh_calls[0].startswith(
            "issue create --title 🚨 Consumer Repo Sync Failed - Action Required"
        )
        assert "--label sync-failure,automated,bug" in gh_calls[0]
        opened_body = captured_body.read_text(encoding="utf-8")
        assert "The cause could not be read" in opened_body
        assert "Trigger:** `schedule` on `main` (95339b7)" in opened_body
        assert "### Common Causes" not in opened_body
        assert "### Prevention" not in opened_body

        # Also exercise the existing-issue repeat comment path.
        proc_comment = subprocess.run(
            [bash, "-euo", "pipefail", "-c", step["run"]],
            cwd=REPO_ROOT,
            env={**base_env, "EXISTING_ISSUE": "6400"},
            text=True,
            capture_output=True,
            check=False,
        )
        assert proc_comment.returncode == 0, proc_comment.stderr
        gh_calls = gh_log.read_text(encoding="utf-8").splitlines()
        assert len(gh_calls) == 2
        assert gh_calls[1].startswith("issue comment 6400 --body-file ")
        comment_body = captured_body.read_text(encoding="utf-8")
        assert "### 🔄 Sync failed again" in comment_body
        assert "The cause could not be read" in comment_body
    finally:
        server.shutdown()
        server.server_close()


def test_caps_reported_failed_jobs_at_four() -> None:
    """Report detailed logs for at most four failed jobs while listing every failed repo."""
    repos = [
        "stranske/Repo-One",
        "stranske/Repo-Two",
        "stranske/Repo-Three",
        "stranske/Repo-Four",
        "stranske/Repo-Five",
    ]
    jobs = [
        {
            "id": 100 + idx,
            "name": f"Sync {repo}",
            "conclusion": "failure",
            "steps": [{"name": "Create sync PR", "conclusion": "failure"}],
        }
        for idx, repo in enumerate(repos, start=1)
    ]
    fetched_ids: list[int] = []

    def _fetch_log(job_id: int) -> str:
        fetched_ids.append(job_id)
        return f"2026-12-27T00:00:00Z Error: failure in job {job_id}\n"

    desc = mod.describe_sync_failure(fetch_jobs=lambda: jobs, fetch_log=_fetch_log)
    assert len(desc.failed_jobs) == 4
    assert fetched_ids == [101, 102, 103, 104]
    assert desc.failed_repositories == tuple(repos)
    assert "...and 1 more failed job(s)." in desc.failure_details_markdown
    for repo in repos:
        assert f"- {repo}" in desc.affected_repos_markdown


def test_cross_host_redirect_strips_authorization() -> None:
    """Redirects from api.github.com to Azure Blob storage must drop Authorization."""
    handler = mod._NoCrossHostAuthRedirectHandler()
    req = urllib.request.Request(
        "https://api.github.com/repos/stranske/Workflows/actions/jobs/1/logs",
        headers={"Authorization": "Bearer secret-token", "Accept": "application/vnd.github+json"},
    )
    cross_host = handler.redirect_request(
        req,
        None,
        302,
        "Found",
        email.message.Message(),
        "https://pipelines.actions.githubusercontent.com/logs/1?sig=abc",
    )
    assert cross_host is not None
    assert "Authorization" not in cross_host.headers
    assert "Authorization" not in cross_host.unredirected_hdrs

    same_host = handler.redirect_request(
        req,
        None,
        302,
        "Found",
        email.message.Message(),
        "https://api.github.com/repos/stranske/Workflows/actions/jobs/1/logs?v=2",
    )
    assert same_host is not None
    assert same_host.get_header("Authorization") == "Bearer secret-token"

    with pytest.raises(urllib.error.URLError, match="disallowed scheme"):
        handler.redirect_request(
            req,
            None,
            302,
            "Found",
            email.message.Message(),
            "file:///etc/passwd",
        )


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.invalid",
        "http://example.invalid",
        "https://example.invalid/api?query=1",
    ],
)
def test_rejects_disallowed_api_url_schemes(bad_url: str) -> None:
    """Reject file:// and non-loopback http:// URLs before any network request."""
    with pytest.raises(ValueError):
        mod.fetch_attempt_jobs("stranske/Workflows", 1, 1, "tok", api_url=bad_url)
    with pytest.raises(ValueError):
        mod.fetch_job_log("stranske/Workflows", 1, "tok", api_url=bad_url)


@pytest.mark.parametrize("use_stdlib_fallback", [False, True])
def test_fetch_jobs_and_log_support_api_client_and_stdlib_fallback(
    monkeypatch: pytest.MonkeyPatch,
    use_stdlib_fallback: bool,
) -> None:
    """Both the shared api_client transport and stdlib HTTP opener fetch jobs and logs."""

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith("/repos/stranske/Workflows/actions/runs/42/attempts/1/jobs"):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    b'{"total_count":1,"jobs":[{"id":99,"name":"Sync stranske/Orchestrator","conclusion":"failure"}]}'
                )
            elif self.path == "/repos/stranske/Workflows/actions/jobs/99/logs":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"2026-12-27T00:00:00Z Error: synthetic failure\n")
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    if use_stdlib_fallback:
        monkeypatch.setattr(mod.api_client, "requests", None)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        api_url = f"http://127.0.0.1:{server.server_port}"
        jobs = mod.fetch_attempt_jobs("stranske/Workflows", 42, 1, "tok", api_url=api_url)
        assert len(jobs) == 1
        assert jobs[0]["id"] == 99
        log_text = mod.fetch_job_log("stranske/Workflows", 99, "tok", api_url=api_url)
        assert "Error: synthetic failure" in log_text
    finally:
        server.shutdown()
        server.server_close()
