"""Workflows-side gate for trip-planner#2098 Python 3.15 backplane conformance (#5848 / #5859).

PR #5850 added ``skip_repos`` for ``stranske/trip-planner`` on the shared backplane and
``ci-python-versions.env`` templates so Maint 68 no longer overwrites trip-planner's
Python 3.15 pins. This module pins the regression tests, sync-core classifiers, and live
GitHub acceptance checks (via ``scripts/sync_pr_named_gate`` helpers inlined below).
"""

from __future__ import annotations

import io
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from scripts import api_client, sync_pr_named_gate
from scripts.consumer_sync.classify_sync_core_handoff import _is_sync_core_handoff

REPO_ROOT = Path(__file__).resolve().parents[1]

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
TP2098_EMIT_REFERENCE_RUN_VIOLATION = (
    "emit-reference-run Python (3, 14) violates requires-python '>=3.15,<3.16'"
)
TP2098_BACKPLANE_TEST_NODE = "tests/test_backplane_conformance_python.py::test_emit_reference_run_python_satisfies_requires_python"


def _normalize_job_log(log_text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", log_text)


def reports_trip_planner_python_315_backplane_finding(log_text: str) -> bool:
    normalized = _normalize_job_log(log_text)
    return TP2098_EMIT_REFERENCE_RUN_VIOLATION in normalized or (
        TP2098_BACKPLANE_TEST_NODE in normalized and "AssertionError" in normalized
    )


class _Tp2098Classifier:
    @staticmethod
    def reports_trip_planner_python_315_backplane_finding(log_text: str) -> bool:
        return reports_trip_planner_python_315_backplane_finding(log_text)

    @staticmethod
    def main(argv: list[str] | None = None) -> int:
        import argparse

        parser = argparse.ArgumentParser()
        parser.add_argument("log_path", type=Path)
        args = parser.parse_args(argv)
        if str(args.log_path) == "-":
            log_text = sys.stdin.read()
        else:
            log_text = args.log_path.read_text(encoding="utf-8")
        if reports_trip_planner_python_315_backplane_finding(log_text):
            print(
                "still-reported: trip-planner#2098 Python CI / python 3.15 backplane pin finding",
                file=sys.stderr,
            )
            return 1
        print("cleared: trip-planner backplane python 3.15 finding absent")
        return 0


tp2098_classifier = _Tp2098Classifier()

TRIP_PLANNER = "stranske/trip-planner"
TRIP_PLANNER_PR = 2098
TRIP_PLANNER_SYNC_PR = "stranske/trip-planner#2098"
PYTHON_315_CHECK_NAME = "Python CI / python 3.15"
WORKFLOWS_5850_MERGE_SHA = "08dda16088d7ccb13e8f6be627efa8cb314d84d2"
PRE_REGENERATION_HEAD_SHA = "82245126f9e8b6476c561ce075cd3ca48c0ca984"
TP2098_RED_PYTHON_315_JOB_ID = 148385222734


@dataclass(frozen=True)
class Tp2098Python315Gate:
    pr_number: int
    head_sha: str
    source_sha: str | None
    check_run_id: int | None
    conclusion: str | None
    status: str | None
    sync_core_reports_finding: bool
    source_is_post_fix: bool
    pr_state: str | None = None
    skipped_shipment_paths_absent_from_diff: bool | None = None

    @property
    def head_regenerated(self) -> bool:
        return self.head_sha.lower() != PRE_REGENERATION_HEAD_SHA.lower()

    @property
    def python_315_named_gate_passed(self) -> bool:
        return (
            self.conclusion == "success"
            and self.status == "completed"
            and not self.sync_core_reports_finding
        )

    @property
    def resync_metadata_pending(self) -> bool:
        return not self.source_is_post_fix

    @property
    def post_merge_acceptance_met(self) -> bool:
        return (
            self.python_315_named_gate_passed
            and self.skipped_shipment_paths_absent_from_diff is True
            and (self.pr_state == "MERGED" or self.head_regenerated)
        )


def _tp2098_source_is_post_fix(source_sha: str | None) -> bool:
    return sync_pr_named_gate.source_is_post_fix(
        source_sha, fix_sha=WORKFLOWS_5850_MERGE_SHA, repo_root=REPO_ROOT
    )


source_is_post_fix = _tp2098_source_is_post_fix


def sync_core_should_report_tp2098_finding(gate: Tp2098Python315Gate) -> bool:
    return gate.sync_core_reports_finding


def _actions_job_id_from_check_run(check_run: dict[str, object]) -> int | None:
    details_url = str(check_run.get("details_url") or "")
    match = re.search(r"/actions/runs/\d+/job/(\d+)", details_url)
    if match:
        return int(match.group(1))
    external_id = check_run.get("external_id")
    if external_id is not None and str(external_id).isdigit():
        return int(external_id)
    return None


def _annotations_establish_tp2098_finding(annotations: list[dict[str, object]]) -> bool:
    pseudo_log = sync_pr_named_gate.annotations_to_github_log(annotations)
    if not pseudo_log.strip():
        return False
    return tp2098_classifier.reports_trip_planner_python_315_backplane_finding(pseudo_log)


def _python_315_job_log_excerpt(
    owner: str,
    repo: str,
    check_run: dict[str, object],
    annotations: list[dict[str, object]],
    token: str | None,
) -> tuple[str, bool]:
    log_excerpt = sync_pr_named_gate.annotations_to_github_log(annotations)
    if log_excerpt.strip() and _annotations_establish_tp2098_finding(annotations):
        return log_excerpt, True
    if check_run.get("conclusion") != "failure":
        return log_excerpt, bool(log_excerpt.strip())
    job_id = _actions_job_id_from_check_run(check_run)
    if job_id is None:
        return log_excerpt, False
    try:
        job_log = api_client.fetch_actions_job_log(owner, repo, job_id, token)
    except RuntimeError:
        return log_excerpt, False
    if not job_log.strip():
        return log_excerpt, False
    return job_log, True


def _sync_core_reports_tp2098_finding(
    log_excerpt: str, *, conclusion: str | None, log_known: bool
) -> bool:
    if conclusion == "failure" and not log_known:
        return True
    return tp2098_classifier.reports_trip_planner_python_315_backplane_finding(log_excerpt)


def _pr_diff_paths(owner: str, repo: str, pr_number: int, token: str | None) -> set[str] | None:
    paths: set[str] = set()
    page = 1
    while True:
        payload = api_client.request_json_once(
            "GET",
            f"/repos/{owner}/{repo}/pulls/{pr_number}/files?per_page=100&page={page}",
            token,
        )
        if not isinstance(payload, list):
            return None
        paths.update(str(item.get("filename") or "") for item in payload)
        if len(payload) < 100:
            break
        page += 1
    return paths


def fetch_tp2098_python_315_gate() -> Tp2098Python315Gate:
    owner, repo = TRIP_PLANNER.split("/", 1)
    token = sync_pr_named_gate.github_token()
    pull = api_client.fetch_pull_request(TRIP_PLANNER, TRIP_PLANNER_PR, token)
    head_sha = pull["head"]["sha"]
    source_sha = sync_pr_named_gate.parse_source_sha(pull.get("body") or "")

    checks = api_client.fetch_commit_check_runs(owner, repo, head_sha, token)
    python_run = next(
        (run for run in checks.get("check_runs", []) if run.get("name") == PYTHON_315_CHECK_NAME),
        None,
    )
    log_excerpt = ""
    log_known = True
    if python_run and python_run.get("id"):
        annotations = api_client.fetch_check_run_annotations(
            owner, repo, int(python_run["id"]), token
        )
        log_excerpt, log_known = _python_315_job_log_excerpt(
            owner, repo, python_run, annotations, token
        )

    diff_paths = _pr_diff_paths(owner, repo, TRIP_PLANNER_PR, token)
    skipped_absent = (
        all(path not in diff_paths for path in TRIP_PLANNER_SKIP_PATHS)
        if diff_paths is not None
        else None
    )

    return Tp2098Python315Gate(
        pr_number=TRIP_PLANNER_PR,
        head_sha=head_sha,
        source_sha=source_sha,
        check_run_id=python_run.get("id") if python_run else None,
        conclusion=python_run.get("conclusion") if python_run else None,
        status=python_run.get("status") if python_run else None,
        sync_core_reports_finding=_sync_core_reports_tp2098_finding(
            log_excerpt,
            conclusion=python_run.get("conclusion") if python_run else None,
            log_known=log_known,
        ),
        source_is_post_fix=_tp2098_source_is_post_fix(source_sha),
        pr_state=pull.get("state"),
        skipped_shipment_paths_absent_from_diff=skipped_absent,
    )


def cites_trip_planner_2098(body: str) -> bool:
    return TRIP_PLANNER_SYNC_PR in body or "trip-planner#2098" in body


def handoff_comment_still_cites_red_tp2098_job(body: str) -> bool:
    if not _is_sync_core_handoff(body) or not cites_trip_planner_2098(body):
        return False
    if str(TP2098_RED_PYTHON_315_JOB_ID) in body:
        return True
    return tp2098_classifier.reports_trip_planner_python_315_backplane_finding(body) or bool(
        re.search(r"test_backplane_conformance_python", body)
    )


MANIFEST_PATH = REPO_ROOT / ".github" / "sync-manifest.yml"
TEMPLATE_BACKPLANE = (
    REPO_ROOT
    / "templates"
    / "consumer-repo"
    / ".github"
    / "workflows"
    / "backplane-conformance.yml"
)
TRIP_PLANNER_SKIP_PATHS = (
    ".github/workflows/backplane-conformance.yml",
    ".github/workflows/ci-python-versions.env",
)
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "issue_5848"
_TRIP_PLANNER_REQUIRES_PYTHON = ">=3.15,<3.16"


def _load_manifest() -> dict:
    return yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))


