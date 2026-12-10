"""Workflows-side gate for trip-planner#2098 Python 3.15 backplane conformance (#5848 / #5859).

PR #5850 added ``skip_repos`` for ``stranske/trip-planner`` on the shared backplane and
``ci-python-versions.env`` templates so Maint 68 no longer overwrites trip-planner's
Python 3.15 pins. This module pins the regression tests, sync-core classifiers, and live
GitHub acceptance helpers named by #5859.
"""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import pytest
import yaml
from scripts import api_client, maint68_post_5850_gate, tp2098_named_gate
from scripts import sync_core_trip_planner_backplane_finding as tp2098_classifier
from scripts.consumer_sync import issue_5859_tp2098_sync_core_clearance as tp2098_clearance

REPO_ROOT = Path(__file__).resolve().parents[1]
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
    assert tp2098_clearance.cites_trip_planner_2098(body)
    assert tp2098_clearance.handoff_comment_still_cites_red_tp2098_job(body)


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
    assert tp2098_named_gate.source_is_post_fix(tp2098_named_gate.WORKFLOWS_5850_MERGE_SHA)
    assert not tp2098_named_gate.source_is_post_fix(tp2098_named_gate.PRE_REGENERATION_HEAD_SHA)


def test_regenerated_gate_model_clears_sync_core_classification() -> None:
    gate = tp2098_named_gate.Tp2098Python315Gate(
        pr_number=2098,
        head_sha="1a0be5285748782f8cc1c65c62ba8dec03b88d2b",
        source_sha=tp2098_named_gate.WORKFLOWS_5850_MERGE_SHA,
        check_run_id=1,
        conclusion="success",
        status="completed",
        sync_core_reports_finding=False,
        source_is_post_fix=True,
        pr_state="MERGED",
        skipped_shipment_paths_absent_from_diff=True,
    )
    assert gate.post_merge_acceptance_met
    assert not tp2098_named_gate.sync_core_should_report_tp2098_finding(gate)


def test_stale_head_keeps_sync_core_backplane_finding() -> None:
    red_log = (_FIXTURES / "python-315-red.joblog").read_text(encoding="utf-8")
    gate = tp2098_named_gate.Tp2098Python315Gate(
        pr_number=2098,
        head_sha=tp2098_named_gate.PRE_REGENERATION_HEAD_SHA,
        source_sha="ff420d410daabbac518f04642d76acb7646adf5d",
        check_run_id=tp2098_named_gate.TP2098_RED_PYTHON_315_JOB_ID,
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
    assert tp2098_named_gate.sync_core_should_report_tp2098_finding(gate)


def test_tp2098_failure_without_log_evidence_still_reports_finding() -> None:
    assert tp2098_named_gate._sync_core_reports_tp2098_finding(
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
    excerpt, known = tp2098_named_gate._python_315_job_log_excerpt(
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
def test_live_maint68_success_observed_after_workflows_5850_merge() -> None:
    state = maint68_post_5850_gate.fetch_maint68_post_5850_state()
    assert state.observed, (
        "expected at least one successful Maint 68 run after #5850 merge "
        f"({maint68_post_5850_gate.WORKFLOWS_5850_MERGED_AT})"
    )


@pytest.mark.slow
def test_live_tp2098_named_gate_matches_acceptance_state() -> None:
    gate = tp2098_named_gate.fetch_tp2098_python_315_gate()
    if gate.post_merge_acceptance_met:
        assert gate.python_315_named_gate_passed
        assert gate.skipped_shipment_paths_absent_from_diff is not False
        assert not gate.sync_core_reports_finding
        return
    if gate.head_sha.lower() == tp2098_named_gate.PRE_REGENERATION_HEAD_SHA.lower():
        red_log = (_FIXTURES / "python-315-red.joblog").read_text(encoding="utf-8")
        assert gate.conclusion == "failure"
        assert tp2098_classifier.reports_trip_planner_python_315_backplane_finding(red_log)
        assert gate.sync_core_reports_finding or gate.conclusion == "failure"
        return
    assert (
        gate.sync_core_reports_finding
        == tp2098_named_gate.sync_core_should_report_tp2098_finding(gate)
    )


@pytest.mark.slow
def test_live_tp2098_sync_core_clearance_matches_named_gate() -> None:
    payload = tp2098_clearance.assess_live_clearance()
    gate = tp2098_named_gate.fetch_tp2098_python_315_gate()
    assert payload["named_gate_cleared"] == gate.python_315_named_gate_passed
    assert payload["head_regenerated"] == gate.head_regenerated
    assert payload["sync_core_classifies_without_finding"] == (
        not tp2098_named_gate.sync_core_should_report_tp2098_finding(gate)
    )
    if gate.post_merge_acceptance_met:
        assert payload["live_acceptance_met"] is True
        assert payload["sync_core_reports_finding"] is False
