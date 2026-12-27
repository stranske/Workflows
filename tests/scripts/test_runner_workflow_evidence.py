from unittest.mock import Mock, call

import pytest
from scripts.check_checks_reported import Evidence, UnknownEvidence
from scripts.keepalive import runner_workflow_evidence as proof

RUN_ID = 52069685690
ENDPOINT = f"repos/{proof.REPO}/actions/runs/{RUN_ID}"
STARTED = "2026-12-27T06:36:58Z"
HEAD = "a" * 40
REUSABLE = "b" * 40
SEARCH_QUERY = "created=%3E2026-12-27T05%3A20%3A22Z&status=completed&per_page=100"
KEEPALIVE_RUNS = (
    f"repos/{proof.REPO}/actions/workflows/agents-keepalive-loop.yml/runs?{SEARCH_QUERY}"
)
AUTOFIX_RUNS = f"repos/{proof.REPO}/actions/workflows/agents-autofix-loop.yml/runs?{SEARCH_QUERY}"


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
        "started_at": STARTED,
        "conclusion": "success",
        "steps": [
            {"name": "Checkout Workflows run-base action", "conclusion": "success"},
            {"name": f"Run {name}", "conclusion": "success"},
        ],
    }
    return run, job


def evidence_for(run, job):
    return Evidence(
        {ENDPOINT: [run], f"{ENDPOINT}/jobs": [{"jobs": [job], "total_count": 1}]}.__getitem__
    )


@pytest.mark.parametrize(
    ("agent", "parent"),
    [("cursor", proof.KEEPALIVE), ("gemini", proof.KEEPALIVE), ("muse", proof.AUTOFIX)],
)
def test_reports_successful_job_and_both_commit_shas(monkeypatch, agent, parent):
    run, job = candidate(agent, parent)
    ancestry = Mock()
    monkeypatch.setattr(proof, "_verify_ancestry", ancestry)

    result = proof.verify_run(evidence_for(run, job), agent, RUN_ID)

    assert result == {
        "run_url": f"https://github.com/{proof.REPO}/actions/runs/{RUN_ID}",
        "created_at": STARTED,
        "head_sha": HEAD,
        "run_attempt": 1,
        "job_name": job["name"],
        "job_conclusion": "success",
        "job_started_at": STARTED,
        "reusable_workflow": run["referenced_workflows"][0]["path"],
        "reusable_sha": REUSABLE,
    }
    assert ancestry.call_args_list == [
        call(HEAD, "parent commit"),
        call(REUSABLE, "reusable workflow commit"),
    ]


@pytest.mark.parametrize(
    ("run_changes", "job_changes", "message"),
    [
        ({"created_at": "2026-12-27T05:20:22Z"}, {}, "created after the merge"),
        ({"referenced_workflows": []}, {}, "resolved SHA"),
        ({}, {"name": "Keepalive next task (Cursor)"}, "successful Cursor runner"),
        ({}, {"conclusion": "skipped"}, "successful Cursor runner"),
        ({}, {"run_attempt": 2}, "match the post-merge parent run"),
        ({}, {"head_sha": REUSABLE}, "match the post-merge parent run"),
        ({}, {"started_at": "2026-12-27T05:20:22Z"}, "match the post-merge parent run"),
        ({}, {"steps": []}, "provider step must both succeed"),
    ],
)
def test_rejects_incomplete_or_mismatched_hosted_evidence(
    monkeypatch, run_changes, job_changes, message
):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    run.update(run_changes)
    job.update(job_changes)
    with pytest.raises(UnknownEvidence, match=message):
        proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)


def test_reports_cursor_job_creation_time_when_available(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    job["created_at"] = "2026-12-27T06:37:00Z"
    job["started_at"] = "2026-12-27T06:38:00Z"

    result = proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)

    assert result["job_created_at"] == job["created_at"]
    assert result["created_at"] == run["created_at"]


@pytest.mark.parametrize(
    "created_at",
    ["2026-12-27T05:20:22Z", "2026-12-27T06:36:57Z", "2026-12-27T06:36:59Z", "invalid"],
)
def test_rejects_cursor_job_with_inconsistent_creation_time(monkeypatch, created_at):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    job["created_at"] = created_at

    with pytest.raises(proof.IneligibleRun, match="job creation time"):
        proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)


def test_rejects_cursor_job_started_before_its_parent_run(monkeypatch):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    job["started_at"] = "2026-12-27T06:36:57Z"

    with pytest.raises(proof.IneligibleRun, match="match the post-merge parent run"):
        proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)


