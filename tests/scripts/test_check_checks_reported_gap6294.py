"""Targeted coverage for scripts/check_checks_reported.py (Workflows#6294)."""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_contract = importlib.import_module("tests.scripts.test_check_checks_reported")
reporter = _contract.reporter
HEAD = _contract.HEAD
BASE = _contract.BASE
fixture_transport = _contract.fixture_transport
invoke_main = _contract.invoke_main
legacy_log_fixture = _contract.legacy_log_fixture
python_producer_fixture = _contract.python_producer_fixture


def test_load_presence_reporter_rejects_missing_loader(monkeypatch):
    monkeypatch.setattr(reporter.importlib.util, "spec_from_file_location", lambda *a, **k: None)
    with pytest.raises(reporter.UnknownEvidence, match="cannot load incumbent presence reporter"):
        reporter.load_presence_reporter(Path("missing.py"))


def test_load_presence_reporter_rejects_transport_without_gh_json(tmp_path):
    incumbent = tmp_path / "presence.py"
    incumbent.write_text("def other():\n    pass\n")
    with pytest.raises(reporter.UnknownEvidence, match="lacks its paginated _gh_json transport"):
        reporter.load_presence_reporter(incumbent)


def test_native_gh_pages_rejects_invalid_endpoint():
    with pytest.raises(reporter.UnknownEvidence, match="invalid native REST endpoint"):
        reporter.native_gh_pages("bad/endpoint")


def test_native_gh_pages_surfaces_gh_failure(monkeypatch):
    monkeypatch.setattr(
        reporter.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="rate limited"),
    )
    with pytest.raises(reporter.UnknownEvidence, match="native-gh read failed"):
        reporter.native_gh_pages("repos/o/r")


def test_native_gh_pages_rejects_empty_page_list(monkeypatch):
    monkeypatch.setattr(
        reporter.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="[]", stderr=""),
    )
    with pytest.raises(reporter.UnknownEvidence, match="native-gh returned no pages"):
        reporter.native_gh_pages("repos/o/r")


def test_evidence_pages_rejects_non_list_response():
    with pytest.raises(reporter.UnknownEvidence, match="missing page evidence"):
        reporter.Evidence(lambda _: "not-a-list").pages("endpoint")


def test_evidence_one_rejects_multipage_object():
    evidence = reporter.Evidence(lambda _: [{"id": 1}, {"id": 2}])
    with pytest.raises(reporter.UnknownEvidence, match="unexpected multiple objects"):
        evidence.one("endpoint")


def test_evidence_items_rejects_non_list_values():
    evidence = reporter.Evidence(lambda _: [{"check_runs": "not-a-list"}])
    with pytest.raises(reporter.UnknownEvidence, match="invalid list page"):
        evidence.items("checks", "check_runs")


def test_evidence_content_rejects_non_base64_encoding():
    evidence = reporter.Evidence(lambda _: [{"encoding": "utf-8", "content": "plain"}])
    with pytest.raises(reporter.UnknownEvidence, match="unsupported content encoding"):
        evidence.content("o/r", "file.yml", BASE)


def test_evidence_job_log_failure(monkeypatch):
    evidence = reporter.Evidence(lambda _: [])
    monkeypatch.setattr(
        reporter.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="unavailable"),
    )
    with pytest.raises(reporter.UnknownEvidence, match="producer log unavailable"):
        evidence.job_log("o/r", 99)


def test_evidence_job_log_success_records_digest(monkeypatch):
    evidence = reporter.Evidence(lambda _: [])
    monkeypatch.setattr(
        reporter.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="log-body\n", stderr=""),
    )
    assert evidence.job_log("o/r", 42) == "log-body\n"
    assert evidence.requests[0]["sha256"] == hashlib.sha256(b"log-body\n").hexdigest()


def test_evidence_job_receipts_parses_timestamped_marker(monkeypatch):
    evidence = reporter.Evidence(lambda _: [])
    payload = {"schema": "example/v1"}
    line = f"2026-01-01T00:00:00Z PYTHON_MATRIX_RECEIPT={json.dumps(payload)}\n"
    monkeypatch.setattr(evidence, "job_log", lambda *a, **k: line)
    assert evidence.job_receipts("o/r", 1, "PYTHON_MATRIX_RECEIPT") == [payload]


def test_evidence_job_receipts_ignores_unmarked_log_lines(monkeypatch):
    evidence = reporter.Evidence(lambda _: [])
    payload = {"schema": "example/v1"}
    log = f"noise line\nPYTHON_MATRIX_RECEIPT={json.dumps(payload)}\n"
    monkeypatch.setattr(evidence, "job_log", lambda *a, **k: log)
    assert evidence.job_receipts("o/r", 1) == [payload]


def test_evidence_workflow_rejects_non_mapping_document():
    text = base64.b64encode(b"not-a-mapping\n").decode()
    evidence = reporter.Evidence(lambda _: [{"encoding": "base64", "content": text}])
    with pytest.raises(reporter.UnknownEvidence, match="invalid workflow document"):
        evidence.workflow("o/r", "workflow.yml", BASE)