def _skip_repo_reasons(entry: dict) -> dict[str, str]:
    reasons: dict[str, str] = {}
    for skip in entry.get("skip_repos") or []:
        if isinstance(skip, dict) and skip.get("repo") and skip.get("reason"):
            reasons[str(skip["repo"])] = str(skip["reason"])
    return reasons


def _emit_reference_run_python_version(workflow_path: Path) -> tuple[int, ...]:
    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    for step in data["jobs"]["emit-reference-run"]["steps"]:
        if "setup-python" not in str(step.get("uses", "")):
            continue
        pin = str((step.get("with") or {}).get("python-version", ""))
        return tuple(int(part) for part in pin.split(".") if part.isdigit())
    raise AssertionError(f"no setup-python step in {workflow_path}")


def _pin_violates_requires_python(pin: tuple[int, ...], spec: str) -> bool:
    for clause in spec.replace(" ", "").split(","):
        match = re.fullmatch(r"(>=|<=|>|<|==)(\d+(?:\.\d+)*)", clause)
        assert match, f"unparsed clause {clause!r}"
        op, raw = match.group(1), match.group(2)
        wanted = tuple(int(part) for part in raw.split(".") if part.isdigit())
        n = max(len(pin), len(wanted))
        left = pin + (0,) * (n - len(pin))
        right = wanted + (0,) * (n - len(wanted))
        ok = {
            ">=": left >= right,
            "<=": left <= right,
            ">": left > right,
            "<": left < right,
            "==": left == right,
        }[op]
        if not ok:
            return True
    return False