def test_rejects_a_retry_during_job_lookup_without_job_attempt():
    run, job = candidate()
    del job["run_attempt"]
    transport = Mock(side_effect=[[run], [{"jobs": [job]}], [{**run, "run_attempt": 3}]])

    with pytest.raises(UnknownEvidence, match="retried while reading its jobs"):
        proof.verify_run(Evidence(transport), "cursor", RUN_ID)


def test_rejects_reusable_revision_that_predates_the_merge(monkeypatch):
    run, job = candidate()
    git = Mock(side_effect=[Mock(returncode=0), Mock(returncode=1)])
    monkeypatch.setattr(proof.subprocess, "run", git)

    with pytest.raises(UnknownEvidence, match="reusable workflow commit .* does not descend"):
        proof.verify_run(evidence_for(run, job), "cursor", RUN_ID)


@pytest.mark.parametrize("job_lookup", ["skipped", "unavailable"])
def test_finds_cursor_keepalive_round_after_unusable_candidate(monkeypatch, job_lookup):
    monkeypatch.setattr(proof, "_verify_ancestry", Mock())
    run, job = candidate()
    earlier_id = RUN_ID + 1
    earlier_run = {**run, "id": earlier_id}
    earlier_job = {**job, "run_id": earlier_id, "conclusion": "skipped"}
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

    result = proof.find_run(Evidence(transport), "cursor")

    assert result["run_url"] == f"https://github.com/{proof.REPO}/actions/runs/{RUN_ID}"
    assert result["job_conclusion"] == "success"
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
    evidence = Evidence(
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
    reused_job = {**job, "run_id": reused_id}
    transport = Mock(
        side_effect={
            KEEPALIVE_RUNS: [{"workflow_runs": [reused_run, run]}],
            reused_endpoint: [reused_run],
            f"{reused_endpoint}/jobs": [{"jobs": [reused_job]}],
            ENDPOINT: [run],
            f"{ENDPOINT}/jobs": [{"jobs": [job]}],
        }.__getitem__
    )

    result = proof.find_run(Evidence(transport), "cursor", exclude_run_ids={reused_id})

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

    assert proof.find_run(Evidence(transport), "cursor")["job_name"] == job["name"]


@pytest.mark.parametrize("autofix_response", [[{"workflow_runs": []}], OSError("autofix failed")])
def test_reports_incomplete_cursor_search_after_trying_both_listings(autofix_response):
    transport = Mock(side_effect=[OSError("keepalive listing unavailable"), autofix_response])

    with pytest.raises(UnknownEvidence, match="Search incomplete for Cursor") as error:
        proof.find_run(Evidence(transport), "cursor")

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
    skipped_job = {**job, "run_attempt": 2, "conclusion": "skipped"}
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

    result = proof.find_run(Evidence(transport), "cursor")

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
    retry_job = {**job, "run_attempt": 2}
    previous_endpoint = f"{ENDPOINT}/attempts/1"
    evidence = Evidence(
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
            {"jobs": [{**job, "run_attempt": latest_attempt, "conclusion": "skipped"}]}
        ],
        second_endpoint: [{**run, "run_attempt": 2}],
        first_endpoint: [run],
        f"{first_endpoint}/jobs": [{"jobs": [job]}],
    }

    def get_pages(endpoint):
        if endpoint == unavailable_endpoint:
            raise OSError("API unavailable")
        return pages[endpoint]

    result = proof.verify_run(Evidence(get_pages), "cursor", RUN_ID)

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
        proof.verify_run(Evidence(transport), "cursor", RUN_ID)

    assert transport.call_args_list[-1] == call(f"{ENDPOINT}/attempts/1/jobs")


def test_reports_unverified_earlier_attempt_after_a_skipped_retry(monkeypatch):
    run, job = candidate()
    retry = {**run, "run_attempt": 2}
    skipped_job = {**job, "run_attempt": 2, "conclusion": "skipped"}
    previous_endpoint = f"{ENDPOINT}/attempts/1"
    evidence = Evidence(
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
    unavailable_job = {**job, "run_id": unavailable_id, "head_sha": unavailable_sha}
    evidence = Evidence(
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
    evidence = Evidence(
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

    with pytest.raises(UnknownEvidence, match=f"{ENDPOINT}/jobs: API unavailable"):
        proof.find_run(Evidence(transport), "cursor")

    assert transport.call_args_list[-1] == call(AUTOFIX_RUNS)