def test_event_applies_rejects_boolean_on_key():
    with pytest.raises(reporter.UnknownEvidence, match="missing/invalid workflow triggers"):
        reporter.event_applies({"on": True}, "pull_request", "opened", "main", [])


def test_event_applies_rejects_scalar_event_config():
    with pytest.raises(reporter.UnknownEvidence, match="invalid event configuration"):
        reporter.event_applies(
            {"on": {"pull_request": "opened"}}, "pull_request", "opened", "main", []
        )


def test_event_applies_rejects_unknown_filter_keys():
    with pytest.raises(reporter.UnknownEvidence, match="unsupported event filter"):
        reporter.event_applies(
            {"on": {"pull_request": {"types": ["opened"], "tags": ["v*"]}}},
            "pull_request",
            "opened",
            "main",
            ["src/a.py"],
        )


def test_event_applies_rejects_conflicting_branch_filters():
    with pytest.raises(reporter.UnknownEvidence, match="conflicting filters"):
        reporter.event_applies(
            {
                "on": {
                    "pull_request": {
                        "types": ["opened"],
                        "branches": ["main"],
                        "branches-ignore": ["release"],
                    }
                }
            },
            "pull_request",
            "opened",
            "main",
            [],
        )


def test_event_applies_rejects_non_list_positive_filter():
    with pytest.raises(reporter.UnknownEvidence, match="invalid branches filter"):
        reporter.event_applies(
            {"on": {"pull_request": {"types": ["opened"], "branches": "main"}}},
            "pull_request",
            "opened",
            "main",
            [],
        )


def test_event_applies_paths_ignore_excludes_all_changed_paths():
    applies, reason = reporter.event_applies(
        {"on": {"pull_request": {"types": ["opened"], "paths-ignore": ["**"]}}},
        "pull_request",
        "opened",
        "main",
        ["src/a.py"],
    )
    assert not applies and "paths-ignore excludes all bound" in reason


def test_event_applies_branches_filter_excludes_bound_branch():
    applies, reason = reporter.event_applies(
        {"on": {"pull_request": {"types": ["opened"], "branches": ["release/*"]}}},
        "pull_request",
        "opened",
        "main",
        [],
    )
    assert not applies and "branches excludes the bound branch/changed paths" in reason


def test_event_applies_paths_ignore_requires_each_changed_path():
    applies, reason = reporter.event_applies(
        {
            "on": {
                "pull_request": {
                    "types": ["opened"],
                    "paths-ignore": ["docs/**", "src/**"],
                }
            }
        },
        "pull_request",
        "opened",
        "main",
        ["docs/readme.md", "src/app.py"],
    )
    assert not applies and "paths-ignore excludes all bound" in reason


def test_job_names_rejects_dynamic_name_without_matrix():
    with pytest.raises(reporter.UnknownEvidence, match="dynamic job name"):
        reporter.job_names("job-id", {"name": "build ${{ matrix.os }}"})


def test_job_names_rejects_oversized_product_matrix():
    with pytest.raises(reporter.UnknownEvidence, match="matrix too large"):
        reporter.job_names("job-id", {"strategy": {"matrix": {"x": list(range(257))}}})


def test_job_names_rejects_dynamic_matrix_literal():
    with pytest.raises(reporter.UnknownEvidence, match="dynamic matrix value"):
        reporter.job_names(
            "job-id",
            {"name": "t ${{ matrix.v }}", "strategy": {"matrix": {"v": ["${{ inputs.v }}"]}}},
        )


def test_job_names_rejects_unresolved_name_placeholder():
    with pytest.raises(reporter.UnknownEvidence, match="unresolved job name"):
        reporter.job_names(
            "job-id",
            {"name": "t ${{ matrix.missing }}", "strategy": {"matrix": {"v": ["1"]}}},
        )


def test_job_names_rejects_duplicate_expanded_names():
    with pytest.raises(reporter.UnknownEvidence, match="ambiguous duplicate matrix names"):
        reporter.job_names("job-id", {"name": "same", "strategy": {"matrix": {"v": ["1", "1"]}}})


def test_legacy_python_receipt_rejects_malformed_changed_paths_json():
    log = legacy_log_fixture().replace("CHANGED_FILES_JSON: []", "CHANGED_FILES_JSON: not-json")
    with pytest.raises(reporter.UnknownEvidence, match="legacy Python changed paths malformed"):
        reporter.legacy_python_receipt(log, python_producer_fixture()[3])


def test_bind_python_matrix_requires_supported_repo():
    evidence, workflow, job, run, inputs, _ = python_producer_fixture()
    with pytest.raises(reporter.UnknownEvidence, match="lacks supported executed producer"):
        reporter.bind_python_matrix(
            evidence,
            "o/r",
            ".github/workflows/reusable-10-ci-python.yml",
            workflow,
            job,
            "ci / ",
            run,
            inputs,
        )