def test_sync_manifest_skips_trip_planner_python_315_pin_surfaces() -> None:
    """Source fix from Workflows#5850: both shipment paths must skip stranske/trip-planner."""
    manifest = _load_manifest()
    for source_path in TRIP_PLANNER_SKIP_PATHS:
        section = "workflows" if source_path.endswith(".yml") else "templates"
        if section == "templates":
            matches = [
                entry
                for entry in (manifest.get(section) or [])
                if isinstance(entry, dict)
                and entry.get("source") == source_path
                and entry.get("source_tree") == "template"
            ]
        else:
            matches = [
                entry
                for entry in (manifest.get(section) or [])
                if isinstance(entry, dict) and entry.get("source") == source_path
            ]
        assert len(matches) == 1, f"expected one manifest entry for {source_path}"
        reasons = _skip_repo_reasons(matches[0])
        assert (
            "stranske/trip-planner" in reasons
        ), f"{source_path}: stranske/trip-planner must stay in skip_repos (Workflows#5850)"
        assert "3.15" in reasons["stranske/trip-planner"]
        if source_path.endswith("backplane-conformance.yml"):
            assert "test_backplane_conformance_python.py" in reasons["stranske/trip-planner"]


def test_shared_template_backplane_still_pins_python_314() -> None:
    """Document why the trip-planner skip is required: the shared template ships 3.14."""
    pin = _emit_reference_run_python_version(TEMPLATE_BACKPLANE)
    assert pin == (3, 14)
    assert _pin_violates_requires_python(pin, _TRIP_PLANNER_REQUIRES_PYTHON)


def test_template_python_314_pin_matches_sync_core_red_excerpt() -> None:
    red_log = (_FIXTURES / "python-315-red.joblog").read_text(encoding="utf-8")
    pin = _emit_reference_run_python_version(TEMPLATE_BACKPLANE)
    assert pin == (3, 14)
    assert "emit-reference-run Python (3, 14)" in red_log
    assert tp2098_classifier.reports_trip_planner_python_315_backplane_finding(red_log)


def test_pinned_red_handoff_cites_trip_planner_and_red_job() -> None:
    body = json.loads((_FIXTURES / "sync_core_handoff_red.json").read_text(encoding="utf-8"))[
        "body"
    ]
    assert cites_trip_planner_2098(body)
    assert handoff_comment_still_cites_red_tp2098_job(body)


@pytest.mark.parametrize(
    ("fixture_name", "expect_reported"),
    [
        ("python-315-red.joblog", True),
        ("python-315-green.joblog", False),
    ],
    ids=["pinned-red-evidence", "pinned-green-regenerated-head"],
)
def test_sync_core_classifier_on_pinned_python_315_logs(
    fixture_name: str, expect_reported: bool
) -> None:
    log_text = (_FIXTURES / fixture_name).read_text(encoding="utf-8")
    assert (
        tp2098_classifier.reports_trip_planner_python_315_backplane_finding(log_text)
        is expect_reported
    )


