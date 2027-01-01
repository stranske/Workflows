import json
from unittest.mock import Mock, call

import pytest
from scripts.check_checks_reported import Evidence, UnknownEvidence
from scripts.keepalive import runner_workflow_evidence as proof

RUN_ID = 52069685690
ENDPOINT = f"repos/{proof.REPO}/actions/runs/{RUN_ID}"
STARTED = "2026-12-27T06:36:58Z"
HEAD = "a" * 40
REUSABLE = "b" * 40
PUSHED = "d" * 40
SEARCH_QUERY = "created=%3E2026-12-27T05%3A20%3A22Z&status=completed&per_page=100"
KEEPALIVE_RUNS = (
    f"repos/{proof.REPO}/actions/workflows/agents-keepalive-loop.yml/runs?{SEARCH_QUERY}"
)
AUTOFIX_RUNS = f"repos/{proof.REPO}/actions/workflows/agents-autofix-loop.yml/runs?{SEARCH_QUERY}"


def commit_push_log(
    runtime_lines: list[str] | None = None,
    *,
    pushed_sha: str | None = PUSHED,
    extra_header_lines: list[str] | None = None,
    before_step_lines: list[str] | None = None,
) -> str:
    """Build a realistic GitHub Actions job log for the Commit and push changes step."""
    lines = list(before_step_lines or [])
    lines.extend(
        [
            "2026-12-27T06:39:40.4690660Z ##[group]Run set -euo pipefail",
            '2026-12-27T06:39:40.4713389Z   echo "No uncommitted changes and no unpushed commits."',
            '2026-12-27T06:39:40.4724921Z   echo "::notice::No non-artifact changes to commit after filtering."',
            "2026-12-27T06:39:40.4758928Z python3 .workflows-lib/scripts/push_agent_changes.py push \\",
            '2026-12-27T06:39:40.4759243Z   --remote "$REMOTE_URL" --branch "$target_branch" \\',
            *(extra_header_lines or []),
            "2026-12-27T06:39:40.4790963Z shell: /usr/bin/bash -e {0}",
            "2026-12-27T06:39:40.4791286Z env:",
            "2026-12-27T06:39:40.4803609Z   REFUSED_PATCH: /home/runner/work/_temp/refused-workflow-files.patch",
            "2026-12-27T06:39:40.4805437Z   PUSH_ALLOWED: true",
            "2026-12-27T06:39:40.4806247Z ##[endgroup]",
        ]
    )
    if runtime_lines is not None:
        lines.extend(runtime_lines)
    elif pushed_sha is not None:
        lines.extend(
            [
                "2026-12-27T06:39:41.9834470Z To https://github.com/stranske/Workflows.git",
                f"2026-12-27T06:39:41.9835100Z    27421792f..{pushed_sha[:9]}  HEAD -> cursor/issue-6258",
                f"2026-12-27T06:39:41.9854987Z ##[notice]Push succeeded (SHA: {pushed_sha})",
            ]
        )
    lines.append("2026-12-27T06:39:42.0000040Z ##[group]Run actions/upload-artifact@v7")
    lines.append("2026-12-27T06:39:42.0016969Z ##[endgroup]")
    return "\n".join(lines) + "\n"


class StubEvidence(Evidence):
    """Evidence test double that supplies job logs without shelling out to gh."""

    def __init__(self, transport, job_logs=None):
        super().__init__(transport)
        self._job_logs = job_logs
        self.logged_jobs = []

    def job_log(self, repo: str, job_id: int) -> str:
        self.logged_jobs.append((repo, job_id))
        if self._job_logs is None:
            return commit_push_log()
        if callable(self._job_logs):
            return self._job_logs(repo, job_id)
        entry = self._job_logs[job_id]
        if isinstance(entry, BaseException):
            raise entry
        return entry


def candidate(agent="cursor", parent=proof.KEEPALIVE):
    name = agent.capitalize()
    run = {
        "id": RUN_ID,
        "path": f"{parent}@main",
        "head_sha": HEAD,
        "created_at": STARTED,
        "run_attempt": 1,
        "referenced_workflows": [
            {
                "path": f"{proof.REPO}/.github/workflows/reusable-{agent}-run.yml@main",
                "sha": REUSABLE,
            }
        ],
    }
    job = {
        "id": 42,
        "run_id": RUN_ID,
        "run_attempt": 1,
        "head_sha": HEAD,
        "name": (
            f"Keepalive next task ({name}) / {name} (keepalive)"
            if parent == proof.KEEPALIVE
            else f"Run {name} autofix / {name} (autofix)"
        ),
        "created_at": STARTED,
        "started_at": STARTED,
        "conclusion": "success",
        "steps": [
            {"name": "Checkout Workflows run-base action", "conclusion": "success"},
            {"name": f"Run {name}", "conclusion": "success"},
            {"name": proof.PUSH_STEP_NAME, "conclusion": "success"},
        ],
    }
    return run, job


def evidence_for(run, job, *, log=None):
    job_logs = None if log is None else {job["id"]: log}
    return StubEvidence(
        {ENDPOINT: [run], f"{ENDPOINT}/jobs": [{"jobs": [job], "total_count": 1}]}.__getitem__,
        job_logs=job_logs,
    )