def test_bind_python_matrix_rejects_unsupported_matrix_expression():
    evidence, workflow, job, run, inputs, _ = python_producer_fixture()
    job["strategy"]["matrix"] = "${{ fromJson(needs.select-scope.outputs.python_matrix) }}-extra"
    with pytest.raises(reporter.UnknownEvidence, match="unsupported Python matrix expression"):
        reporter.bind_python_matrix(
            evidence,
            "stranske/Workflows",
            ".github/workflows/reusable-10-ci-python.yml",
            workflow,
            job,
            "ci / ",
            run,
            inputs,
        )


def test_bind_python_matrix_requires_producer_job_on_run():
    evidence, workflow, job, run, inputs, _ = python_producer_fixture()
    run["jobs"] = []
    with pytest.raises(reporter.UnknownEvidence, match="producer job/run/attempt binding missing"):
        reporter.bind_python_matrix(
            evidence,
            "stranske/Workflows",
            ".github/workflows/reusable-10-ci-python.yml",
            workflow,
            job,
            "ci / ",
            run,
            inputs,
        )


def test_bind_python_matrix_rejects_invalid_literal_changed_files():
    evidence, workflow, job, run, inputs, _ = python_producer_fixture()
    inputs = dict(inputs)
    inputs["changed-files-json"] = "not-json"
    with pytest.raises(reporter.UnknownEvidence, match="invalid caller changed paths"):
        reporter.bind_python_matrix(
            evidence,
            "stranske/Workflows",
            ".github/workflows/reusable-10-ci-python.yml",
            workflow,
            job,
            "ci / ",
            run,
            inputs,
        )


def test_bind_python_matrix_rejects_invalid_producer_arguments(monkeypatch):
    evidence, workflow, job, run, inputs, _ = python_producer_fixture()

    def broken_select(**kwargs):
        raise TypeError("bad arguments")

    monkeypatch.setattr(reporter, "select_python_matrix", broken_select)
    with pytest.raises(reporter.UnknownEvidence, match="invalid Python producer inputs"):
        reporter.bind_python_matrix(
            evidence,
            "stranske/Workflows",
            ".github/workflows/reusable-10-ci-python.yml",
            workflow,
            job,
            "ci / ",
            run,
            inputs,
        )


def test_scenario_source_matrix_rejects_ambiguous_selector():
    with pytest.raises(reporter.UnknownEvidence, match="scenario selector step ambiguous"):
        reporter.scenario_source_matrix({"steps": []})


def test_scenario_source_matrix_rejects_unsupported_script_shape():
    producer = {"steps": [{"name": "Select scenarios", "run": "echo not-python"}]}
    with pytest.raises(reporter.UnknownEvidence, match="unsupported scenario selector source"):
        reporter.scenario_source_matrix(producer)


def test_bind_scenario_matrix_requires_supported_repo():
    evidence, path, workflow, job, run, _ = _contract.scenario_fixture()
    with pytest.raises(reporter.UnknownEvidence, match="scenario matrix lacks supported producer"):
        reporter.bind_scenario_matrix(evidence, "o/r", path, workflow, job, run)


def test_expected_jobs_rejects_deep_reusable_stack():
    stack = tuple(f"o/r/deep.yml@{BASE}" for _ in range(10))
    with pytest.raises(reporter.UnknownEvidence, match="recursive reusable workflow"):
        reporter.expected_jobs(
            reporter.Evidence(lambda _: []),
            "o/r",
            "gate.yml",
            BASE,
            {"jobs": {"lint": {"runs-on": "ubuntu-latest", "steps": []}}},
            stack=stack,
        )


def test_expected_jobs_rejects_non_mapping_jobs():
    with pytest.raises(reporter.UnknownEvidence, match="missing jobs"):
        reporter.expected_jobs(
            reporter.Evidence(lambda _: []),
            "o/r",
            "gate.yml",
            BASE,
            {"jobs": []},
        )


def test_bind_job_inputs_expands_json_matrix_from_literal_string():
    job = {"strategy": {"matrix": "${{ fromJSON(inputs.rows) }}"}}
    bound = reporter.bind_job_inputs(job, {"rows": '[{"k": "v"}]'})
    assert bound["strategy"]["matrix"] == [{"k": "v"}]


def test_bind_job_inputs_rejects_invalid_json_matrix_input():
    job = {"strategy": {"matrix": "${{ fromJSON(inputs.rows) }}"}}
    with pytest.raises(reporter.UnknownEvidence, match="invalid JSON matrix input"):
        reporter.bind_job_inputs(job, {"rows": "not-json"})


def test_bind_job_inputs_rejects_nonliteral_scalar_input():
    job = {"name": "lint ${{ inputs.strict }}"}
    with pytest.raises(reporter.UnknownEvidence, match="nonliteral job input"):
        reporter.bind_job_inputs(job, {"strict": "${{ matrix.x }}"})


def test_check_run_is_newer_both_timestamped_orders_lexicographically():
    older = {"started_at": "2026-01-01T00:00:00Z", "id": 1, "status": "completed"}
    newer = {"started_at": "2026-01-02T00:00:00Z", "id": 2, "status": "completed"}
    assert reporter.check_run_is_newer(newer, older)
    assert not reporter.check_run_is_newer(older, newer)