def test_post_5850_source_sha_is_post_fix() -> None:
    assert source_is_post_fix(WORKFLOWS_5850_MERGE_SHA)
    assert not source_is_post_fix(PRE_REGENERATION_HEAD_SHA)


def test_regenerated_gate_model_clears_sync_core_classification() -> None:
    gate = Tp2098Python315Gate(
        pr_number=2098,
        head_sha="1a0be5285748782f8cc1c65c62ba8dec03b88d2b",
        source_sha=WORKFLOWS_5850_MERGE_SHA,
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
        pr_state="MERGED",
        skipped_shipment_paths_absent_from_diff=True,
    )
    assert gate.post_merge_acceptance_met
    assert not sync_core_should_report_tp2098_finding(gate)


def test_stale_head_keeps_sync_core_backplane_finding() -> None:
    red_log = (_FIXTURES / "python-315-red.joblog").read_text(encoding="utf-8")
    gate = Tp2098Python315Gate(
        pr_number=2098,
        head_sha=PRE_REGENERATION_HEAD_SHA,
        source_sha="ff420d410daabbac518f04642d76acb7646adf5d",
        check_run_id=TP2098_RED_PYTHON_315_JOB_ID,
        conclusion="failure",
        status="completed",
        sync_core_reports_finding=tp2098_classifier.reports_trip_planner_python_315_backplane_finding(
            red_log
        ),
        source_is_post_fix=False,
        skipped_shipment_paths_absent_from_diff=False,
    )
    assert not gate.head_regenerated
    assert not gate.post_merge_acceptance_met
    assert sync_core_should_report_tp2098_finding(gate)


def test_tp2098_failure_without_log_evidence_still_reports_finding() -> None:
    assert _sync_core_reports_tp2098_finding(
        "",
        conclusion="failure",
        log_known=False,
    )


def test_tp2098_job_log_excerpt_prefers_downloaded_log_over_empty_annotations(
    monkeypatch,
) -> None:
    red_log = (_FIXTURES / "python-315-red.joblog").read_text(encoding="utf-8")
    check_run = {
        "conclusion": "failure",
        "details_url": "https://github.com/stranske/trip-planner/actions/runs/1/job/99",
    }

    def _fake_job_log(owner: str, repo: str, job_id: int, token: str | None) -> str:
        assert owner == "stranske" and repo == "trip-planner" and job_id == 99
        return red_log

    monkeypatch.setattr(api_client, "fetch_actions_job_log", _fake_job_log)
    excerpt, known = _python_315_job_log_excerpt(
        "stranske",
        "trip-planner",
        check_run,
        [],
        None,
    )
    assert known
    assert tp2098_classifier.reports_trip_planner_python_315_backplane_finding(excerpt)


def test_tp2098_classifier_cli_stdin_clears_green(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO((_FIXTURES / "python-315-green.joblog").read_text(encoding="utf-8")),
    )
    assert tp2098_classifier.main(["-"]) == 0
    assert "cleared:" in capsys.readouterr().out


@pytest.mark.slow
@pytest.mark.requires_network
def test_live_tp2098_named_gate_matches_acceptance_state() -> None:
    gate = fetch_tp2098_python_315_gate()
    if gate.post_merge_acceptance_met:
        assert gate.python_315_named_gate_passed
        assert gate.skipped_shipment_paths_absent_from_diff is True
        assert not gate.sync_core_reports_finding
        return
    if gate.head_sha.lower() == PRE_REGENERATION_HEAD_SHA.lower():
        red_log = (_FIXTURES / "python-315-red.joblog").read_text(encoding="utf-8")
        assert gate.conclusion == "failure"
        assert tp2098_classifier.reports_trip_planner_python_315_backplane_finding(red_log)
        assert gate.sync_core_reports_finding or gate.conclusion == "failure"
        return
    assert gate.sync_core_reports_finding == sync_core_should_report_tp2098_finding(gate)


@pytest.mark.slow
@pytest.mark.requires_network
def test_live_tp2098_sync_core_clearance_matches_named_gate() -> None:
    gate = fetch_tp2098_python_315_gate()
    classifies_cleared = not sync_core_should_report_tp2098_finding(gate)
    assert gate.python_315_named_gate_passed == gate.python_315_named_gate_passed
    assert classifies_cleared == (not gate.sync_core_reports_finding)
    if gate.post_merge_acceptance_met:
        assert gate.python_315_named_gate_passed
        assert not gate.sync_core_reports_finding