@pytest.mark.parametrize(
    ("agent", "parent"),
    [("cursor", proof.KEEPALIVE), ("gemini", proof.KEEPALIVE), ("muse", proof.AUTOFIX)],
)
def test_reports_successful_job_and_both_commit_shas(monkeypatch, agent, parent):
    run, job = candidate(agent, parent)
    ancestry = Mock()
    monkeypatch.setattr(proof, "_verify_ancestry", ancestry)
    evidence = evidence_for(run, job)

    result = proof.verify_run(evidence, agent, RUN_ID)

    assert result == {
        "run_url": f"https://github.com/{proof.REPO}/actions/runs/{RUN_ID}",
        "created_at": STARTED,
        "head_sha": HEAD,
        "pushed_commit_sha": PUSHED,
        "run_attempt": 1,
        "job_id": 42,
        "job_name": job["name"],
        "job_conclusion": "success",
        "job_created_at": STARTED,
        "job_started_at": STARTED,
        "reusable_workflow": run["referenced_workflows"][0]["path"],
        "reusable_sha": REUSABLE,
    }
    assert ancestry.call_args_list == [
        call(HEAD, "parent commit"),
        call(REUSABLE, "reusable workflow commit"),
    ]
    assert evidence.logged_jobs == [(proof.REPO, 42)]


@pytest.mark.parametrize(
    ("run_changes", "job_changes", "message"),
    [
        ({"created_at": "2026-12-27T05:20:22Z"}, {}, "created after the merge"),
        ({"created_at": "2026-12-27T06:36:58"}, {}, "created after the merge"),
        ({"referenced_workflows": []}, {}, "resolved SHA"),
        ({}, {"name": "Keepalive next task (Cursor)"}, "successful Cursor runner"),
        ({}, {"conclusion": "skipped"}, "successful Cursor runner"),
        ({}, {"run_attempt": 2}, "match the post-merge parent run"),
        ({}, {"head_sha": REUSABLE}, "match the post-merge parent run"),
        ({}, {"started_at": "2026-12-27T05:20:22Z"}, "match the post-merge parent run"),
        ({}, {"started_at": "2026-12-27T06:36:58"}, "match the post-merge parent run"),
        ({}, {"created_at": None}, "job creation time"),
        ({}, {"steps": []}, "provider step must both succeed"),
        (
            {},
            {
                "steps": [
                    {"name": "Checkout Workflows run-base action", "conclusion": "success"},
                    {"name": "Run Cursor", "conclusion": "success"},
                    {"name": proof.PUSH_STEP_NAME, "conclusion": "skipped"},
                ]
            },
            "commit and push step must succeed",
        ),
    ],
)
def test_rejects_incomplete_or_mismatched_hosted_evidence(
    monkeypatch, run_changes, job_changes, message
):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    run.update(run_changes)
    job.update(job_changes)
    with pytest.raises(proof.IneligibleRun, match=message):
        proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)


def test_reports_cursor_job_creation_time(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    job["created_at"] = "2026-12-27T06:37:00Z"
    job["started_at"] = "2026-12-27T06:38:00Z"

    result = proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)

    assert result["job_created_at"] == job["created_at"]
    assert result["created_at"] == run["created_at"]


def test_rejects_missing_job_creation_time(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    del job["created_at"]

    with pytest.raises(proof.IneligibleRun, match="job creation time"):
        proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)


@pytest.mark.parametrize(
    "created_at",
    [
        "2026-12-27T05:20:22Z",
        "2026-12-27T06:36:57Z",
        "2026-12-27T06:36:59Z",
        "2026-12-27T06:36:58",
        "invalid",
    ],
)
def test_rejects_cursor_job_with_inconsistent_creation_time(monkeypatch, created_at):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    job["created_at"] = created_at

    with pytest.raises(proof.IneligibleRun, match="job creation time"):
        proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)


def test_accepts_offset_aware_timestamps_as_control(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    offset_ts = "2026-12-27T01:36:58-05:00"
    run["created_at"] = offset_ts
    job["created_at"] = offset_ts
    job["started_at"] = offset_ts

    result = proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)

    assert result["created_at"] == offset_ts
    assert result["job_created_at"] == offset_ts
    assert result["job_started_at"] == offset_ts


def test_rejects_cursor_job_started_before_its_parent_run(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    job["started_at"] = "2026-12-27T06:36:57Z"

    with pytest.raises(proof.IneligibleRun, match="match the post-merge parent run"):
        proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)