def test_check_run_is_newer_timestamped_candidate_beats_timestampless_completed():
    incumbent = {"started_at": "", "id": 1, "status": "completed", "conclusion": "success"}
    candidate = {"started_at": "2026-01-01T00:00:00Z", "id": 2, "status": "completed"}
    assert reporter.check_run_is_newer(candidate, incumbent)


def test_check_run_is_newer_timestampless_completed_candidate_loses_to_timestamped_incumbent():
    incumbent = {"started_at": "2026-01-01T00:00:00Z", "id": 1, "status": "completed"}
    candidate = {"started_at": "", "id": 2, "status": "completed", "conclusion": "success"}
    assert not reporter.check_run_is_newer(candidate, incumbent)


def test_latest_checks_status_failure_overwrites_check_name():
    checks = [
        {
            "name": "gate",
            "conclusion": "success",
            "status": "completed",
            "id": 1,
            "html_url": "u1",
            "app": {"id": 1},
        }
    ]
    statuses = [
        {"context": "gate", "state": "failure", "created_at": "2026-01-01T00:00:00Z", "id": 2}
    ]
    result = reporter.latest_checks(checks, statuses)
    assert result["gate"]["state"] == "failure"


def test_adjudicate_ignores_startup_suite_with_check_runs():
    suites = [
        {
            "id": 1,
            "conclusion": "startup_failure",
            "latest_check_runs_count": 2,
        }
    ]
    result = reporter.adjudicate(set(), [], [], suites, [], [], [], {1})
    assert result["startup_failures"] == []


def test_collect_head_mismatch_is_unknown():
    transport = fixture_transport()

    def wrapped(endpoint):
        if endpoint == "repos/o/r/pulls/1":
            payload = transport(endpoint)[0]
            payload["head"]["sha"] = BASE
            return [payload]
        return transport(endpoint)

    with pytest.raises(reporter.UnknownEvidence, match="head changed"):
        reporter.collect(reporter.Evidence(wrapped), "o/r", 1, HEAD, "pull_request", "opened")


def test_collect_large_file_inventory_marks_unknown():
    transport = fixture_transport()

    def wrapped(endpoint):
        if "/pulls/1/files?" in endpoint:
            files = [{"filename": f"src/{index}.py"} for index in range(300)]
            return [files]
        if endpoint == "repos/o/r/pulls/1":
            page = transport(endpoint)[0]
            page["changed_files"] = 300
            return [page]
        return transport(endpoint)

    result = reporter.collect(reporter.Evidence(wrapped), "o/r", 1, HEAD, "pull_request", "opened")
    assert result["verdict"] == "UNKNOWN"
    assert any("trustworthy Actions filter window" in item for item in result["unknown"])


def test_collect_ruleset_workflow_rule_is_unknown():
    transport = fixture_transport()

    def wrapped(endpoint):
        if "/rules/branches/" in endpoint:
            return [[{"type": "workflows", "parameters": {}}]]
        return transport(endpoint)

    result = reporter.collect(reporter.Evidence(wrapped), "o/r", 1, HEAD, "pull_request", "opened")
    assert any("unsupported rule topology" in item for item in result["unknown"])


def test_collect_skips_non_yaml_workflow_entries():
    transport = fixture_transport()

    def wrapped(endpoint):
        if "/contents/.github/workflows?" in endpoint:
            return [
                [
                    {"path": ".github/workflows/gate.yml", "sha": "d" * 40},
                    {"path": ".github/workflows/readme.md", "sha": "e" * 40},
                ]
            ]
        if "/contents/.github/workflows/readme.md?" in endpoint:
            # Serve parseable bytes so admitting the Markdown entry is observable.
            return transport(endpoint.replace("readme.md", "gate.yml"))
        return transport(endpoint)

    result = reporter.collect(reporter.Evidence(wrapped), "o/r", 1, HEAD, "pull_request", "opened")
    assert [source["path"] for source in result["workflow_sources"]] == [
        ".github/workflows/gate.yml"
    ]


def test_main_rejects_invalid_repo_or_head(tmp_path, monkeypatch):
    incumbent = tmp_path / "presence.py"
    incumbent.write_text("def _gh_json(path):\n    return []\n")
    output = tmp_path / "out.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_checks_reported.py",
            "--repo",
            "bad repo",
            "--pr",
            "1",
            "--head",
            "short",
            "--event",
            "pull_request",
            "--action",
            "opened",
            "--presence-reporter",
            str(incumbent),
            "--output",
            str(output),
        ],
    )
    code = reporter.main()
    assert code == 2
    receipt = json.loads(output.read_text())
    assert "repository and full lowercase" in receipt["unknown"][0]


def test_main_native_gh_rejects_presence_reporter(tmp_path, monkeypatch):
    incumbent = tmp_path / "presence.py"
    incumbent.write_text("# unused\n")
    output = tmp_path / "out.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_checks_reported.py",
            "--repo",
            "o/r",
            "--pr",
            "1",
            "--head",
            HEAD,
            "--event",
            "pull_request",
            "--action",
            "opened",
            "--transport",
            "native-gh",
            "--presence-reporter",
            str(incumbent),
            "--output",
            str(output),
        ],
    )
    code = reporter.main()
    assert code == 2
    assert "native-gh cannot also load" in json.loads(output.read_text())["unknown"][0]


