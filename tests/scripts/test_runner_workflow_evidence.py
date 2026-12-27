from unittest.mock import Mock, call

import pytest
from scripts.check_checks_reported import Evidence, UnknownEvidence
from scripts.keepalive import runner_workflow_evidence as proof

RUN_ID = 52069685690
ENDPOINT = f"repos/{proof.REPO}/actions/runs/{RUN_ID}"
STARTED = "2026-12-27T06:36:58Z"
HEAD = "a" * 40
REUSABLE = "b" * 40


def candidate(agent="cursor", parent=proof.KEEPALIVE):
    name = agent.capitalize()
    run = {
        "id": RUN_ID,
        "path": f"{parent}@main",
        "head_sha": HEAD,
        "created_at": STARTED,
        "run_attempt": 2,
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
        "run_attempt": 2,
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
        "run_attempt": 2,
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
        ({}, {"run_attempt": 1}, "match the post-merge parent run"),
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