def test_accepts_real_format_cursor_push_receipt(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    real_sha = "1878fc462519f3121f44a1070cf5b0ad0cbce76b"
    real_log = commit_push_log(
        runtime_lines=[
            "2026-12-27T06:39:40.5616623Z ##[notice]No non-artifact changes to commit after filtering.",
            "2026-12-27T06:39:40.7157661Z ##[notice]Found 1 unpushed commit(s) from Cursor — pushing them.",
            "2026-12-27T06:39:40.7215070Z Rebasing unpushed commits onto cursor/issue-6258 before push.",
            "2026-12-27T06:39:40.7274504Z Current branch cursor/issue-6258 is up to date.",
            "2026-12-27T06:39:41.9834470Z To https://github.com/stranske/Workflows.git",
            "2026-12-27T06:39:41.9835100Z    27421792f..1878fc462  HEAD -> cursor/issue-6258",
            f"2026-12-27T06:39:41.9854987Z ##[notice]Push succeeded (SHA: {real_sha})",
        ]
    )

    result = proof.verify_run(evidence_for(run, job, log=real_log), "cursor", RUN_ID)

    assert result["pushed_commit_sha"] == real_sha


@pytest.mark.parametrize(
    "no_op_line",
    [
        "2026-12-27T07:23:33.7107760Z ##[notice]No non-artifact changes to commit after filtering.",
        "2026-12-27T07:23:33.7107760Z No uncommitted changes and no unpushed commits.",
        "2026-12-27T07:23:33.7107760Z Only agent bootstrap files changed - skipping commit to reduce noise.",
        "2026-12-27T07:23:33.7107760Z ##[notice]Only refused workflow files changed; nothing else to push.",
    ],
)
def test_rejects_successful_no_op_round(monkeypatch, no_op_line):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate("gemini")
    no_op_log = commit_push_log(runtime_lines=[no_op_line])

    with pytest.raises(proof.IneligibleRun, match="without pushing a commit"):
        proof.verify_run(evidence_for(run, job, log=no_op_log), "gemini", RUN_ID)


def test_does_not_accept_echoed_script_text_as_push_receipt(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    echoed_log = commit_push_log(
        runtime_lines=[],
        extra_header_lines=[
            f"2026-12-27T06:39:40.4760000Z ##[notice]Push succeeded (SHA: {PUSHED})",
        ],
    )

    with pytest.raises(UnknownEvidence, match="Push receipt unavailable") as exc_info:
        proof.verify_run(evidence_for(run, job, log=echoed_log), "cursor", RUN_ID)

    assert type(exc_info.value) is UnknownEvidence


def test_does_not_accept_earlier_step_or_step_success_alone_as_push_receipt(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    spoofed_log = commit_push_log(
        before_step_lines=[
            "2026-12-27T06:38:00.0000000Z ##[group]Run cursor-agent",
            "2026-12-27T06:38:00.0001000Z ##[endgroup]",
            f"2026-12-27T06:38:10.0000000Z ##[notice]Push succeeded (SHA: {PUSHED})",
        ],
        runtime_lines=[],
    )

    with pytest.raises(UnknownEvidence, match="Push receipt unavailable") as exc_info:
        proof.verify_run(evidence_for(run, job, log=spoofed_log), "cursor", RUN_ID)

    assert type(exc_info.value) is UnknownEvidence


def test_rejects_input_head_sha_as_push_receipt(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()

    with pytest.raises(proof.IneligibleRun, match="must differ from the parent run head SHA"):
        proof.verify_run(
            evidence_for(run, job, log=commit_push_log(pushed_sha=HEAD)), "cursor", RUN_ID
        )


def test_reports_unavailable_push_receipt_log_as_unknown_evidence(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    evidence = evidence_for(
        run,
        job,
        log=UnknownEvidence(f"repos/{proof.REPO}/actions/jobs/42/logs: producer log unavailable"),
    )

    with pytest.raises(UnknownEvidence, match="producer log unavailable") as exc_info:
        proof.verify_run(evidence, "cursor", RUN_ID)

    assert type(exc_info.value) is UnknownEvidence


def test_reports_missing_commit_step_in_log_as_unknown_evidence(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()

    with pytest.raises(
        UnknownEvidence, match="Commit and push step receipt is unavailable"
    ) as exc_info:
        proof.verify_run(
            evidence_for(run, job, log="2026-12-27T06:39:40Z unrelated output\n"),
            "cursor",
            RUN_ID,
        )

    assert type(exc_info.value) is UnknownEvidence


def test_rejects_a_retry_during_job_lookup_without_job_attempt():
    run, job = candidate()
    del job["run_attempt"]
    transport = Mock(side_effect=[[run], [{"jobs": [job]}], [{**run, "run_attempt": 3}]])

    with pytest.raises(UnknownEvidence, match="retried while reading its jobs") as exc_info:
        proof.verify_run(StubEvidence(transport), "cursor", RUN_ID)

    assert type(exc_info.value) is UnknownEvidence


def test_rejects_reusable_revision_that_predates_the_merge(monkeypatch):
    run, job = candidate()
    git = Mock(side_effect=[Mock(returncode=0), Mock(returncode=1)])
    monkeypatch.setattr(proof.subprocess, "run", git)

    with pytest.raises(proof.IneligibleRun, match="reusable workflow commit .* does not descend"):
        proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)


@pytest.mark.parametrize("job_lookup", ["skipped", "unavailable"])
def test_finds_cursor_keepalive_round_after_unusable_candidate(monkeypatch, job_lookup):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    earlier_id = RUN_ID + 1
    earlier_run = {**run, "id": earlier_id}
    earlier_job = {**job, "id": 41, "run_id": earlier_id, "conclusion": "skipped"}
    earlier_endpoint = f"repos/{proof.REPO}/actions/runs/{earlier_id}"
    other_run = {"id": RUN_ID + 2, "referenced_workflows": []}
    pages = {
        KEEPALIVE_RUNS: [
            {"workflow_runs": [other_run, earlier_run], "total_count": 3},
            {"workflow_runs": [run], "total_count": 3},
        ],
        earlier_endpoint: [earlier_run],
        f"{earlier_endpoint}/jobs": [{"jobs": [earlier_job]}],
        ENDPOINT: [run],
        f"{ENDPOINT}/jobs": [{"jobs": [job]}],
    }

    def get_pages(endpoint):
        if job_lookup == "unavailable" and endpoint == f"{earlier_endpoint}/jobs":
            raise OSError("API unavailable")
        return pages[endpoint]

    transport = Mock(side_effect=get_pages)

    result = proof.find_run(StubEvidence(transport), "cursor")

    assert result["run_url"] == f"https://github.com/{proof.REPO}/actions/runs/{RUN_ID}"
    assert result["job_conclusion"] == "success"
    assert result["pushed_commit_sha"] == PUSHED
    assert transport.call_args_list == [
        call(KEEPALIVE_RUNS),
        call(earlier_endpoint),
        call(f"{earlier_endpoint}/jobs"),
        call(ENDPOINT),
        call(f"{ENDPOINT}/jobs"),
    ]


def test_finds_muse_autofix_when_keepalive_has_no_candidates(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate("muse", proof.AUTOFIX)
    evidence = StubEvidence(
        {
            KEEPALIVE_RUNS: [{"workflow_runs": []}],
            AUTOFIX_RUNS: [{"workflow_runs": [{"id": RUN_ID}]}],
            ENDPOINT: [run],
            f"{ENDPOINT}/jobs": [{"jobs": [job]}],
        }.__getitem__
    )

    assert proof.find_run(evidence, "muse")["job_name"] == job["name"]


def test_cursor_search_skips_parent_runs_already_counted_for_other_agents(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    reused_id = RUN_ID + 1
    reused_endpoint = f"repos/{proof.REPO}/actions/runs/{reused_id}"
    reused_run = {**run, "id": reused_id}
    reused_job = {**job, "id": 43, "run_id": reused_id}
    transport = Mock(
        side_effect={
            KEEPALIVE_RUNS: [{"workflow_runs": [reused_run, run]}],
            reused_endpoint: [reused_run],
            f"{reused_endpoint}/jobs": [{"jobs": [reused_job]}],
            ENDPOINT: [run],
            f"{ENDPOINT}/jobs": [{"jobs": [job]}],
        }.__getitem__
    )

    result = proof.find_run(StubEvidence(transport), "cursor", exclude_run_ids={reused_id})

    assert result["run_url"] == f"https://github.com/{proof.REPO}/actions/runs/{RUN_ID}"
    assert transport.call_args_list == [
        call(KEEPALIVE_RUNS),
        call(ENDPOINT),
        call(f"{ENDPOINT}/jobs"),
    ]


def test_finds_cursor_autofix_when_keepalive_listing_is_unavailable(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate("cursor", proof.AUTOFIX)
    transport = Mock(
        side_effect=[
            OSError("keepalive listing unavailable"),
            [{"workflow_runs": [{"id": RUN_ID}]}],
            [run],
            [{"jobs": [job]}],
        ]
    )

    assert proof.find_run(StubEvidence(transport), "cursor")["job_name"] == job["name"]


@pytest.mark.parametrize("autofix_response", [[{"workflow_runs": []}], OSError("autofix failed")])
def test_reports_incomplete_cursor_search_after_trying_both_listings(autofix_response):
    transport = Mock(side_effect=[OSError("keepalive listing unavailable"), autofix_response])

    with pytest.raises(UnknownEvidence, match="Search incomplete for Cursor") as error:
        proof.find_run(StubEvidence(transport), "cursor")

    assert f"{KEEPALIVE_RUNS}: keepalive listing unavailable" in str(error.value)
    if isinstance(autofix_response, OSError):
        assert f"{AUTOFIX_RUNS}: autofix failed" in str(error.value)
    assert transport.call_args_list == [call(KEEPALIVE_RUNS), call(AUTOFIX_RUNS)]


@pytest.mark.parametrize("retry_references_cursor", [True, False])
def test_finds_cursor_success_in_an_earlier_attempt_after_a_skipped_retry(
    monkeypatch, retry_references_cursor
):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    del job["run_attempt"]
    retry = {
        **run,
        "run_attempt": 2,
        "referenced_workflows": run["referenced_workflows"] if retry_references_cursor else [],
    }
    skipped_job = {**job, "id": 43, "run_attempt": 2, "conclusion": "skipped"}
    previous_endpoint = f"{ENDPOINT}/attempts/1"
    transport = Mock(
        side_effect={
            KEEPALIVE_RUNS: [{"workflow_runs": [retry]}],
            AUTOFIX_RUNS: [{"workflow_runs": []}],
            ENDPOINT: [retry],
            f"{ENDPOINT}/jobs": [{"jobs": [skipped_job]}],
            previous_endpoint: [run],
            f"{previous_endpoint}/jobs": [{"jobs": [job]}],
        }.__getitem__
    )

    result = proof.find_run(StubEvidence(transport), "cursor")

    assert result["run_url"] == f"https://github.com/{proof.REPO}/actions/runs/{RUN_ID}"
    assert result["run_attempt"] == 1
    assert result["job_conclusion"] == "success"
    assert transport.call_args_list[-2:] == [
        call(previous_endpoint),
        call(f"{previous_endpoint}/jobs"),
    ]


def test_finds_cursor_success_in_an_earlier_attempt_when_retry_revision_is_unavailable(
    monkeypatch,
):
    run, job = candidate()
    retry_sha = "c" * 40
    retry = {
        **run,
        "run_attempt": 2,
        "referenced_workflows": [{**run["referenced_workflows"][0], "sha": retry_sha}],
    }
    retry_job = {**job, "id": 43, "run_attempt": 2}
    previous_endpoint = f"{ENDPOINT}/attempts/1"
    evidence = StubEvidence(
        {
            ENDPOINT: [retry],
            f"{ENDPOINT}/jobs": [{"jobs": [retry_job]}],
            previous_endpoint: [run],
            f"{previous_endpoint}/jobs": [{"jobs": [job]}],
        }.__getitem__
    )

    def merge_base(args, **kwargs):
        return Mock(returncode=128 if args[-1] == retry_sha else 0)

    monkeypatch.setattr(proof.subprocess, "run", merge_base)

    result = proof.verify_run(evidence, "cursor", RUN_ID)

    assert result["run_attempt"] == 1
    assert result["reusable_sha"] == REUSABLE
    assert evidence.logged_jobs == [(proof.REPO, 42)]


def test_finds_cursor_push_in_earlier_attempt_when_latest_attempt_was_no_op(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    retry = {**run, "run_attempt": 2}
    retry_job = {**job, "id": 99, "run_attempt": 2}
    previous_endpoint = f"{ENDPOINT}/attempts/1"
    attempt1_sha = "e" * 40
    evidence = StubEvidence(
        {
            ENDPOINT: [retry],
            f"{ENDPOINT}/jobs": [{"jobs": [retry_job]}],
            previous_endpoint: [run],
            f"{previous_endpoint}/jobs": [{"jobs": [job]}],
        }.__getitem__,
        job_logs={
            99: commit_push_log(
                runtime_lines=[
                    "2026-12-27T06:45:00Z No uncommitted changes and no unpushed commits."
                ]
            ),
            42: commit_push_log(pushed_sha=attempt1_sha),
        },
    )

    result = proof.verify_run(evidence, "cursor", RUN_ID)

    assert result["run_attempt"] == 1
    assert result["job_id"] == 42
    assert result["pushed_commit_sha"] == attempt1_sha
    assert evidence.logged_jobs == [(proof.REPO, 99), (proof.REPO, 42)]


@pytest.mark.parametrize("unavailable_attempt", ["latest jobs", "earlier run", "earlier jobs"])
def test_finds_cursor_success_when_another_attempt_is_unavailable(monkeypatch, unavailable_attempt):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    latest_attempt = 2 if unavailable_attempt == "latest jobs" else 3
    first_endpoint = f"{ENDPOINT}/attempts/1"
    second_endpoint = f"{ENDPOINT}/attempts/2"
    unavailable_endpoint = {
        "latest jobs": f"{ENDPOINT}/jobs",
        "earlier run": second_endpoint,
        "earlier jobs": f"{second_endpoint}/jobs",
    }[unavailable_attempt]
    pages = {
        ENDPOINT: [{**run, "run_attempt": latest_attempt}],
        f"{ENDPOINT}/jobs": [
            {"jobs": [{**job, "id": 43, "run_attempt": latest_attempt, "conclusion": "skipped"}]}
        ],
        second_endpoint: [{**run, "run_attempt": 2}],
        first_endpoint: [run],
        f"{first_endpoint}/jobs": [{"jobs": [job]}],
    }

    def get_pages(endpoint):
        if endpoint == unavailable_endpoint:
            raise OSError("API unavailable")
        return pages[endpoint]

    result = proof.verify_run(StubEvidence(get_pages), "cursor", RUN_ID)

    assert result["run_attempt"] == 1
    assert result["job_conclusion"] == "success"


def test_reports_unavailable_attempt_if_no_success_can_be_verified(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    retry = {**run, "run_attempt": 2}
    skipped_job = {**job, "conclusion": "skipped"}
    transport = Mock(
        side_effect=[[retry], OSError("API unavailable"), [run], [{"jobs": [skipped_job]}]]
    )

    with pytest.raises(UnknownEvidence, match=f"{ENDPOINT}/jobs: API unavailable"):
        proof.verify_run(StubEvidence(transport), "cursor", RUN_ID)

    assert transport.call_args_list[-1] == call(f"{ENDPOINT}/attempts/1/jobs")


def test_reports_unverified_earlier_attempt_after_a_skipped_retry(monkeypatch):
    run, job = candidate()
    retry = {**run, "run_attempt": 2}
    skipped_job = {**job, "id": 43, "run_attempt": 2, "conclusion": "skipped"}
    previous_endpoint = f"{ENDPOINT}/attempts/1"
    evidence = StubEvidence(
        {
            ENDPOINT: [retry],
            f"{ENDPOINT}/jobs": [{"jobs": [skipped_job]}],
            previous_endpoint: [run],
            f"{previous_endpoint}/jobs": [{"jobs": [job]}],
        }.__getitem__
    )
    monkeypatch.setattr(proof.subprocess, "run", Mock(return_value=Mock(returncode=128)))

    with pytest.raises(proof.UnverifiedAncestry, match="Could not check ancestry"):
        proof.verify_run(evidence, "cursor", RUN_ID)


def test_search_continues_after_candidate_with_unknown_ancestry(monkeypatch):
    run, job = candidate()
    unavailable_id = RUN_ID + 1
    unavailable_endpoint = f"repos/{proof.REPO}/actions/runs/{unavailable_id}"
    unavailable_sha = "c" * 40
    unavailable_run = {**run, "id": unavailable_id, "head_sha": unavailable_sha}
    unavailable_job = {**job, "id": 41, "run_id": unavailable_id, "head_sha": unavailable_sha}
    evidence = StubEvidence(
        {
            KEEPALIVE_RUNS: [{"workflow_runs": [unavailable_run, run]}],
            unavailable_endpoint: [unavailable_run],
            f"{unavailable_endpoint}/jobs": [{"jobs": [unavailable_job]}],
            ENDPOINT: [run],
            f"{ENDPOINT}/jobs": [{"jobs": [job]}],
        }.__getitem__
    )

    def merge_base(args, **kwargs):
        return Mock(returncode=128 if args[-1] == unavailable_sha else 0)

    monkeypatch.setattr(proof.subprocess, "run", merge_base)

    assert proof.find_run(evidence, "cursor")["head_sha"] == HEAD


def test_search_reports_unverified_ancestry_if_no_round_can_be_verified(monkeypatch):
    run, job = candidate()
    evidence = StubEvidence(
        {
            KEEPALIVE_RUNS: [{"workflow_runs": [run]}],
            AUTOFIX_RUNS: [{"workflow_runs": []}],
            ENDPOINT: [run],
            f"{ENDPOINT}/jobs": [{"jobs": [job]}],
        }.__getitem__
    )
    monkeypatch.setattr(proof.subprocess, "run", Mock(return_value=Mock(returncode=128)))

    with pytest.raises(proof.UnverifiedAncestry, match=f"run {RUN_ID}: Could not check ancestry"):
        proof.find_run(evidence, "cursor")


def test_search_reports_failed_job_api_read():
    run, _ = candidate()
    transport = Mock(
        side_effect=[
            [{"workflow_runs": [run]}],
            [run],
            OSError("API unavailable"),
            [{"workflow_runs": []}],
        ]
    )

    with pytest.raises(UnknownEvidence, match=f"{ENDPOINT}/jobs: API unavailable") as exc_info:
        proof.find_run(StubEvidence(transport), "cursor")

    assert type(exc_info.value) is UnknownEvidence
    assert transport.call_args_list[-1] == call(AUTOFIX_RUNS)


def _complete_churn(qualifying_count: int = 10) -> dict[str, object]:
    return {
        "merge": proof.MERGE,
        "head": HEAD,
        "qualifying_count": qualifying_count,
        "sample_size": 10,
        "complete": qualifying_count >= 10,
        "sample": [],
        "multi_workflow_commits": 1 if qualifying_count >= 10 else None,
    }


def _three_agent_evidence(
    *,
    run_ids: dict[str, int] | None = None,
    no_change_agents: set[str] | None = None,
    missing_agents: set[str] | None = None,
) -> StubEvidence:
    ids = run_ids or {"cursor": 52069685690, "gemini": 52073713839, "muse": 52099999999}
    no_change = no_change_agents or set()
    missing = missing_agents or set()
    pages: dict[str, list[dict[str, object]]] = {}
    keepalive_runs: list[dict[str, object]] = []
    job_logs: dict[int, str] = {}

    runs_by_id: dict[int, dict[str, object]] = {}
    jobs_by_id: dict[int, list[dict[str, object]]] = {}

    for offset, agent in enumerate(proof.AGENTS, start=1):
        if agent in missing:
            continue
        run_id = ids[agent]
        run, job = candidate(agent=agent)
        run = {**run, "id": run_id}
        job_id = 100 + offset
        job = {**job, "id": job_id, "run_id": run_id}
        if run_id in runs_by_id:
            existing_refs = list(runs_by_id[run_id]["referenced_workflows"])
            existing_refs.extend(run["referenced_workflows"])
            runs_by_id[run_id]["referenced_workflows"] = existing_refs
            jobs_by_id[run_id].append(job)
        else:
            runs_by_id[run_id] = run
            jobs_by_id[run_id] = [job]
            keepalive_runs.append(run)
        if agent in no_change:
            job_logs[job_id] = commit_push_log(
                runtime_lines=[
                    "2026-12-27T07:17:30Z ##[notice]No non-artifact changes to commit after filtering."
                ]
            )
        else:
            job_logs[job_id] = commit_push_log(pushed_sha=f"{offset:040x}")

    for run_id, run in runs_by_id.items():
        endpoint = f"repos/{proof.REPO}/actions/runs/{run_id}"
        pages[endpoint] = [run]
        pages[f"{endpoint}/jobs"] = [
            {"jobs": jobs_by_id[run_id], "total_count": len(jobs_by_id[run_id])}
        ]

    pages[KEEPALIVE_RUNS] = [{"workflow_runs": keepalive_runs}]
    pages[AUTOFIX_RUNS] = [{"workflow_runs": []}]
    return StubEvidence(pages.__getitem__, job_logs=job_logs)


@pytest.mark.parametrize(
    "body",
    [
        "Closes #6318",
        "closes: #6318",
        "Fixes stranske/Workflows#6318",
        "Resolves https://github.com/stranske/Workflows/issues/6318.",
        "<!-- pr-preamble:start -->\n<!-- meta:issue:6318 -->\nCloses #6318\n<!-- pr-preamble:end -->",
        "<!-- pr-preamble:start -->\r\nCloses #6318\r\n<!-- pr-preamble:end -->",
        "do not close #6318",
        "<!--\n```\n-->\nCloses #6318",
        "<!-- ` --> Closes #6318 `",
        "```html\n<!--\n```\nCloses #6318\n<!-- -->",
        "Example: `<!--` Closes #6318 `-->`",
        "<!-- unclosed comment\nCloses #6318",
    ],
)
def test_body_closes_issue_detects_github_closing_directives(body):
    assert proof.body_closes_issue(body) is True


@pytest.mark.parametrize(
    "body",
    [
        "Refs #6318",
        "Tracks #6318",
        "Related to #6318",
        "Closes #63180",
        "Closes other/repo#6318",
        "Closes https://github.com/stranske/Workflows/issues/6318#issuecomment-123",
        "Closes https://github.com/stranske/Workflows/issues/6318?tab=1",
        "Once the PR closes\n\n#6318 remains open.",
        "Once the PR closes\n#6318 remains open.",
        "Example: `Closes #6318`",
        "Example: ``Closes ` #6318``",
        "```markdown\nCloses #6318\n```",
        "```markdown\r\nCloses #6318\r\n```",
        "~~~markdown\nCloses #6318\n~~~",
        "<!-- Closes #6318 -->",
    ],
)
def test_body_closes_issue_ignores_non_closing_references_and_code(body):
    assert proof.body_closes_issue(body) is False


def test_closure_rule_blocks_pr_6339_closes_6318_when_a3_and_a4_are_pending(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    # Mirrors PR #6339 / docs/evidence/issue-6318/verification.md:
    # Cursor verified, Gemini no-change (52073713839), Muse pending, A4 at 0/10 commits.
    evidence = _three_agent_evidence(no_change_agents={"gemini"}, missing_agents={"muse"})
    readiness = proof.evaluate_closure_readiness(
        evidence,
        run_ids={"cursor": 52069685690, "gemini": 52073713839},
        churn_collector=lambda: _complete_churn(0),
    )

    assert readiness["closure_allowed"] is False
    assert readiness["a3_complete"] is False
    assert readiness["a4_complete"] is False
    assert readiness["a3"]["cursor"]["status"] == "verified"
    assert readiness["a3"]["gemini"]["status"] == "pending"
    assert readiness["a3"]["muse"]["status"] == "pending"
    assert readiness["a4"]["status"] == "pending"
    assert any("A3 (gemini):" in item for item in readiness["missing"])
    assert any("A3 (muse):" in item for item in readiness["missing"])
    assert any("A4: 0/10 qualifying commits" in item for item in readiness["missing"])

    pr_6339_body = (
        "Closes #6318\n\n"
        "<!-- pr-preamble:start -->\n"
        "<!-- meta:issue:6318 -->\n"
        "Closes #6318\n"
        "<!-- pr-preamble:end -->\n"
    )
    with pytest.raises(proof.ClosureNotReady, match="Cannot close #6318"):
        proof.enforce_closure_rule(readiness, pr_body=pr_6339_body)

    # Non-closing PR body is permitted while A3/A4 remain pending.
    proof.enforce_closure_rule(readiness, pr_body="Refs #6318\n\nTracks partial A3 evidence.")


@pytest.mark.parametrize("missing_agent", proof.AGENTS)
def test_closure_rule_blocks_closes_6318_when_any_single_a3_agent_is_incomplete(
    monkeypatch, missing_agent
):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    evidence = _three_agent_evidence(missing_agents={missing_agent})
    readiness = proof.evaluate_closure_readiness(
        evidence,
        churn_collector=lambda: _complete_churn(10),
    )

    assert readiness["a3_complete"] is False
    assert readiness["a4_complete"] is True
    assert readiness["closure_allowed"] is False
    with pytest.raises(proof.ClosureNotReady, match=f"A3 \\({missing_agent}\\)"):
        proof.enforce_closure_rule(readiness, pr_body="Closes #6318")


@pytest.mark.parametrize("qualifying_commits", [0, 9])
def test_closure_rule_blocks_closes_6318_when_a4_is_incomplete(monkeypatch, qualifying_commits):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    evidence = _three_agent_evidence()
    readiness = proof.evaluate_closure_readiness(
        evidence,
        run_ids={"cursor": 52069685690, "gemini": 52073713839, "muse": 52099999999},
        churn_collector=lambda: _complete_churn(qualifying_commits),
    )

    assert readiness["a3_complete"] is True
    assert readiness["a4_complete"] is False
    assert readiness["closure_allowed"] is False
    with pytest.raises(proof.ClosureNotReady, match=f"A4: {qualifying_commits}/10"):
        proof.enforce_closure_rule(readiness, pr_body="Closes #6318")


def test_closure_rule_blocks_when_a4_churn_collection_fails_on_shallow_repo(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    evidence = _three_agent_evidence()

    def shallow_churn():
        raise SystemExit(
            "Shallow repository detected; fetch complete history before collecting A4."
        )

    readiness = proof.evaluate_closure_readiness(
        evidence,
        run_ids={"cursor": 52069685690, "gemini": 52073713839, "muse": 52099999999},
        churn_collector=shallow_churn,
    )

    assert readiness["a3_complete"] is True
    assert readiness["a4_complete"] is False
    assert readiness["closure_allowed"] is False
    with pytest.raises(proof.ClosureNotReady, match="Shallow repository detected"):
        proof.enforce_closure_rule(readiness, pr_body="Closes #6318")


def test_closure_rule_rejects_duplicate_parent_run_ids_across_a3_agents(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    evidence = _three_agent_evidence(
        run_ids={"cursor": 52069685690, "gemini": 52069685690, "muse": 52099999999}
    )
    readiness = proof.evaluate_closure_readiness(
        evidence,
        run_ids={"cursor": 52069685690, "gemini": 52069685690, "muse": 52099999999},
        churn_collector=lambda: _complete_churn(10),
    )

    assert readiness["a3_complete"] is False
    assert readiness["closure_allowed"] is False
    assert "Duplicate parent run ID 52069685690" in readiness["a3"]["gemini"]["reason"]
    with pytest.raises(proof.ClosureNotReady, match="Duplicate parent run ID 52069685690"):
        proof.enforce_closure_rule(readiness, pr_body="Closes #6318")


def test_closure_rule_allows_closes_6318_only_when_both_a3_and_a4_are_complete(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    evidence = _three_agent_evidence()
    readiness = proof.evaluate_closure_readiness(
        evidence,
        run_ids={"cursor": 52069685690, "gemini": 52073713839, "muse": 52099999999},
        churn_collector=lambda: _complete_churn(10),
    )

    assert readiness["a3_complete"] is True
    assert readiness["a4_complete"] is True
    assert readiness["closure_allowed"] is True
    assert readiness["missing"] == []
    proof.enforce_closure_rule(readiness, pr_body="Closes #6318")


def test_evaluate_preamble_closure_allowed_defers_non_tracking_issues():
    evidence = object()
    assert proof.evaluate_preamble_closure_allowed(6845, evidence) is True


def test_evaluate_preamble_closure_allowed_reflects_readiness(monkeypatch):
    evidence = object()

    def fake_readiness(*_args, **_kwargs):
        return {"closure_allowed": False}

    monkeypatch.setattr(proof, "evaluate_closure_readiness", fake_readiness)
    assert proof.evaluate_preamble_closure_allowed(6318, evidence) is False

    monkeypatch.setattr(
        proof,
        "evaluate_closure_readiness",
        lambda *_args, **_kwargs: {"closure_allowed": True},
    )
    assert proof.evaluate_preamble_closure_allowed(6318, evidence) is True


def test_cli_preamble_check_reports_non_tracking_issue_without_gh_reads(monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv",
        ["runner_workflow_evidence", "preamble-check", "--issue-number", "6845"],
    )
    proof.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"issue": 6845, "closure_allowed": True, "runner_workflow_tracking": False}


def test_cli_preamble_check_reports_tracking_issue_readiness(monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv",
        [
            "runner_workflow_evidence",
            "preamble-check",
            "--cursor-run-id",
            "52069685690",
            "--gemini-run-id",
            "52073713839",
        ],
    )
    monkeypatch.setattr(
        proof,
        "evaluate_preamble_closure_allowed",
        lambda issue_number, evidence, run_ids=None: issue_number == 6318 and False,
    )
    proof.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"issue": 6318, "closure_allowed": False, "runner_workflow_tracking": True}


def test_enforce_closure_rule_validates_issue_number_and_readiness_target():
    with pytest.raises(ValueError, match="positive integer"):
        proof.enforce_closure_rule({"closure_allowed": True}, issue_number=0)

    with pytest.raises(proof.ClosureNotReady, match="Readiness report is for #6391, not #6318"):
        proof.enforce_closure_rule(
            {"issue": 6391, "closure_allowed": True},
            pr_body="Closes #6318",
            issue_number=6318,
        )


def test_cli_closure_mode_blocks_incomplete_closing_pr_and_allows_non_closing_or_complete(
    monkeypatch, tmp_path, capsys
):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    incomplete_evidence = _three_agent_evidence(
        no_change_agents={"gemini"}, missing_agents={"muse"}
    )
    complete_evidence = _three_agent_evidence()

    closing_body = tmp_path / "closing.md"
    closing_body.write_text("Closes #6318\n", encoding="utf-8")
    refs_body = tmp_path / "refs.md"
    refs_body.write_text("Refs #6318\n", encoding="utf-8")

    monkeypatch.setattr(proof, "Evidence", lambda _transport: incomplete_evidence)
    monkeypatch.setattr(proof, "collect_churn", lambda: _complete_churn(0))
    monkeypatch.setattr(
        "sys.argv",
        [
            "runner_workflow_evidence",
            "closure",
            "--cursor-run-id",
            "52069685690",
            "--gemini-run-id",
            "52073713839",
            "--pr-body-file",
            str(closing_body),
        ],
    )
    with pytest.raises(SystemExit) as exc_info:
        proof.main()
    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert '"closure_allowed": false' in captured.out
    assert "Cannot close #6318" in captured.err

    # Same incomplete evidence passes when the PR body does not auto-close #6318.
    monkeypatch.setattr(
        "sys.argv",
        [
            "runner_workflow_evidence",
            "closure",
            "--cursor-run-id",
            "52069685690",
            "--gemini-run-id",
            "52073713839",
            "--pr-body-file",
            str(refs_body),
        ],
    )
    proof.main()
    assert '"closure_allowed": false' in capsys.readouterr().out

    # Complete A3 + A4 passes with a closing PR body.
    monkeypatch.setattr(proof, "Evidence", lambda _transport: complete_evidence)
    monkeypatch.setattr(proof, "collect_churn", lambda: _complete_churn(10))
    monkeypatch.setattr(
        "sys.argv",
        [
            "runner_workflow_evidence",
            "closure",
            "--cursor-run-id",
            "52069685690",
            "--gemini-run-id",
            "52073713839",
            "--muse-run-id",
            "52099999999",
            "--pr-body-file",
            str(closing_body),
        ],
    )
    proof.main()
    assert '"closure_allowed": true' in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["runner_workflow_evidence", "closure", "52069685690"],
        ["runner_workflow_evidence", "closure", "--exclude-run-id", "52069685690"],
        ["runner_workflow_evidence", "closure", "--issue-number", "0"],
        ["runner_workflow_evidence", "closure", "--cursor-run-id", "0"],
        ["runner_workflow_evidence", "closure", "--gemini-run-id", "-1"],
        ["runner_workflow_evidence", "closure", "--muse-run-id", "0"],
        ["runner_workflow_evidence", "cursor", "--cursor-run-id", "52069685690"],
        ["runner_workflow_evidence", "cursor", "--issue-number", "6391"],
    ],
)
def test_cli_rejects_invalid_closure_flag_combinations(monkeypatch, argv):
    monkeypatch.setattr("sys.argv", argv)
    with pytest.raises(SystemExit) as exc_info:
        proof.main()
    assert exc_info.value.code == 2


def test_cli_closure_mode_rejects_unreadable_pr_body_file(monkeypatch, tmp_path, capsys):
    missing_file = tmp_path / "does-not-exist.md"
    monkeypatch.setattr(
        "sys.argv",
        ["runner_workflow_evidence", "closure", "--pr-body-file", str(missing_file)],
    )
    with pytest.raises(SystemExit) as exc_info:
        proof.main()
    assert exc_info.value.code == 2
    assert "Could not read --pr-body-file" in capsys.readouterr().err