def test_complete_workflow_runs_rejects_inventory_with_wrong_head():
    run = {"id": 1, "head_sha": BASE, "event": "pull_request", "check_suite_id": 1}
    evidence = reporter.Evidence(lambda _: [{"total_count": 1, "workflow_runs": [run]}])
    with pytest.raises(reporter.UnknownEvidence, match="different head or event"):
        reporter.complete_workflow_runs(evidence, "o/r", HEAD, "pull_request", [])


def test_complete_workflow_runs_rejects_disagreeing_run_metadata():
    known = {
        "id": 1,
        "head_sha": HEAD,
        "event": "pull_request",
        "check_suite_id": 900,
        "conclusion": "success",
    }
    conflicting = {
        "id": 1,
        "head_sha": HEAD,
        "event": "pull_request",
        "check_suite_id": 901,
        "conclusion": "failure",
    }
    suites = [
        {"id": 900, "head_sha": HEAD, "app": {"slug": "github-actions"}},
        {"id": 901, "head_sha": HEAD, "app": {"slug": "github-actions"}},
    ]

    def transport(endpoint):
        if "head_sha=" in endpoint:
            return [{"total_count": 1, "workflow_runs": [known]}]
        if "check_suite_id=901" in endpoint:
            return [{"total_count": 1, "workflow_runs": [conflicting]}]
        return [{"total_count": 0, "workflow_runs": []}]

    with pytest.raises(reporter.UnknownEvidence, match="metadata disagrees"):
        reporter.complete_workflow_runs(
            reporter.Evidence(transport), "o/r", HEAD, "pull_request", suites
        )


def test_expected_jobs_rejects_non_mapping_job_definition():
    workflow = {"jobs": {"broken": "not-a-dict"}}
    with pytest.raises(reporter.UnknownEvidence, match="invalid job broken"):
        reporter.expected_jobs(
            reporter.Evidence(lambda _: []),
            "o/r",
            "gate.yml",
            BASE,
            workflow,
        )


def test_expected_jobs_external_caller_requires_pinned_sha_without_run():
    workflow = {"jobs": {"ci": {"uses": "org/repo/.github/workflows/ci.yml@main"}}}
    with pytest.raises(reporter.UnknownEvidence, match="unpinned"):
        reporter.expected_jobs(
            reporter.Evidence(lambda _: []),
            "o/r",
            "gate.yml",
            BASE,
            workflow,
        )


def test_expected_jobs_rejects_non_reusable_workflow_child():
    workflow = {"jobs": {"ci": {"uses": "./.github/workflows/child.yml"}}}
    child = {"on": {"push": None}, "jobs": {"x": {"runs-on": "ubuntu-latest", "steps": []}}}
    evidence = reporter.Evidence(lambda _: [])
    evidence.workflow = lambda *a, **k: child
    with pytest.raises(reporter.UnknownEvidence, match="not a reusable workflow"):
        reporter.expected_jobs(evidence, "o/r", "gate.yml", BASE, workflow, run=None)


def test_bind_job_inputs_preserves_non_string_values_in_lists():
    job = {"strategy": {"matrix": {"tags": ["a", {"nested": 1}, True]}}}
    bound = reporter.bind_job_inputs(job, {})
    assert bound["strategy"]["matrix"]["tags"] == ["a", {"nested": 1}, True]


def test_bind_job_inputs_rejects_non_string_input_for_scalar_placeholder():
    job = {"name": "lint ${{ inputs.flag }}"}
    with pytest.raises(reporter.UnknownEvidence, match="nonliteral job input"):
        reporter.bind_job_inputs(job, {"flag": ["true"]})


def test_fork_publisher_provenance_requires_publish_job():
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]
    fork["jobs"] = []
    assert (
        reporter.fork_publisher_provenance(
            packet["repo"],
            packet["head"],
            packet["statuses"][0],
            packet["runs"][0],
            fork,
        )
        is None
    )


def test_collect_fork_publishers_rejects_run_changed_mid_collection():
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]
    stale = fork["run"]
    mutated = dict(stale)
    mutated["conclusion"] = "failure"

    def transport(endpoint):
        if "/actions/workflows/pr-00-gate-fork-status.yml/runs?" in endpoint:
            return [{"total_count": 1, "workflow_runs": [stale]}]
        if "/attempts/3/jobs?" in endpoint:
            return [{"total_count": 1, "jobs": fork["jobs"]}]
        if endpoint.endswith("/check-suites/702"):
            return [fork["suite"]]
        if endpoint.endswith("/check-runs/703"):
            return [fork["checks"][0]]
        if endpoint.endswith("/actions/runs/701"):
            return [mutated]
        raise AssertionError(endpoint)

    evidence = reporter.Evidence(transport)
    evidence.content = lambda repo, path, ref: Path(__file__).parents[2].joinpath(path).read_bytes()
    evidence.job_receipts = lambda *a, **k: fork["receipts"]
    with pytest.raises(reporter.UnknownEvidence, match="changed during collection"):
        reporter.collect_fork_publishers(evidence, packet["repo"], packet["statuses"])


def test_legacy_python_matrix_binding_uses_audited_transcript(monkeypatch):
    evidence, workflow, job, run, inputs, _ = python_producer_fixture()
    producer = workflow["jobs"]["select-scope"]
    digest = hashlib.sha256(json.dumps(producer, sort_keys=True).encode()).hexdigest()
    helper = evidence.content("stranske/Workflows", "scripts/reusable_ci_scope.py", BASE)
    helper_digest = hashlib.sha256(helper).hexdigest()
    monkeypatch.setattr(reporter, "LEGACY_PRODUCER_SHA256", digest)
    monkeypatch.setattr(reporter, "LEGACY_HELPER_SHA256", helper_digest)
    run["jobs"][0]["steps"].insert(
        0,
        {"name": "Checkout Workflows helper", "conclusion": "success"},
    )
    evidence.job_log = lambda *a, **k: legacy_log_fixture()
    inputs = dict(inputs)
    inputs["python-versions"] = '["3.12", "3.13"]'
    bound = reporter.bind_python_matrix(
        evidence,
        "stranske/Workflows",
        ".github/workflows/reusable-10-ci-python.yml",
        workflow,
        job,
        "ci / ",
        run,
        inputs,
    )
    assert bound["strategy"]["matrix"] == {
        "include": [
            {"python-version": "3.12"},
            {"python-version": "3.13"},
        ]
    }
    assert run["matrix_evidence"][0]["receipt_source"] == "audited legacy step transcript"


def test_collect_marks_empty_workflow_directory_unknown():
    transport = fixture_transport()

    def wrapped(endpoint):
        if "/contents/.github/workflows?" in endpoint:
            return [[]]
        return transport(endpoint)

    result = reporter.collect(reporter.Evidence(wrapped), "o/r", 1, HEAD, "pull_request", "opened")
    assert any("workflow directory is empty" in item for item in result["unknown"])


def test_collect_surfaces_workflow_topology_errors_as_unknown():
    transport = fixture_transport()

    def wrapped(endpoint):
        if "/contents/.github/workflows/gate.yml?" in endpoint:
            raise reporter.UnknownEvidence("workflow unreadable")
        return transport(endpoint)

    result = reporter.collect(reporter.Evidence(wrapped), "o/r", 1, HEAD, "pull_request", "opened")
    assert any("gate.yml" in item for item in result["unknown"])


def test_event_applies_rejects_non_list_paths_ignore_filter():
    with pytest.raises(reporter.UnknownEvidence, match="invalid paths-ignore filter"):
        reporter.event_applies(
            {"on": {"pull_request": {"types": ["opened"], "paths-ignore": "docs/**"}}},
            "pull_request",
            "opened",
            "main",
            ["src/a.py"],
        )


def test_evidence_workflow_content_encoding_guard():
    evidence = reporter.Evidence(
        lambda _: [{"encoding": "base64", "content": base64.b64encode(b"x: 1\n").decode()}]
    )
    document = evidence.workflow("o/r", "child.yml", BASE)
    assert isinstance(document, dict)


def test_main_incumbent_transport_requires_presence_reporter(tmp_path, monkeypatch):
    output = tmp_path / "out.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_checks_reported.py",
            "--repo",
            "o/r",
            "--pr",
            "1",
            "--head",
            HEAD,
            "--event",
            "pull_request",
            "--action",
            "opened",
            "--output",
            str(output),
        ],
    )
    code = reporter.main()
    assert code == 2
    assert "requires --presence-reporter" in json.loads(output.read_text())["unknown"][0]


def test_evidence_content_decodes_base64_bytes():
    payload = base64.b64encode(b"hello").decode()
    evidence = reporter.Evidence(lambda _: [{"encoding": "base64", "content": payload}])
    assert evidence.content("o/r", "artifact.txt", BASE) == b"hello"


def test_bind_python_matrix_rejects_failed_legacy_helper_checkout(monkeypatch):
    evidence, workflow, job, run, inputs, _ = python_producer_fixture()
    producer = workflow["jobs"]["select-scope"]
    digest = hashlib.sha256(json.dumps(producer, sort_keys=True).encode()).hexdigest()
    helper_digest = hashlib.sha256(
        evidence.content("stranske/Workflows", "scripts/reusable_ci_scope.py", BASE)
    ).hexdigest()
    monkeypatch.setattr(reporter, "LEGACY_PRODUCER_SHA256", digest)
    monkeypatch.setattr(reporter, "LEGACY_HELPER_SHA256", helper_digest)
    run["jobs"][0]["steps"] = [
        {"name": "Checkout Workflows helper", "conclusion": "failure"},
        {"name": "Select Python version matrix", "conclusion": "success"},
    ]
    with pytest.raises(
        reporter.UnknownEvidence, match="legacy Python helper checkout did not complete"
    ):
        reporter.bind_python_matrix(
            evidence,
            "stranske/Workflows",
            ".github/workflows/reusable-10-ci-python.yml",
            workflow,
            job,
            "ci / ",
            run,
            inputs,
        )


def test_root_topology_equivalent_restores_pinned_workflows_ref():
    import copy

    pinned = "c" * 40
    base = {
        "on": {"pull_request": None},
        "jobs": {
            "ci": {
                "uses": "./.github/workflows/reusable-10-ci-python.yml",
                "with": {"workflows_ref": pinned},
            }
        },
    }
    head = copy.deepcopy(base)
    head["jobs"]["ci"]["with"]["workflows_ref"] = "${{ github.sha }}"
    assert reporter.root_topology_equivalent(base, head, ".github/workflows/pr-00-gate.yml")


def test_scenario_source_matrix_concatenates_constant_lists():
    script = "\n".join(
        [
            "python - <<'PY'",
            "matrix = ['selftest'] + ['compat']",
            "PY",
        ]
    )
    producer = {"steps": [{"name": "Select scenarios", "run": script}]}
    assert reporter.scenario_source_matrix(producer) == ["selftest", "compat"]


def test_scenario_source_matrix_reads_constant_dict_literals():
    script = "\n".join(
        [
            "python - <<'PY'",
            "matrix = {'a': 1, 'b': 2}",
            "PY",
        ]
    )
    producer = {"steps": [{"name": "Select scenarios", "run": script}]}
    assert reporter.scenario_source_matrix(producer) == {"a": 1, "b": 2}


def test_expected_jobs_rejects_duplicate_skipped_reusable_name():
    child = {"on": {"workflow_call": {}}, "jobs": {"test": {"name": "test"}}}
    evidence = reporter.Evidence(lambda _: [])
    evidence.workflow = lambda *a, **k: child
    root = {
        "jobs": {
            "plain": {"name": "call"},
            "reuse": {
                "name": "call",
                "uses": "o/r/.github/workflows/child.yml@main",
                "if": "false",
            },
        }
    }
    run = {
        "referenced_workflows": [{"path": "o/r/.github/workflows/child.yml@main", "sha": BASE}],
        "jobs": [{"name": "call", "conclusion": "skipped", "check_run_url": "url/1"}],
    }
    with pytest.raises(reporter.UnknownEvidence, match="duplicate expected job name"):
        reporter.expected_jobs(evidence, "o/r", "gate.yml", HEAD, root, run=run)


def test_expected_jobs_rejects_unparsed_external_uses():
    root = {
        "jobs": {
            "reuse": {
                "name": "call",
                "uses": "o/r/.github/workflows/child.yml",
            }
        }
    }
    with pytest.raises(reporter.UnknownEvidence, match="unpinned/dynamic reusable workflow"):
        reporter.expected_jobs(
            reporter.Evidence(lambda _: []), "o/r", "gate.yml", HEAD, root, run=None
        )


def test_fork_publisher_provenance_rejects_ambiguous_check_binding():
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]
    fork["checks"].append(dict(fork["checks"][0]))
    assert (
        reporter.fork_publisher_provenance(
            packet["repo"], HEAD, packet["statuses"][0], packet["runs"][0], fork
        )
        is None
    )


def test_fork_publisher_provenance_rejects_step_time_ordering():
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]
    fork["jobs"][0]["steps"][0]["started_at"] = "2026-10-06T22:30:05Z"
    assert (
        reporter.fork_publisher_provenance(
            packet["repo"], HEAD, packet["statuses"][0], packet["runs"][0], fork
        )
        is None
    )


def test_collect_fork_publishers_without_gate_context_returns_empty():
    assert reporter.collect_fork_publishers(reporter.Evidence(lambda _: []), "o/r", []) == []


def test_fork_publisher_provenance_rejects_missing_step_timestamps():
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]
    del fork["jobs"][0]["steps"][0]["started_at"]
    assert (
        reporter.fork_publisher_provenance(
            packet["repo"], HEAD, packet["statuses"][0], packet["runs"][0], fork
        )
        is None
    )


def test_collect_fork_publishers_rejects_unparseable_gate_status_date():
    packet = _contract.fork_status_packet()
    statuses = [dict(packet["statuses"][0], created_at="not-a-date")]
    with pytest.raises(reporter.UnknownEvidence, match="Gate status creation date unavailable"):
        reporter.collect_fork_publishers(reporter.Evidence(lambda _: []), packet["repo"], statuses)


def test_collect_fork_publishers_rejects_foreign_workflow_identity():
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]
    run = dict(fork["run"], path=".github/workflows/decoy.yml@main")

    def transport(endpoint):
        if "/actions/workflows/pr-00-gate-fork-status.yml/runs?" in endpoint:
            return [{"total_count": 1, "workflow_runs": [run]}]
        raise AssertionError(endpoint)

    with pytest.raises(reporter.UnknownEvidence, match="fork publisher run identity mismatch"):
        reporter.collect_fork_publishers(
            reporter.Evidence(transport), packet["repo"], packet["statuses"]
        )


def test_collect_fork_publishers_skips_incomplete_runs():
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]
    run = dict(fork["run"], status="in_progress", conclusion=None)

    def transport(endpoint):
        if "/actions/workflows/pr-00-gate-fork-status.yml/runs?" in endpoint:
            return [{"total_count": 1, "workflow_runs": [run]}]
        raise AssertionError(endpoint)

    assert (
        reporter.collect_fork_publishers(
            reporter.Evidence(transport), packet["repo"], packet["statuses"]
        )
        == []
    )


def test_collect_fork_publishers_skips_runs_outside_status_window():
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]
    run = dict(
        fork["run"],
        run_started_at="2026-10-06T23:00:00Z",
        updated_at="2026-10-06T23:05:00Z",
    )

    def transport(endpoint):
        if "/actions/workflows/pr-00-gate-fork-status.yml/runs?" in endpoint:
            return [{"total_count": 1, "workflow_runs": [run]}]
        raise AssertionError(endpoint)

    assert (
        reporter.collect_fork_publishers(
            reporter.Evidence(transport), packet["repo"], packet["statuses"]
        )
        == []
    )


def test_collect_fork_publishers_rejects_malformed_run_identity():
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]
    run = dict(fork["run"], run_attempt=0)

    def transport(endpoint):
        if "/actions/workflows/pr-00-gate-fork-status.yml/runs?" in endpoint:
            return [{"total_count": 1, "workflow_runs": [run]}]
        raise AssertionError(endpoint)

    with pytest.raises(
        reporter.UnknownEvidence, match="fork publisher run/attempt/source identity"
    ):
        reporter.collect_fork_publishers(
            reporter.Evidence(transport), packet["repo"], packet["statuses"]
        )


def test_collect_fork_publishers_skips_untrusted_workflow_bytes(monkeypatch):
    packet = _contract.fork_status_packet()
    fork = packet["fork_publishers"][0]

    def transport(endpoint):
        if "/actions/workflows/pr-00-gate-fork-status.yml/runs?" in endpoint:
            return [{"total_count": 1, "workflow_runs": [fork["run"]]}]
        raise AssertionError(endpoint)

    evidence = reporter.Evidence(transport)
    evidence.content = lambda *a, **k: b"not-the-audited-workflow"
    assert reporter.collect_fork_publishers(evidence, packet["repo"], packet["statuses"]) == []


def test_collect_rejects_stale_head_on_workflow_run_inventory():
    transport = fixture_transport()
    stale = {
        "id": 99,
        "workflow_id": 1,
        "event": "pull_request",
        "head_sha": BASE,
        "run_number": 1,
        "run_attempt": 1,
        "path": ".github/workflows/gate.yml",
        "check_suite_id": 1,
    }

    def wrapped(endpoint):
        if endpoint.endswith(f"/commits/{HEAD}/check-suites?per_page=100"):
            return [{"total_count": 1, "check_suites": [{"id": 1, "head_sha": HEAD}]}]
        if "/actions/runs?" in endpoint and "workflow_id=1" not in endpoint:
            return [{"total_count": 1, "workflow_runs": [stale]}]
        if endpoint.endswith("/actions/runs/99"):
            return [stale]
        return transport(endpoint)

    # Pin the inventory-level guard; collect() has a later head check with a shorter message.
    with pytest.raises(
        reporter.UnknownEvidence, match="Actions returned a run for a different head or event"
    ):
        reporter.collect(reporter.Evidence(wrapped), "o/r", 1, HEAD, "pull_request", "opened")


def test_collect_records_fork_publisher_discovery_errors():
    packet = _contract.fork_status_packet()
    fallback = _contract.status_collection_transport(packet)

    def transport(endpoint):
        if "/actions/workflows/pr-00-gate-fork-status.yml/runs?" in endpoint:
            raise reporter.UnknownEvidence("fork inventory unavailable")
        if endpoint.endswith("/pulls/1"):
            pr = fallback(endpoint)[0]
            pr["head"]["repo"] = {"full_name": "contributor/fork"}
            return [pr]
        return fallback(endpoint)

    result = reporter.collect(
        reporter.Evidence(transport),
        packet["repo"],
        1,
        HEAD,
        "pull_request",
        "synchronize",
    )
    assert any("fork inventory unavailable" in item for item in result["unknown"])


def test_main_native_gh_records_transport_digest(tmp_path, monkeypatch):
    output = tmp_path / "out.json"

    def fake_collect(evidence, repo, number, head, event, action):
        assert evidence.transport is reporter.native_gh_pages
        return {"verdict": "PASS", "unknown": []}

    monkeypatch.setattr(reporter, "collect", fake_collect)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_checks_reported.py",
            "--repo",
            "o/r",
            "--pr",
            "1",
            "--head",
            HEAD,
            "--event",
            "pull_request",
            "--action",
            "opened",
            "--transport",
            "native-gh",
            "--output",
            str(output),
        ],
    )
    assert reporter.main() == 0
    receipt = json.loads(output.read_text())
    assert receipt["transport"]["kind"] == "native-gh"
    assert (
        receipt["transport"]["sha256"]
        == hashlib.sha256(
            Path(__file__).parents[2].joinpath("scripts/check_checks_reported.py").read_bytes()
        ).hexdigest()
    )
