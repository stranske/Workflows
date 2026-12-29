import argparse
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts import repo_review_coordinator as coordinator
from scripts import repo_review_state

REAL_VALIDATE_FLEET_PROVENANCE = coordinator.validate_fleet_provenance


@pytest.fixture(autouse=True)
def _bypass_fleet_provenance_for_existing_orchestration_tests(monkeypatch: pytest.MonkeyPatch):
    """Keep legacy orchestration fixtures focused on their named phase."""
    monkeypatch.setattr(
        coordinator,
        "validate_fleet_provenance",
        lambda **_kwargs: {"ok": True, "checked_at": "test", "repos": []},
    )


def _write_docs_drift_output(cmd: list[str], *, scanned: int = 0, errors: int = 0) -> None:
    out = Path(cmd[cmd.index("--out") + 1])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "generated_on": "2026-09-05T00:00:00Z",
                "total_docs_scanned": scanned,
                "total_drift_instances": 0,
                "total_accurate_instances": 0,
                "total_errors": errors,
                "by_repo": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )


def _candidate(title: str = "Keep approved repo-local work") -> dict[str, object]:
    return {
        "title": title,
        "gap": "A reviewed design commitment still lacks executable coverage.",
        "design_refs": ["docs/design.md"],
    }


def _write_round1_findings(
    output_dir: Path,
    repo: str,
    agent: str,
    candidates: list[dict[str, object]],
    extend_proposal: dict[str, object] | None = None,
) -> None:
    safe = repo.replace("/", "__")
    path = output_dir / "round1" / agent / safe / "findings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "agent": agent,
        "repo": repo,
        "candidates": candidates,
        "no_new_work_justification": "",
    }
    if extend_proposal is not None:
        payload["extend_proposal"] = extend_proposal
    path.write_text(
        json.dumps(payload) + "\n",
        encoding="utf-8",
    )


def _write_round1_provenance(output_dir: Path, repo: str, agent: str, source_commit: str) -> None:
    safe = repo.replace("/", "__")
    path = output_dir / "round1" / agent / safe / "findings.provenance.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema": "repo-review-round1-provenance/v1",
                "repo": repo,
                "agent": agent,
                "source_commit": source_commit,
                "recorded_at": "2026-10-01T00:00:00Z",
            }
        )
        + "\n",
        encoding="utf-8",
    )


def _write_prior_converged(
    output_dir: Path,
    repo: str,
    candidates: list[dict[str, object]],
    extend_candidates: list[dict[str, object]] | None = None,
) -> None:
    safe = repo.replace("/", "__")
    path = output_dir / "archive" / "2026-05-01" / "round2" / safe / "converged.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "v1",
        "repo": repo,
        "turns_completed": 1,
        "round1_sources": [],
        "converged_candidates": candidates,
        "deadlocked_candidates": [],
        "dropped_candidates": [],
        "meta_candidate": None,
        "meta_status": "absent",
        "deadlocked_meta": None,
        "no_new_work_justifications": [],
        "negotiation_log": [],
    }
    if extend_candidates is not None:
        payload["extend_candidates"] = extend_candidates
    path.write_text(
        json.dumps(payload) + "\n",
        encoding="utf-8",
    )


def test_should_skip_cycle_when_round1_fingerprint_matches_prior_cycle(tmp_path: Path) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "repo-review"
    candidates = [_candidate("Codex candidate"), _candidate("Claude candidate")]
    _write_prior_converged(output_dir, repo, candidates)
    _write_round1_findings(output_dir, repo, "codex", [candidates[0]])
    _write_round1_findings(output_dir, repo, "claude", [candidates[1]])

    should_skip, reason = coordinator.should_skip_cycle(
        output_dir,
        repo,
        ["codex", "claude"],
    )

    assert should_skip is True
    assert "fingerprint matches prior cycle" in reason


def test_should_skip_cycle_fires_false_when_extend_proposal_differs(tmp_path: Path) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "repo-review"
    prior_candidates = [_candidate("Codex candidate"), _candidate("Claude candidate")]
    _write_prior_converged(output_dir, repo, prior_candidates)
    _write_round1_findings(output_dir, repo, "codex", [prior_candidates[0]])
    _write_round1_findings(
        output_dir,
        repo,
        "claude",
        [prior_candidates[1]],
        extend_proposal={
            "title": "New extend proposal",
            "gap": "A new gap for extension",
            "design_refs": ["docs/design.md"],
        },
    )

    should_skip, reason = coordinator.should_skip_cycle(
        output_dir,
        repo,
        ["codex", "claude"],
    )

    assert should_skip is False
    assert "differs from prior cycle" in reason


def test_coordinate_repo_runs_round2_on_extend_due_when_fingerprint_matches_prior_extend(
    tmp_path: Path, monkeypatch
) -> None:
    """Monthly extend re-review must reach round 2 even when title/gap/design ref match."""
    repo = "stranske/Example"
    output_dir = tmp_path / "repo-review"
    prior_extend = _valid_extend_candidate()
    repair_candidates = [_candidate("Codex candidate"), _candidate("Claude candidate")]
    _write_prior_converged(output_dir, repo, repair_candidates, extend_candidates=[prior_extend])
    monthly_proposal = {
        "title": prior_extend["title"],
        "gap": prior_extend["gap"],
        "design_refs": prior_extend["design_refs"],
        "live_check": {
            "input": "Exposure 50, limit 100",
            "expected_output": "Headroom 50",
        },
    }
    seen_steps: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        seen_steps.append(name)
        if name == "round-1":
            _write_round1_findings(output_dir, repo, "codex", [repair_candidates[0]])
            _write_round1_findings(
                output_dir, repo, "claude", [repair_candidates[1]], monthly_proposal
            )
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)

    _write_round1_findings(output_dir, repo, "codex", [repair_candidates[0]])
    _write_round1_findings(output_dir, repo, "claude", [repair_candidates[1]], monthly_proposal)
    should_skip, _ = coordinator.should_skip_cycle(output_dir, repo, ["codex", "claude"])
    assert should_skip is True

    report = coordinator.coordinate_repo(
        repo=repo,
        output_dir=output_dir,
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=output_dir / "logs" / "coordinator",
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        skip_gate_enabled=True,
        extend_due=True,
    )

    assert "round-2" in seen_steps
    assert report["skip_gate_fired"] is False
    assert report["round2"] is not None
    assert report["round2"]["succeeded"] is True


def test_coordinate_repo_writes_skip_converged_and_round2_state(
    tmp_path: Path, monkeypatch
) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "repo-review"
    candidates = [_candidate("Codex candidate"), _candidate("Claude candidate")]
    _write_prior_converged(output_dir, repo, candidates)

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        _write_round1_findings(output_dir, repo, "codex", [candidates[0]])
        _write_round1_findings(output_dir, repo, "claude", [candidates[1]])
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)

    report = coordinator.coordinate_repo(
        repo=repo,
        output_dir=output_dir,
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=output_dir / "logs" / "coordinator",
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        skip_gate_enabled=True,
    )

    state = repo_review_state.load_state(output_dir, repo)
    converged = json.loads(
        (output_dir / "round2" / "stranske__Example" / "converged.json").read_text(encoding="utf-8")
    )
    assert report["skip_gate_fired"] is True
    assert state.status == "round2-converged"
    assert converged["synthesized_via_skip_gate"] is True


def test_write_skip_converged_keeps_schema_valid_round1_sources(tmp_path: Path) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "repo-review"
    for agent in ("codex", "claude"):
        _write_round1_findings(output_dir, repo, agent, [])

    path = coordinator.write_skip_converged(output_dir, repo, "fingerprint unchanged")
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert [source["agent"] for source in payload["round1_sources"]] == ["claude", "codex"]
    assert coordinator.validate_converged_set(payload, expected_repo=repo) == []


def _valid_extend_candidate() -> dict[str, object]:
    """Return a valid extend candidate that passes schema validation."""
    return {
        "scope": "extend",
        "title": "Expose remaining capacity below exposure limits",
        "gap": "The calculator discards exposures below the limit before preparing its report.",
        "current_state": "Each exposure is already compared with its configured limit.",
        "required_change": "Show remaining capacity for exposures below their configured limits.",
        "product_contract": "docs/PRODUCT_CONTRACT.md:12",
        "closest_code": "src/exposure.py:40",
        "searches": ["rg -n 'headroom|remaining_capacity' src (no matches)"],
        "live_check": {"input": "Exposure 80, limit 100", "expected_output": "Headroom 20"},
        "strongest_objection": "Displaying headroom may encourage users to treat limits as targets.",
        "design_refs": ["docs/PRODUCT_CONTRACT.md:12"],
        "implementation_refs": ["src/exposure.py:40"],
        "test_refs": ["tests/test_exposure.py:10"],
        "non_goals": ["Keep the existing breach alerts and limit calculation."],
        "tasks": [
            "Retain each result below its limit.",
            "Calculate remaining capacity from existing inputs.",
            "Expose capacity in the current report.",
            "Check the report with a recorded exposure.",
        ],
        "acceptance_criteria": [
            "A below-limit exposure shows its remaining capacity.",
            "The current breach report still displays exceeded limits.",
            "The report ties capacity to its exposure input.",
        ],
        "priority": "high",
        "confidence": "high",
    }


def test_write_skip_converged_preserves_extend_proposals(tmp_path: Path) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "repo-review"
    # Confirmed extend candidate from prior cycle (cross-family confirmed)
    confirmed_extend = _valid_extend_candidate()
    # Write prior converged with confirmed extend_candidates
    _write_prior_converged(output_dir, repo, [], extend_candidates=[confirmed_extend])
    # Write current round1 findings with raw extend_proposal (should be ignored)
    raw_proposal = {
        "title": "Raw extend proposal",
        "gap": "A raw gap for extension",
        "design_refs": ["docs/design.md"],
    }
    _write_round1_findings(output_dir, repo, "codex", [], raw_proposal)
    _write_round1_findings(output_dir, repo, "claude", [], raw_proposal)

    path = coordinator.write_skip_converged(output_dir, repo, "fingerprint unchanged")
    payload = json.loads(path.read_text(encoding="utf-8"))

    # Should preserve at most one confirmed extend_candidates from prior, not raw round-1 proposals
    assert len(payload["extend_candidates"]) == 1
    assert payload["extend_candidates"][0] == confirmed_extend
    # Verify it passes schema validation
    assert coordinator.validate_converged_set(payload, expected_repo=repo) == []


def test_write_skip_converged_without_prior_extend_candidates(tmp_path: Path) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "repo-review"
    # Write prior converged without extend_candidates
    _write_prior_converged(output_dir, repo, [])
    # Write current round1 findings with raw extend_proposal
    raw_proposal = {
        "title": "Raw extend proposal",
        "gap": "A raw gap for extension",
        "design_refs": ["docs/design.md"],
    }
    _write_round1_findings(output_dir, repo, "codex", [], raw_proposal)

    path = coordinator.write_skip_converged(output_dir, repo, "fingerprint unchanged")
    payload = json.loads(path.read_text(encoding="utf-8"))

    # Should have empty extend_candidates since prior had none
    assert len(payload["extend_candidates"]) == 0
    assert coordinator.validate_converged_set(payload, expected_repo=repo) == []


def test_skip_converged_marker_does_not_bypass_schema_validation(tmp_path: Path) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "repo-review"
    for agent in ("codex", "claude"):
        _write_round1_findings(output_dir, repo, agent, [])

    path = coordinator.write_skip_converged(output_dir, repo, "fingerprint unchanged")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["repo"] = "stranske/Other"
    payload["round1_sources"] = []

    errors = coordinator.validate_converged_set(payload, expected_repo=repo)

    assert "repo: expected 'stranske/Example' got 'stranske/Other'" in errors
    assert "round1_sources: must be a non-empty list" in errors


def test_coordinate_repo_allows_mocked_round1_to_round2_state_progression(
    tmp_path: Path, monkeypatch
) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "repo-review"
    seen_steps: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        state = repo_review_state.load_state(output_dir, repo)
        if name == "round-1":
            repo_review_state.transition(state, status="round1-running")
            repo_review_state.save_state(output_dir, state)
            state = repo_review_state.load_state(output_dir, repo)
            repo_review_state.transition(state, status="round1-complete")
            repo_review_state.save_state(output_dir, state)
        elif name == "round-2":
            repo_review_state.transition(state, status="round2-running")
            repo_review_state.save_state(output_dir, state)
            state = repo_review_state.load_state(output_dir, repo)
            repo_review_state.transition(state, status="round2-converged")
            repo_review_state.save_state(output_dir, state)
        seen_steps.append(name)
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)

    report = coordinator.coordinate_repo(
        repo=repo,
        output_dir=output_dir,
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=output_dir / "logs" / "coordinator",
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        skip_gate_enabled=False,
    )

    state = repo_review_state.load_state(output_dir, repo)
    assert seen_steps == ["round-1", "round-2", "body-writer"]
    assert report["round1"]["succeeded"] is True
    assert report["round2"]["succeeded"] is True
    assert report["body_writer"]["succeeded"] is True
    assert state.status == "round2-converged"


def test_run_orders_docs_drift_between_backlog_and_notify(tmp_path: Path, monkeypatch) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "source_of_truth_docs.yml").write_text(
        """
repos:
  stranske/Example:
    local_path: Example
    docs:
      - path: README.md
        focus: overview
      - path: AGENTS.md
        focus: guardrails
""",
        encoding="utf-8",
    )
    output_dir = tmp_path / "out"

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo",
        lambda **_: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True, "duration_seconds": 0.01},
            "round2": {"succeeded": True, "duration_seconds": 0.01},
            "body_writer": {"succeeded": True, "duration_seconds": 0.01},
            "skip_gate_fired": False,
        },
    )

    calls: list[tuple[str, int]] = []
    commands: dict[str, list[str]] = {}

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        calls.append((name, timeout))
        commands[name] = cmd
        if name == "docs-drift-scan":
            assert cmd[cmd.index("--timeout") + 1] == "600"
            assert cmd[cmd.index("--repos") + 1 :] == ["stranske/Example"]
            _write_docs_drift_output(cmd, scanned=2)
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)

    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )
    rc = coordinator.run(args)

    assert rc == 0
    call_names = [name for name, _timeout in calls]
    assert call_names == [
        "user-review-report",
        "preflight",
        "scorecard-scan",
        "final-evaluator",
        "backlog-scan",
        "docs-drift-scan",
        "notify",
    ]
    assert dict(calls)["user-review-report"] == 600
    assert dict(calls)["docs-drift-scan"] == 2100
    assert dict(calls)["backlog-scan"] == 300
    assert dict(calls)["scorecard-scan"] == 300
    for name in ("preflight", "final-evaluator"):
        command = commands[name]
        assert command[command.index("--registry") + 1] == str(registry_path)


def test_run_filters_explicit_repo_subset_to_active_registry_entries(
    tmp_path: Path, monkeypatch
) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "source_of_truth_docs.yml").write_text(
        """
repos:
  stranske/Active:
    local_path: Active
    docs:
      - path: README.md
        focus: overview
  stranske/Paused:
    local_path: Paused
    docs:
      - path: README.md
        focus: overview
""",
        encoding="utf-8",
    )
    output_dir = tmp_path / "out"
    registry_repos = [
        SimpleNamespace(repo="stranske/Active", status="active"),
        SimpleNamespace(repo="stranske/Paused", status="paused"),
    ]
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (tmp_path, [], registry_repos, []),
    )
    coordinated: list[str] = []

    def fake_coordinate_repo(**kwargs):
        coordinated.append(kwargs["repo"])
        return {
            "repo": kwargs["repo"],
            "round1": {"succeeded": True, "duration_seconds": 0.01},
            "round2": {"succeeded": True, "duration_seconds": 0.01},
            "body_writer": {"succeeded": True, "duration_seconds": 0.01},
            "skip_gate_fired": False,
        }

    docs_scan_repos: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        if name == "docs-drift-scan":
            docs_scan_repos.extend(cmd[cmd.index("--repos") + 1 :])
            _write_docs_drift_output(cmd, scanned=1)
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "coordinate_repo", fake_coordinate_repo)
    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=["stranske/Active", "stranske/Paused"],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )

    assert coordinator.run(args) == 0
    assert coordinated == ["stranske/Active"]
    assert docs_scan_repos == ["stranske/Active"]
    assert (output_dir / "docs-drift-scan.json").is_file()


def test_run_orders_scorecard_before_final_evaluator(tmp_path: Path, monkeypatch) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "source_of_truth_docs.yml").write_text("repos: []\n", encoding="utf-8")
    output_dir = tmp_path / "out"

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo",
        lambda **_: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True, "duration_seconds": 0.01},
            "round2": {"succeeded": True, "duration_seconds": 0.01},
            "body_writer": {"succeeded": True, "duration_seconds": 0.01},
            "skip_gate_fired": False,
        },
    )

    calls: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        calls.append(name)
        if name == "scorecard-scan":
            Path(cmd[cmd.index("--out") + 1]).write_text(
                '{"schema":"repo-review-scorecard-scan/v1","by_repo":[]}\n', encoding="utf-8"
            )
        if name == "docs-drift-scan":
            _write_docs_drift_output(cmd)
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)

    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )
    rc = coordinator.run(args)

    assert rc == 0
    assert calls.index("scorecard-scan") < calls.index("final-evaluator")


def test_run_keeps_scorecard_failure_non_fatal(tmp_path: Path, monkeypatch) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "source_of_truth_docs.yml").write_text("repos: []\n", encoding="utf-8")
    output_dir = tmp_path / "out"

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo",
        lambda **_: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True, "duration_seconds": 0.01},
            "round2": {"succeeded": True, "duration_seconds": 0.01},
            "body_writer": {"succeeded": True, "duration_seconds": 0.01},
            "skip_gate_fired": False,
        },
    )

    calls: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        calls.append(name)
        if name == "scorecard-scan":
            return coordinator.StepResult(
                name=name, succeeded=False, duration_seconds=0.01, notes="exit 1"
            )
        if name == "docs-drift-scan":
            _write_docs_drift_output(cmd)
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)

    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )
    rc = coordinator.run(args)

    assert rc == 0
    assert calls[-1] == "notify"


def test_run_fails_closed_before_postprocessing_when_final_evaluator_fails(
    tmp_path: Path, monkeypatch
) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text("{}", encoding="utf-8")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    for name in coordinator.AGGREGATE_OUTPUT_NAMES:
        (output_dir / name).write_text("stale\n", encoding="utf-8")

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo",
        lambda **_: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True, "duration_seconds": 0.01},
            "round2": {"succeeded": True, "duration_seconds": 0.01},
            "body_writer": {"succeeded": True, "duration_seconds": 0.01},
            "skip_gate_fired": False,
        },
    )
    calls: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        calls.append(name)
        return coordinator.StepResult(
            name=name,
            succeeded=name != "final-evaluator",
            duration_seconds=0.01,
            notes="exit 1" if name == "final-evaluator" else "",
        )

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )

    assert coordinator.run(args) == 1
    assert calls[-1] == "final-evaluator"
    assert "backlog-scan" not in calls
    assert "notify" not in calls
    failure = json.loads((output_dir / "repo-review-run-failure.json").read_text())
    assert failure["repo"] == "cycle"
    assert failure["phase"] == "final-evaluator"
    assert all(not (output_dir / name).exists() for name in coordinator.AGGREGATE_OUTPUT_NAMES)


def test_run_fails_closed_before_notify_when_docs_drift_fails(tmp_path: Path, monkeypatch) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "source_of_truth_docs.yml").write_text("repos: []\n", encoding="utf-8")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    for name in coordinator.AGGREGATE_OUTPUT_NAMES:
        (output_dir / name).write_text("stale\n", encoding="utf-8")

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo",
        lambda **_: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True, "duration_seconds": 0.01},
            "round2": {"succeeded": True, "duration_seconds": 0.01},
            "body_writer": {"succeeded": True, "duration_seconds": 0.01},
            "skip_gate_fired": False,
        },
    )

    calls: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        calls.append(name)
        if name == "docs-drift-scan":
            return coordinator.StepResult(
                name=name, succeeded=False, duration_seconds=0.01, notes="exit 1"
            )
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)

    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )
    rc = coordinator.run(args)

    assert rc == 1
    assert calls[-1] == "docs-drift-scan"
    assert "notify" not in calls
    failure = json.loads((output_dir / "repo-review-run-failure.json").read_text())
    assert failure["repo"] == "cycle"
    assert failure["phase"] == "docs-drift-scan"
    assert len(failure["quarantined_aggregate_outputs"]) == len(coordinator.AGGREGATE_OUTPUT_NAMES)
    assert all(not (output_dir / name).exists() for name in coordinator.AGGREGATE_OUTPUT_NAMES)


def test_docs_drift_timeout_scales_with_selected_document_workload(tmp_path: Path) -> None:
    config = tmp_path / "source_of_truth_docs.yml"
    config.write_text(
        """
repos:
  stranske/A:
    docs:
      - path: README.md
      - path: AGENTS.md
  stranske/B:
    docs:
      - path: README.md
""",
        encoding="utf-8",
    )

    assert coordinator.configured_docs_drift_doc_count(config, ["stranske/A"]) == 2
    assert coordinator.docs_drift_subprocess_timeout(config, ["stranske/A"]) == 2100
    assert coordinator.docs_drift_subprocess_timeout(config, ["stranske/B"]) == 1800

    automation_config = tmp_path / "automation.toml"
    automation_config.write_text(
        """
[automation.timeouts]
docs_drift_per_doc_seconds = 100
docs_drift_minimum_seconds = 50
docs_drift_buffer_seconds = 25
""",
        encoding="utf-8",
    )
    assert (
        coordinator.docs_drift_subprocess_timeout(
            config,
            ["stranske/A"],
            automation_config_path=automation_config,
        )
        == 225
    )


def test_validate_docs_drift_output_rejects_errors_and_incomplete_coverage(
    tmp_path: Path,
) -> None:
    path = tmp_path / "scan.json"
    path.write_text(
        json.dumps(
            {
                "generated_on": "2026-09-05T00:00:00Z",
                "total_docs_scanned": 1,
                "total_errors": 1,
            }
        ),
        encoding="utf-8",
    )

    valid, notes = coordinator.validate_docs_drift_output(path, expected_doc_count=2)
    assert valid is False
    assert "incomplete docs coverage" in notes

    path.write_text(
        json.dumps(
            {
                "generated_on": "2026-09-05T00:00:00Z",
                "total_docs_scanned": 2,
                "total_errors": 1,
            }
        ),
        encoding="utf-8",
    )
    valid, notes = coordinator.validate_docs_drift_output(path, expected_doc_count=2)
    assert valid is False
    assert "recorded 1 error" in notes


def test_round2_subprocess_timeout_covers_multiturn_budget() -> None:
    """The subprocess wrapper timeout must cover the full multi-turn budget.

    Defaults: round2_timeout=2700, max_turns=3, n_agents=2.
    Worst-case runtime = 3 * 2 * 2700 = 16200s.
    """
    result = coordinator.round2_subprocess_timeout(2700, 3, 2)
    assert result >= 3 * 2 * 2700


def test_round2_subprocess_timeout_includes_provider_capacity_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPO_REVIEW_CAPACITY_WAIT_MAX_SECONDS", "123")

    result = coordinator.round2_subprocess_timeout(30, 3, 2, buffer=10)

    assert result == (3 * 2 * 30) + (3 * 123) + 10


def test_coordinate_repo_parent_timeouts_cover_capacity_deferral(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: dict[str, int] = {}
    monkeypatch.setenv("REPO_REVIEW_CAPACITY_WAIT_MAX_SECONDS", "123")

    def fake_run_subprocess(_cmd, *, cwd, log_path, name, timeout):
        observed[name] = timeout
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    coordinator.coordinate_repo(
        repo="stranske/Example",
        output_dir=tmp_path / "review",
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=tmp_path / "review" / "logs" / "coordinator",
        round1_timeout=30,
        round2_timeout=40,
        max_turns=3,
        skip_gate_enabled=False,
        repair_attempts=2,
    )

    assert observed["round-1"] == (2 * 30) + 123 + 1500
    assert observed["round-2"] == (3 * 2 * 40) + (3 * 123) + 1500
    assert observed["body-writer"] == (2 * 40) + 123 + 600


def test_configured_repair_attempts_reads_toml_and_rejects_negative(tmp_path: Path) -> None:
    config = tmp_path / "repo_review_automation.toml"
    config.write_text("[automation.timeouts]\nrepair_attempts_per_phase = 4\n", encoding="utf-8")
    assert coordinator.configured_repair_attempts(config) == 4
    with pytest.raises(argparse.ArgumentTypeError, match="greater than or equal to zero"):
        coordinator.nonnegative_int("-1")


def test_repair_io_failure_returns_controlled_failed_step(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda *_args, **_kwargs: coordinator.StepResult(
            name="body-writer", succeeded=False, duration_seconds=0.1, notes="exit 1"
        ),
    )

    def fail_repair(**_kwargs):
        raise OSError("repair volume unavailable")

    monkeypatch.setattr(coordinator, "prepare_phase_retry", fail_repair)
    result, attempts, repairs = coordinator.run_subprocess_with_repairs(
        ["false"],
        cwd=tmp_path,
        log_path=tmp_path / "body-writer.log",
        name="body-writer",
        timeout=30,
        repo="stranske/Example",
        output_dir=tmp_path / "out",
        repair_attempts=2,
    )

    assert result.succeeded is False
    assert "repair preparation failed" in result.notes
    assert len(attempts) == 1
    assert repairs[0]["succeeded"] is False


def test_body_writer_head_drift_returns_control_for_full_repo_restart(
    tmp_path: Path, monkeypatch
) -> None:
    calls = 0

    def fail_with_head_drift(_cmd, *, cwd, log_path, name, timeout):
        nonlocal calls
        calls += 1
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            "sync check failed: HEAD (abc) does not match origin/main\n",
            encoding="utf-8",
        )
        return coordinator.StepResult(
            name=name, succeeded=False, duration_seconds=0.01, notes="exit 1"
        )

    monkeypatch.setattr(coordinator, "run_subprocess", fail_with_head_drift)
    result, attempts, repairs = coordinator.run_subprocess_with_repairs(
        ["body-writer"],
        cwd=tmp_path,
        log_path=tmp_path / "body-writer.log",
        name="body-writer",
        timeout=30,
        repo="stranske/Example",
        output_dir=tmp_path / "out",
        repair_attempts=2,
        stop_retry_when=coordinator.log_indicates_head_drift,
    )

    assert result.succeeded is False
    assert calls == 1
    assert len(attempts) == 1
    assert repairs == []


def test_coordinate_repo_restarts_round1_after_late_head_drift(tmp_path: Path, monkeypatch) -> None:
    repo = "stranske/Example"
    safe = "stranske__Example"
    output_dir = tmp_path / "review"
    log_dir = output_dir / "logs" / "coordinator"
    calls = 0
    preflight_calls = 0

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        nonlocal preflight_calls
        assert name == "head-drift-preflight"
        assert cmd[cmd.index("--status") + 1] == "active"
        preflight_calls += 1
        review_inputs = output_dir / "repos" / safe / "review-inputs.md"
        review_inputs.parent.mkdir(parents=True, exist_ok=True)
        review_inputs.write_text("fresh head\n", encoding="utf-8")
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    def fake_coordinate_repo(**_kwargs):
        nonlocal calls
        calls += 1
        phase_log = log_dir / safe / "body-writer.log"
        phase_log.parent.mkdir(parents=True, exist_ok=True)
        round1 = output_dir / "round1" / "codex" / safe / "findings.json"
        round1.parent.mkdir(parents=True, exist_ok=True)
        round1.write_text(f'{{"attempt": {calls}}}\n', encoding="utf-8")
        round2 = output_dir / "round2" / safe / "converged.json"
        round2.parent.mkdir(parents=True, exist_ok=True)
        round2.write_text(f'{{"attempt": {calls}}}\n', encoding="utf-8")
        if calls == 1:
            review_inputs = output_dir / "repos" / safe / "review-inputs.md"
            review_inputs.parent.mkdir(parents=True, exist_ok=True)
            review_inputs.write_text("stale head\n", encoding="utf-8")
            phase_log.write_text(
                "HEAD (old) does not match origin/main\n",
                encoding="utf-8",
            )
            return {
                "repo": repo,
                "round1": {"succeeded": True},
                "round2": {"succeeded": True},
                "body_writer": {"succeeded": False},
                "skip_gate_fired": False,
            }
        assert (output_dir / "repos" / safe / "review-inputs.md").read_text() == "fresh head\n"
        phase_log.write_text("complete\n", encoding="utf-8")
        return {
            "repo": repo,
            "round1": {"succeeded": True},
            "round2": {"succeeded": True},
            "body_writer": {"succeeded": True},
            "skip_gate_fired": False,
        }

    monkeypatch.setattr(coordinator, "coordinate_repo", fake_coordinate_repo)
    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    report = coordinator.coordinate_repo_with_restarts(
        repo=repo,
        output_dir=output_dir,
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=log_dir,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        skip_gate_enabled=False,
        repair_attempts=2,
    )

    assert calls == 2
    assert preflight_calls == 1
    assert report["body_writer"]["succeeded"] is True
    assert len(report["head_drift_restarts"]) == 1
    repair_dir = Path(report["head_drift_restarts"][0]["repair_dir"])
    assert (repair_dir / "round1" / "codex" / "findings.json").is_file()
    assert (repair_dir / "round2" / "converged.json").is_file()
    assert (repair_dir / "preflight" / "review-inputs.md").read_text() == "stale head\n"
    assert (
        json.loads((output_dir / "round1" / "codex" / safe / "findings.json").read_text())[
            "attempt"
        ]
        == 2
    )


def test_round2_head_drift_restarts_without_retrying_stale_findings(
    tmp_path: Path, monkeypatch
) -> None:
    calls: list[str] = []

    def fake_run_subprocess(_cmd, *, cwd, log_path, name, timeout):
        calls.append(name)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        drift = name == "round-2" and "head-drift-preflight" not in calls
        log_path.write_text(
            (
                "[round2] stranske/Example: codex round-1 source commit does not match "
                "reviewed repo HEAD 7c68d9442fbbea57bd60b93b8c390a373bcff87e\n"
                if drift
                else f"{name} complete\n"
            ),
            encoding="utf-8",
        )
        return coordinator.StepResult(name=name, succeeded=not drift, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    report = coordinator.coordinate_repo_with_restarts(
        repo="stranske/Example",
        output_dir=tmp_path / "review",
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=tmp_path / "review" / "logs" / "coordinator",
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        skip_gate_enabled=False,
        repair_attempts=2,
    )

    assert calls == [
        "round-1",
        "round-2",
        "head-drift-preflight",
        "round-1",
        "round-2",
        "body-writer",
    ]
    assert report["body_writer"]["succeeded"] is True
    assert len(report["head_drift_restarts"]) == 1


def test_head_drift_restart_io_failure_returns_controlled_report(
    tmp_path: Path, monkeypatch
) -> None:
    repo = "stranske/Example"
    log_dir = tmp_path / "review" / "logs" / "coordinator"
    phase_log = log_dir / "stranske__Example" / "body-writer.log"
    phase_log.parent.mkdir(parents=True)
    phase_log.write_text("HEAD (old) does not match origin/main\n", encoding="utf-8")
    failed_report = {
        "repo": repo,
        "round1": {"succeeded": True},
        "round2": {"succeeded": True},
        "body_writer": {"succeeded": False},
        "skip_gate_fired": False,
    }
    monkeypatch.setattr(coordinator, "coordinate_repo", lambda **_kwargs: failed_report.copy())
    monkeypatch.setattr(
        coordinator,
        "prepare_head_drift_restart",
        lambda **_kwargs: (_ for _ in ()).throw(OSError("repair volume unavailable")),
    )

    report = coordinator.coordinate_repo_with_restarts(
        repo=repo,
        output_dir=tmp_path / "review",
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=log_dir,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        skip_gate_enabled=False,
        repair_attempts=2,
    )

    assert report["body_writer"]["succeeded"] is False
    assert "repair volume unavailable" in report["head_drift_restart_error"]


def test_persistent_head_drift_exhausts_bounded_repo_restarts(tmp_path: Path, monkeypatch) -> None:
    repo = "stranske/Example"
    safe = "stranske__Example"
    output_dir = tmp_path / "review"
    log_dir = output_dir / "logs" / "coordinator"
    calls = 0

    def always_drift(**_kwargs):
        nonlocal calls
        calls += 1
        phase_log = log_dir / safe / "body-writer.log"
        phase_log.parent.mkdir(parents=True, exist_ok=True)
        phase_log.write_text("exact-head mismatch\n", encoding="utf-8")
        converged = output_dir / "round2" / safe / "converged.json"
        converged.parent.mkdir(parents=True, exist_ok=True)
        converged.write_text(f'{{"attempt": {calls}}}\n', encoding="utf-8")
        return {
            "repo": repo,
            "round1": {"succeeded": True},
            "round2": {"succeeded": True},
            "body_writer": {"succeeded": False},
            "skip_gate_fired": False,
        }

    monkeypatch.setattr(coordinator, "coordinate_repo", always_drift)
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda _cmd, **kwargs: coordinator.StepResult(
            name=kwargs["name"], succeeded=True, duration_seconds=0.01
        ),
    )
    report = coordinator.coordinate_repo_with_restarts(
        repo=repo,
        output_dir=output_dir,
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=log_dir,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        skip_gate_enabled=False,
        repair_attempts=2,
    )

    assert calls == 3
    assert report["body_writer"]["succeeded"] is False
    assert len(report["head_drift_restarts"]) == 2
    assert len(report["prior_stale_head_attempts"]) == 2


def test_head_drift_preflight_failure_stops_before_stale_round1_restart(
    tmp_path: Path, monkeypatch
) -> None:
    repo = "stranske/Example"
    log_dir = tmp_path / "review" / "logs" / "coordinator"
    phase_log = log_dir / "stranske__Example" / "body-writer.log"
    phase_log.parent.mkdir(parents=True)
    calls = 0

    def stale_attempt(**_kwargs):
        nonlocal calls
        calls += 1
        phase_log.write_text("source commit mismatch\n", encoding="utf-8")
        return {
            "repo": repo,
            "round1": {"succeeded": True},
            "round2": {"succeeded": True},
            "body_writer": {"succeeded": False},
            "skip_gate_fired": False,
        }

    monkeypatch.setattr(coordinator, "coordinate_repo", stale_attempt)
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda _cmd, **kwargs: coordinator.StepResult(
            name=kwargs["name"],
            succeeded=False,
            duration_seconds=0.01,
            notes="exit 1; preflight unavailable",
        ),
    )
    report = coordinator.coordinate_repo_with_restarts(
        repo=repo,
        output_dir=tmp_path / "review",
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=log_dir,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        skip_gate_enabled=False,
        repair_attempts=2,
    )

    assert calls == 1
    assert report["body_writer"]["succeeded"] is False
    assert "preflight unavailable" in report["head_drift_restart_error"]


def test_run_writes_failure_marker_after_head_drift_restart_exhaustion(
    tmp_path: Path, monkeypatch
) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}\n", encoding="utf-8")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    for name in coordinator.AGGREGATE_OUTPUT_NAMES:
        (output_dir / name).write_text("stale\n", encoding="utf-8")
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    calls: list[str] = []

    def fake_run_subprocess(_cmd, *, cwd, log_path, name, timeout):
        calls.append(name)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if name == "body-writer":
            log_path.write_text("HEAD (old) does not match origin/main\n", encoding="utf-8")
            return coordinator.StepResult(
                name=name, succeeded=False, duration_seconds=0.01, notes="exit 1"
            )
        log_path.write_text(f"{name} complete\n", encoding="utf-8")
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=True,
        skip_gitnexus_preflight=True,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        repair_attempts=1,
        docs_drift_timeout=30,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )

    assert coordinator.run(args) == 1
    assert calls == [
        "user-review-report",
        "round-1",
        "round-2",
        "body-writer",
        "head-drift-preflight",
        "round-1",
        "round-2",
        "body-writer",
    ]
    failure = json.loads((output_dir / "repo-review-run-failure.json").read_text())
    assert failure["phase"] == "body-writer"
    assert len(failure["report"]["head_drift_restarts"]) == 1
    assert all(not (output_dir / name).exists() for name in coordinator.AGGREGATE_OUTPUT_NAMES)


def test_run_returns_nonzero_after_body_writer_repairs_exhausted(
    tmp_path: Path, monkeypatch
) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}", encoding="utf-8")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    for name in coordinator.AGGREGATE_OUTPUT_NAMES:
        (output_dir / name).write_text("stale\n", encoding="utf-8")
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    calls: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        calls.append(name)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(f"{name}\n", encoding="utf-8")
        return coordinator.StepResult(
            name=name,
            succeeded=name != "body-writer",
            duration_seconds=0.01,
            notes="exit 1" if name == "body-writer" else "",
        )

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=True,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        repair_attempts=2,
        docs_drift_timeout=30,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )

    rc = coordinator.run(args)

    assert rc == 1
    assert calls.count("body-writer") == 3
    assert "final-evaluator" not in calls
    repairs = list((output_dir / "repairs" / "stranske__Example").glob("*/repair.json"))
    assert len(repairs) == 2
    failure = json.loads((output_dir / "repo-review-run-failure.json").read_text())
    assert failure["repo"] == "stranske/Example"
    assert failure["phase"] == "body-writer"
    assert len(failure["quarantined_aggregate_outputs"]) == len(coordinator.AGGREGATE_OUTPUT_NAMES)
    assert all(not (output_dir / name).exists() for name in coordinator.AGGREGATE_OUTPUT_NAMES)
    assert all(
        (output_dir / path).read_text(encoding="utf-8") == "stale\n"
        for path in failure["quarantined_aggregate_outputs"]
    )


def test_run_stops_before_next_repo_when_repairs_are_exhausted(tmp_path: Path, monkeypatch) -> None:
    """A required-phase failure must block later repos and aggregate outputs."""
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}", encoding="utf-8")
    output_dir = tmp_path / "out"
    repos = ["stranske/First", "stranske/Second"]
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo=repo, status="active") for repo in repos],
            [],
        ),
    )
    coordinated: list[str] = []

    def fake_coordinate_repo(**kwargs):
        """Record the only repo the fail-closed loop may execute."""
        coordinated.append(kwargs["repo"])
        return {
            "repo": kwargs["repo"],
            "round1": {"succeeded": True},
            "round2": {"succeeded": True},
            "body_writer": {"succeeded": False},
            "skip_gate_fired": False,
        }

    monkeypatch.setattr(coordinator, "coordinate_repo", fake_coordinate_repo)
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda _cmd, **kwargs: coordinator.StepResult(
            name=kwargs["name"], succeeded=True, duration_seconds=0.01
        ),
    )
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=True,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=1,
        repair_attempts=2,
        docs_drift_timeout=30,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )

    assert coordinator.run(args) == 1
    assert coordinated == ["stranske/First"]


def test_coordinate_repo_repairs_failed_round1_then_retries(tmp_path: Path, monkeypatch) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "review"
    calls: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        calls.append(name)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(f"{name} attempt\n", encoding="utf-8")
        if name == "round-1" and calls.count("round-1") == 1:
            return coordinator.StepResult(
                name=name, succeeded=False, duration_seconds=0.01, notes="exit 1"
            )
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    report = coordinator.coordinate_repo(
        repo=repo,
        output_dir=output_dir,
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "config" / "repo_review_registry.json",
        agents=["codex", "claude"],
        log_dir=output_dir / "logs" / "coordinator",
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        skip_gate_enabled=False,
        repair_attempts=2,
    )

    assert calls == ["round-1", "round-1", "round-2", "body-writer"]
    assert report["round1"]["succeeded"] is True
    assert len(report["round1"]["attempts"]) == 2
    assert len(report["round1"]["repairs"]) == 1
    assert list((output_dir / "repairs" / "stranske__Example").glob("*/repair.json"))


def test_prepare_round2_retry_quarantines_poisoned_turn_outputs(tmp_path: Path) -> None:
    output_dir = tmp_path / "review"
    repo = "stranske/Example"
    repo_dir = output_dir / "round2" / "stranske__Example"
    turn_file = repo_dir / "turn-1" / "codex.json"
    turn_file.parent.mkdir(parents=True)
    turn_file.write_text("{malformed", encoding="utf-8")
    (repo_dir / "converged.json").write_text("{}\n", encoding="utf-8")
    failed_log = output_dir / "logs" / "coordinator" / "round2-runner.log"
    failed_log.parent.mkdir(parents=True)
    failed_log.write_text("schema failure\n", encoding="utf-8")

    repair = coordinator.prepare_phase_retry(
        phase="round-2",
        repo=repo,
        output_dir=output_dir,
        failed_log=failed_log,
        repair_number=1,
    )

    assert not turn_file.exists()
    assert not (repo_dir / "converged.json").exists()
    assert any("turn-1" in path for path in repair["quarantined"])


def test_prepare_body_retry_carries_validator_feedback_into_next_attempt(tmp_path: Path) -> None:
    """The next body attempt receives the exact prior deterministic failure."""
    output_dir = tmp_path / "review"
    repo = "stranske/Example"
    repo_dir = output_dir / "round2" / "stranske__Example"
    repo_dir.mkdir(parents=True)
    converged = repo_dir / "converged.json"
    baseline = repo_dir / "converged.pre-body-writer.json"
    converged.write_text('{"body":"invalid"}\n', encoding="utf-8")
    baseline.write_text('{"body":""}\n', encoding="utf-8")
    failed_log = output_dir / "logs" / "coordinator" / "body-writer.log"
    failed_log.parent.mkdir(parents=True)
    failed_log.write_text(
        "candidate #1: Tasks reference 1 distinct repository paths\n",
        encoding="utf-8",
    )

    coordinator.prepare_phase_retry(
        phase="body-writer",
        repo=repo,
        output_dir=output_dir,
        failed_log=failed_log,
        repair_number=1,
    )

    assert converged.read_text(encoding="utf-8") == baseline.read_text(encoding="utf-8")
    feedback = (repo_dir / "body-writer-repair-feedback.txt").read_text(encoding="utf-8")
    assert "schema-only validation is insufficient" in feedback
    assert "candidate #1: Tasks reference 1 distinct repository paths" in feedback


def test_prepare_body_retry_replaces_invalid_utf8_diagnostics(tmp_path: Path) -> None:
    """Corrupt log bytes become replacement text instead of an I/O failure."""
    output_dir = tmp_path / "review"
    repo = "stranske/Example"
    repo_dir = output_dir / "round2" / "stranske__Example"
    repo_dir.mkdir(parents=True)
    (repo_dir / "converged.json").write_text("{}\n", encoding="utf-8")
    (repo_dir / "converged.pre-body-writer.json").write_text("{}\n", encoding="utf-8")
    failed_log = output_dir / "logs" / "coordinator" / "body-writer.log"
    failed_log.parent.mkdir(parents=True)
    failed_log.write_bytes(b"validator failure: \xff\xfe\n")

    coordinator.prepare_phase_retry(
        phase="body-writer",
        repo=repo,
        output_dir=output_dir,
        failed_log=failed_log,
        repair_number=1,
    )

    feedback = (repo_dir / "body-writer-repair-feedback.txt").read_text(encoding="utf-8")
    assert "validator failure: \ufffd\ufffd" in feedback


def test_fleet_provenance_accepts_unchanged_source_and_complete_attestations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A no-op source retains a complete, current two-agent semantic review."""
    repo = "stranske/Example"
    output_dir = tmp_path / "out"
    repo_path = tmp_path / "Example"
    repo_path.mkdir()
    state = repo_review_state.load_state(output_dir, repo)
    repo_review_state.transition(state, status="round2-converged")
    repo_review_state.save_state(output_dir, state)
    converged = output_dir / "round2" / "stranske__Example" / "converged.json"
    converged.write_text("{}\n", encoding="utf-8")
    for agent in ("codex", "claude"):
        _write_round1_findings(output_dir, repo, agent, [])
        _write_round1_provenance(output_dir, repo, agent, "a" * 40)

    monkeypatch.setattr(coordinator, "current_repo_head", lambda _path: ("a" * 40, None))
    monkeypatch.setattr(coordinator, "validate_findings", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(coordinator, "validate_converged_set", lambda *_args, **_kwargs: [])

    audit = REAL_VALIDATE_FLEET_PROVENANCE(
        output_dir=output_dir,
        repo_configs=[SimpleNamespace(repo=repo, local_path="Example")],
        agents=["codex", "claude"],
        workspace_root=tmp_path,
    )

    assert audit["ok"] is True
    assert audit["repos"] == [{"repo": repo, "head": "a" * 40, "errors": []}]


def test_fleet_provenance_rejects_source_drift_after_round1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stored sidecars cannot be published after the checked-out source advances."""
    repo = "stranske/Example"
    output_dir = tmp_path / "out"
    (tmp_path / "Example").mkdir()
    state = repo_review_state.load_state(output_dir, repo)
    repo_review_state.transition(state, status="round2-converged")
    repo_review_state.save_state(output_dir, state)
    (output_dir / "round2" / "stranske__Example" / "converged.json").write_text(
        "{}\n", encoding="utf-8"
    )
    for agent in ("codex", "claude"):
        _write_round1_findings(output_dir, repo, agent, [])
        _write_round1_provenance(output_dir, repo, agent, "a" * 40)

    monkeypatch.setattr(coordinator, "current_repo_head", lambda _path: ("b" * 40, None))
    monkeypatch.setattr(coordinator, "validate_findings", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(coordinator, "validate_converged_set", lambda *_args, **_kwargs: [])

    audit = REAL_VALIDATE_FLEET_PROVENANCE(
        output_dir=output_dir,
        repo_configs=[SimpleNamespace(repo=repo, local_path="Example")],
        agents=["codex", "claude"],
        workspace_root=tmp_path,
    )

    assert audit["ok"] is False
    assert all("source_commit" in error for error in audit["repos"][0]["errors"])


def test_fleet_provenance_rejects_copied_terminal_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A terminal status is insufficient when its state identity is malformed."""
    repo = "stranske/Example"
    output_dir = tmp_path / "out"
    (tmp_path / "Example").mkdir()
    state_path = output_dir / "round2" / "stranske__Example" / "state.json"
    state_path.parent.mkdir(parents=True)
    state_path.write_text(
        json.dumps(
            {
                "schema_version": "v0",
                "repo": "stranske/Other",
                "status": "round2-converged",
                "cycle_started_at": "2026-10-01T00:00:00+00:00",
                "cycle_updated_at": "2026-10-01T00:00:00+00:00",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (output_dir / "round2" / "stranske__Example" / "converged.json").write_text(
        "{}\n", encoding="utf-8"
    )
    for agent in ("codex", "claude"):
        _write_round1_findings(output_dir, repo, agent, [])
        _write_round1_provenance(output_dir, repo, agent, "a" * 40)

    monkeypatch.setattr(coordinator, "current_repo_head", lambda _path: ("a" * 40, None))
    monkeypatch.setattr(coordinator, "validate_findings", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(coordinator, "validate_converged_set", lambda *_args, **_kwargs: [])

    audit = REAL_VALIDATE_FLEET_PROVENANCE(
        output_dir=output_dir,
        repo_configs=[SimpleNamespace(repo=repo, local_path="Example")],
        agents=["codex", "claude"],
        workspace_root=tmp_path,
    )

    errors = audit["repos"][0]["errors"]
    assert audit["ok"] is False
    assert any("schema_version" in error for error in errors)
    assert any("state repo" in error for error in errors)


def test_run_audits_every_active_repo_rendered_by_final_evaluator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A focused run cannot publish stale state from another active repo."""
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}\n", encoding="utf-8")
    output_dir = tmp_path / "out"
    active = [
        SimpleNamespace(repo="stranske/Selected", status="active", local_path="Selected"),
        SimpleNamespace(repo="stranske/Rendered", status="active", local_path="Rendered"),
    ]
    monkeypatch.setattr(coordinator, "load_registry", lambda _path: (tmp_path, [], active, []))
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **_kwargs: {
            "repo": "stranske/Selected",
            "round1": {"succeeded": True},
            "round2": {"succeeded": True},
            "body_writer": {"succeeded": True},
            "skip_gate_fired": False,
        },
    )
    seen: list[list[str]] = []

    def fail_audit(**kwargs):
        seen.append([repo.repo for repo in kwargs["repo_configs"]])
        return {
            "ok": False,
            "checked_at": "before",
            "repos": [{"repo": "stranske/Rendered", "errors": ["source_commit changed"]}],
        }

    monkeypatch.setattr(coordinator, "validate_fleet_provenance", fail_audit)
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=["stranske/Selected"],
        agents=["codex", "claude"],
        skip_preflight=True,
        skip_gitnexus_preflight=True,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )

    assert coordinator.run(args) == 1
    assert seen == [["stranske/Selected", "stranske/Rendered"]]


def test_focused_run_does_not_auto_archive_fleet_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}\n", encoding="utf-8")
    repo_config = SimpleNamespace(repo="stranske/Selected", status="active", local_path="Selected")
    monkeypatch.setattr(
        coordinator, "load_registry", lambda _path: (tmp_path, [], [repo_config], [])
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **_kwargs: {
            "repo": "stranske/Selected",
            "round1": {"succeeded": True},
            "round2": {"succeeded": True},
            "body_writer": {"succeeded": True},
            "skip_gate_fired": False,
        },
    )
    monkeypatch.setattr(
        coordinator,
        "validate_fleet_provenance",
        lambda **_kwargs: {
            "ok": False,
            "checked_at": "before",
            "repos": [{"repo": "stranske/Selected", "errors": ["test stop"]}],
        },
    )
    monkeypatch.setattr(
        coordinator,
        "archive_prior_cycle",
        lambda _output_dir: pytest.fail("focused runs must not archive fleet evidence"),
    )
    args = SimpleNamespace(
        output_dir=str(tmp_path / "out"),
        registry=str(registry_path),
        repos=["stranske/Selected"],
        agents=["codex", "claude"],
        skip_preflight=True,
        skip_gitnexus_preflight=True,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=False,
    )

    assert coordinator.run(args) == 1


def test_run_quarantines_packet_when_source_drifts_during_final_evaluator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The post-evaluator guard closes the final-publication race window."""
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}\n", encoding="utf-8")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    for name in coordinator.AGGREGATE_OUTPUT_NAMES:
        (output_dir / name).write_text("packet\n", encoding="utf-8")
    repo_config = SimpleNamespace(repo="stranske/Example", status="active", local_path="Example")
    monkeypatch.setattr(
        coordinator, "load_registry", lambda _path: (tmp_path, [], [repo_config], [])
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **_kwargs: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True},
            "round2": {"succeeded": True},
            "body_writer": {"succeeded": True},
            "skip_gate_fired": False,
        },
    )
    audits = iter(
        [
            {"ok": True, "checked_at": "before", "repos": []},
            {
                "ok": False,
                "checked_at": "after",
                "repos": [{"repo": "stranske/Example", "errors": ["source_commit changed"]}],
            },
        ]
    )
    monkeypatch.setattr(coordinator, "validate_fleet_provenance", lambda **_kwargs: next(audits))
    calls: list[str] = []
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda _cmd, **kwargs: (
            calls.append(kwargs["name"])
            or coordinator.StepResult(name=kwargs["name"], succeeded=True, duration_seconds=0.01)
        ),
    )
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )

    assert coordinator.run(args) == 1
    assert "final-evaluator" in calls
    assert "backlog-scan" not in calls
    failure = json.loads((output_dir / "repo-review-run-failure.json").read_text())
    assert failure["repo"] == "stranske/Example"
    assert failure["phase"] == "fleet-provenance-post-evaluator"
    assert all(not (output_dir / name).exists() for name in coordinator.AGGREGATE_OUTPUT_NAMES)


def test_run_quarantines_packet_when_source_drifts_before_notify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The final checkpoint catches drift introduced by long post-processing."""
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}\n", encoding="utf-8")
    (tmp_path / "config" / "source_of_truth_docs.yml").write_text("repos: []\n", encoding="utf-8")
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    for name in coordinator.AGGREGATE_OUTPUT_NAMES:
        (output_dir / name).write_text("packet\n", encoding="utf-8")
    desktop_notice = tmp_path / "Desktop" / "REPO-REVIEW-ACTION-NEEDED.md"
    desktop_notice.parent.mkdir()
    desktop_notice.write_text("prior notice\n", encoding="utf-8")
    monkeypatch.setattr(coordinator, "desktop_action_needed_path", lambda: desktop_notice)
    repo_config = SimpleNamespace(repo="stranske/Example", status="active", local_path="Example")
    monkeypatch.setattr(
        coordinator, "load_registry", lambda _path: (tmp_path, [], [repo_config], [])
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **_kwargs: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True},
            "round2": {"succeeded": True},
            "body_writer": {"succeeded": True},
            "skip_gate_fired": False,
        },
    )
    audits = iter(
        [
            {"ok": True, "checked_at": "before", "repos": []},
            {"ok": True, "checked_at": "after-evaluator", "repos": []},
            {
                "ok": False,
                "checked_at": "before-notify",
                "repos": [{"repo": "stranske/Example", "errors": ["source_commit changed"]}],
            },
        ]
    )
    monkeypatch.setattr(coordinator, "validate_fleet_provenance", lambda **_kwargs: next(audits))
    calls: list[str] = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        calls.append(name)
        if name == "docs-drift-scan":
            _write_docs_drift_output(cmd)
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex", "claude"],
        skip_preflight=False,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )

    assert coordinator.run(args) == 1
    assert "docs-drift-scan" in calls
    assert "notify" not in calls
    failure = json.loads((output_dir / "repo-review-run-failure.json").read_text())
    assert failure["repo"] == "stranske/Example"
    assert failure["phase"] == "fleet-provenance-pre-notify"
    assert all(not (output_dir / name).exists() for name in coordinator.AGGREGATE_OUTPUT_NAMES)
    assert not desktop_notice.exists()


def test_fleet_provenance_failure_quarantines_desktop_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A post-evaluator failure cannot leave a fresh-looking Desktop notice."""
    output_dir = tmp_path / "out"
    output_dir.mkdir()
    desktop_notice = tmp_path / "Desktop" / "REPO-REVIEW-ACTION-NEEDED.md"
    desktop_notice.parent.mkdir()
    desktop_notice.write_text("stale success\n", encoding="utf-8")
    monkeypatch.setattr(coordinator, "desktop_action_needed_path", lambda: desktop_notice)

    coordinator.fail_for_fleet_provenance(
        output_dir=output_dir,
        phase="fleet-provenance-post-evaluator",
        audit={
            "ok": False,
            "checked_at": "after",
            "repos": [{"repo": "stranske/Example", "errors": ["source_commit changed"]}],
        },
    )

    assert not desktop_notice.exists()
    moved = list((output_dir / "failed-runs").rglob("REPO-REVIEW-ACTION-NEEDED.md"))
    assert len(moved) == 1
    assert moved[0].read_text(encoding="utf-8") == "stale success\n"


def test_run_subprocess_records_success_failure_and_timeout(tmp_path: Path, monkeypatch) -> None:
    log_path = tmp_path / "logs" / "phase.log"
    monkeypatch.setattr(
        coordinator.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0),
    )
    success = coordinator.run_subprocess(
        ["worker"], cwd=tmp_path, log_path=log_path, name="phase", timeout=3
    )
    assert success.succeeded is True
    assert "phase.log" in success.notes

    monkeypatch.setattr(
        coordinator.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=7),
    )
    failed = coordinator.run_subprocess(
        ["worker"], cwd=tmp_path, log_path=log_path, name="phase", timeout=3
    )
    assert failed.succeeded is False
    assert "exit 7" in failed.notes

    def timed_out(*args, **kwargs):
        raise coordinator.subprocess.TimeoutExpired("worker", 3)

    monkeypatch.setattr(coordinator.subprocess, "run", timed_out)
    timed_out_result = coordinator.run_subprocess(
        ["worker"], cwd=tmp_path, log_path=log_path, name="phase", timeout=3
    )
    assert timed_out_result.succeeded is False
    assert "timed out after 3s" in timed_out_result.notes


def test_prepare_phase_retry_restores_body_writer_baseline_and_records_feedback(
    tmp_path: Path,
) -> None:
    repo = "stranske/Example"
    safe = repo.replace("/", "__")
    round2 = tmp_path / "round2" / safe
    round2.mkdir(parents=True)
    (round2 / "converged.json").write_text('{"bad": true}\n', encoding="utf-8")
    (round2 / "converged.pre-body-writer.json").write_text('{"good": true}\n', encoding="utf-8")
    failed_log = tmp_path / "logs" / "body-writer.log"
    failed_log.parent.mkdir()
    failed_log.write_text("validator rejected body", encoding="utf-8")

    repair = coordinator.prepare_phase_retry(
        phase="body-writer",
        repo=repo,
        output_dir=tmp_path,
        failed_log=failed_log,
        repair_number=1,
    )

    assert (round2 / "converged.json").read_text(encoding="utf-8") == '{"good": true}\n'
    assert "validator rejected body" in (round2 / "body-writer-repair-feedback.txt").read_text(
        encoding="utf-8"
    )
    assert repair["quarantined"]
    assert (Path(repair["repair_dir"]) / "repair.json").is_file()


def test_archive_prior_cycle_moves_rounds_queue_and_uses_a_unique_same_day_directory(
    tmp_path: Path,
) -> None:
    output_dir = tmp_path / "review"
    converged = output_dir / "round2" / "stranske__Example" / "converged.json"
    converged.parent.mkdir(parents=True)
    converged.write_text('{"repo": "stranske/Example"}\n', encoding="utf-8")
    (output_dir / "round1").mkdir()
    (output_dir / "round1" / "finding.json").write_text("{}\n", encoding="utf-8")
    (output_dir / "approved-issue-queue.json").write_text("{}\n", encoding="utf-8")

    cycle_mtime = 1609459200  # Both cycles are on 2021-01-01 UTC.
    os.utime(converged, (cycle_mtime, cycle_mtime))
    first = coordinator.archive_prior_cycle(output_dir)
    assert first["archived"] is True
    assert sorted(first["moved_paths"]) == sorted(
        [
            f"archive/{first['archive_date']}/round1",
            f"archive/{first['archive_date']}/round2",
            f"archive/{first['archive_date']}/approved-issue-queue.json",
        ]
    )
    assert not (output_dir / "round1").exists()
    assert not (output_dir / "round2").exists()

    second_converged = output_dir / "round2" / "stranske__Example" / "converged.json"
    second_converged.parent.mkdir(parents=True)
    second_converged.write_text("{}\n", encoding="utf-8")
    os.utime(second_converged, (cycle_mtime, cycle_mtime))
    second = coordinator.archive_prior_cycle(output_dir)
    assert second["archived"] is True
    assert second["archive_date"].endswith("-01")
    assert coordinator.archive_prior_cycle(output_dir)["archived"] is False


def test_configuration_helpers_fail_closed_for_malformed_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REPO_REVIEW_CAPACITY_WAIT_MAX_SECONDS", "not-a-number")
    assert (
        coordinator.provider_capacity_wait_max_seconds()
        == coordinator.DEFAULT_PROVIDER_CAPACITY_WAIT_MAX_SECONDS
    )
    monkeypatch.setenv("REPO_REVIEW_CAPACITY_WAIT_MAX_SECONDS", "-4")
    assert coordinator.provider_capacity_wait_max_seconds() == 0

    malformed = tmp_path / "automation.toml"
    malformed.write_text("[automation\n", encoding="utf-8")
    assert coordinator.configured_repair_attempts(malformed) == 2
    assert coordinator.configured_docs_drift_timeout_values(malformed) == (
        coordinator.DEFAULT_DOCS_DRIFT_PER_DOC_TIMEOUT,
        coordinator.DEFAULT_DOCS_DRIFT_MIN_TIMEOUT,
        coordinator.DEFAULT_DOCS_DRIFT_BUFFER_SECONDS,
    )
    wrong_values = tmp_path / "wrong-values.toml"
    wrong_values.write_text(
        """
[automation.timeouts]
docs_drift_per_doc_seconds = false
docs_drift_minimum_seconds = -1
docs_drift_buffer_seconds = "slow"
""",
        encoding="utf-8",
    )
    assert coordinator.configured_docs_drift_timeout_values(wrong_values) == (
        coordinator.DEFAULT_DOCS_DRIFT_PER_DOC_TIMEOUT,
        coordinator.DEFAULT_DOCS_DRIFT_MIN_TIMEOUT,
        coordinator.DEFAULT_DOCS_DRIFT_BUFFER_SECONDS,
    )
    with pytest.raises(argparse.ArgumentTypeError):
        coordinator.nonnegative_int("-1")


def test_prepare_head_drift_restart_quarantines_only_selected_repo_artifacts(
    tmp_path: Path,
) -> None:
    repo = "stranske/Example"
    safe = repo.replace("/", "__")
    log_dir = tmp_path / "logs"
    (log_dir / safe).mkdir(parents=True)
    (log_dir / safe / "body-writer.log").write_text("stale", encoding="utf-8")
    (tmp_path / "round1" / "codex" / safe).mkdir(parents=True)
    (tmp_path / "round1" / "codex" / safe / "findings.json").write_text("{}", encoding="utf-8")
    (tmp_path / "round1" / "claude" / "stranske__Other").mkdir(parents=True)
    (tmp_path / "round2" / safe).mkdir(parents=True)
    (tmp_path / "round2" / safe / "converged.json").write_text("{}", encoding="utf-8")
    (tmp_path / "repos" / safe).mkdir(parents=True)
    (tmp_path / "repos" / safe / "review-inputs.md").write_text("stale", encoding="utf-8")

    repair = coordinator.prepare_head_drift_restart(
        repo=repo,
        output_dir=tmp_path,
        log_dir=log_dir,
        restart_number=1,
        failed_phase="body-writer",
    )

    repair_dir = Path(repair["repair_dir"])
    assert (repair_dir / "coordinator-logs" / "body-writer.log").is_file()
    assert (repair_dir / "round1" / "codex" / "findings.json").is_file()
    assert (repair_dir / "round2" / "converged.json").is_file()
    assert (repair_dir / "preflight" / "review-inputs.md").is_file()
    assert (tmp_path / "round1" / "claude" / "stranske__Other").is_dir()


def test_coordinator_config_and_docs_drift_failures_are_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config.toml"
    config.write_text(
        "[automation]\n[automation.timeouts]\nrepair_attempts_per_phase = 4\n", encoding="utf-8"
    )
    assert coordinator.configured_repair_attempts(config) == 4
    config.write_text(
        "[automation]\n[automation.timeouts]\nrepair_attempts_per_phase = -1\n", encoding="utf-8"
    )
    assert coordinator.configured_repair_attempts(config) == 2
    monkeypatch.setenv("REPO_REVIEW_CAPACITY_WAIT_MAX_SECONDS", "not-a-number")
    assert (
        coordinator.provider_capacity_wait_max_seconds()
        == coordinator.DEFAULT_PROVIDER_CAPACITY_WAIT_MAX_SECONDS
    )
    monkeypatch.setenv("REPO_REVIEW_CAPACITY_WAIT_MAX_SECONDS", "-2")
    assert coordinator.provider_capacity_wait_max_seconds() == 0

    missing = tmp_path / "missing.json"
    assert coordinator.validate_docs_drift_output(missing, expected_doc_count=1)[0] is False
    bad = tmp_path / "bad.json"
    bad.write_text("[]", encoding="utf-8")
    assert coordinator.validate_docs_drift_output(bad, expected_doc_count=1)[0] is False


def test_skip_gate_helpers_reject_missing_malformed_and_unchanged_inputs(tmp_path: Path) -> None:
    repo = "stranske/Example"
    assert coordinator.prior_converged_for_skip_check(tmp_path, repo) is None

    archive = tmp_path / "archive" / "2026-01-01" / "round2" / "stranske__Example"
    archive.mkdir(parents=True)
    converged = archive / "converged.json"
    converged.write_text("not json", encoding="utf-8")
    assert coordinator.prior_converged_for_skip_check(tmp_path, repo) is None

    converged.write_text(
        json.dumps({"converged_candidates": [_candidate()], "deadlocked_candidates": []}),
        encoding="utf-8",
    )
    assert coordinator.round1_fingerprint_from_findings(tmp_path, repo, ["codex"]) is None
    _write_round1_findings(tmp_path, repo, "codex", [_candidate()])
    assert coordinator.should_skip_cycle(tmp_path, repo, ["codex"])[0] is True

    converged.write_text(json.dumps({"synthesized_via_skip_gate": True}), encoding="utf-8")
    assert coordinator.should_skip_cycle(tmp_path, repo, ["codex"])[0] is False
    converged.write_text(
        json.dumps({"converged_candidates": [_candidate("old")]}), encoding="utf-8"
    )
    assert "differs" in coordinator.should_skip_cycle(tmp_path, repo, ["codex"])[1]


def test_archive_and_json_helpers_handle_empty_and_invalid_artifacts(tmp_path: Path) -> None:
    output_dir = tmp_path / "out"
    (output_dir / "round2").mkdir(parents=True)
    assert coordinator.archive_prior_cycle(output_dir)["archived"] is False
    assert "no converged" in coordinator.archive_prior_cycle(output_dir)["notes"]

    invalid = tmp_path / "invalid.json"
    invalid.write_text("[]", encoding="utf-8")
    assert (
        coordinator._load_json_object(invalid, label="artifact")[1]
        == "artifact must be a JSON object"
    )
    missing = coordinator._load_json_object(tmp_path / "missing.json", label="artifact")
    assert missing[0] is None and "cannot read artifact" in str(missing[1])


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        ({"round1": {"succeeded": False}}, "round-1"),
        ({"round1": {"succeeded": True}, "skip_gate_fired": True}, None),
        ({"round1": {"succeeded": True}, "round2": {"succeeded": False}}, "round-2"),
        (
            {
                "round1": {"succeeded": True},
                "round2": {"succeeded": True},
                "body_writer": {"succeeded": False},
            },
            "body-writer",
        ),
    ],
)
def test_failed_repo_phase_covers_required_phase_decisions(
    report: dict[str, object], expected: str | None
) -> None:
    assert coordinator.failed_repo_phase(report) == expected


def test_current_repo_head_reports_subprocess_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        coordinator.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="not a repository"
        ),
    )
    assert "not a repository" in str(coordinator.current_repo_head(tmp_path)[1])

    def missing_git(*_args, **_kwargs):
        raise OSError("git missing")

    monkeypatch.setattr(coordinator.subprocess, "run", missing_git)
    assert "git missing" in str(coordinator.current_repo_head(tmp_path)[1])


def test_validate_fleet_provenance_reports_state_and_artifact_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = "stranske/Example"
    config = SimpleNamespace(repo=repo, local_path="Example")
    monkeypatch.setattr(
        coordinator,
        "current_repo_head",
        lambda _path: (None, "cannot resolve current HEAD: git missing"),
    )
    monkeypatch.setattr(
        coordinator,
        "load_state",
        lambda *_args: (_ for _ in ()).throw(ValueError("invalid state")),
    )
    audit = REAL_VALIDATE_FLEET_PROVENANCE(
        output_dir=tmp_path,
        repo_configs=[config],
        agents=["codex"],
        workspace_root=tmp_path,
    )
    errors = audit["repos"][0]["errors"]
    assert audit["ok"] is False
    assert any("cannot load terminal review state" in error for error in errors)
    assert any("cannot read converged.json" in error for error in errors)
    assert any("cannot read codex findings.json" in error for error in errors)
    assert any("cannot resolve current HEAD" in error for error in errors)


def test_run_returns_two_when_requested_repos_are_not_active(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry_path = tmp_path / "config" / "registry.json"
    registry_path.parent.mkdir()
    registry_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Paused", status="paused")],
            [],
        ),
    )
    args = SimpleNamespace(
        output_dir=str(tmp_path / "out"),
        registry=str(registry_path),
        repos=["stranske/Paused", "x/y"],
    )
    assert coordinator.run(args) == 2


def test_docs_drift_helpers_reject_invalid_config_and_payload_shapes(tmp_path: Path) -> None:
    config = tmp_path / "docs.yml"
    config.write_text("not: [valid", encoding="utf-8")
    assert coordinator.configured_docs_drift_doc_count(config, ["stranske/Example"]) == 0
    scan = tmp_path / "scan.json"
    for payload, expected in [
        ({}, "missing generated_on"),
        (
            {"generated_on": "now", "total_docs_scanned": True, "total_errors": 0},
            "must be an integer",
        ),
        (
            {"generated_on": "now", "total_docs_scanned": 1, "total_errors": "no"},
            "must be an integer",
        ),
    ]:
        scan.write_text(json.dumps(payload), encoding="utf-8")
        ok, message = coordinator.validate_docs_drift_output(scan, expected_doc_count=1)
        assert ok is False
        assert expected in message


def test_prepare_phase_retry_quarantines_round_two_and_preserves_round_one_logs(
    tmp_path: Path,
) -> None:
    repo = "stranske/Example"
    safe = repo.replace("/", "__")
    failed_log = tmp_path / "logs" / "round2" / f"runner-{safe}.log"
    failed_log.parent.mkdir(parents=True)
    failed_log.write_text("failed", encoding="utf-8")
    turn = tmp_path / "round2" / safe / "turn-1"
    turn.mkdir(parents=True)
    (turn / "output.json").write_text("{}", encoding="utf-8")
    (tmp_path / "round2" / safe / "converged.json").write_text("{}", encoding="utf-8")
    repair = coordinator.prepare_phase_retry(
        phase="round-2", repo=repo, output_dir=tmp_path, failed_log=failed_log, repair_number=1
    )
    assert len(repair["quarantined"]) == 2
    assert (tmp_path / "round2" / safe).is_dir()

    round1_log = tmp_path / "logs" / "round1" / f"runner-{safe}.log"
    round1_log.parent.mkdir(parents=True, exist_ok=True)
    round1_log.write_text("failed", encoding="utf-8")
    repair = coordinator.prepare_phase_retry(
        phase="round-1", repo=repo, output_dir=tmp_path, failed_log=round1_log, repair_number=2
    )
    assert repair["preserved"]
    assert round1_log.is_file()


def test_coordinate_repo_returns_early_for_failed_rounds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    results = iter(
        [
            (coordinator.StepResult("round-1", False, 0.1), [], []),
            (coordinator.StepResult("round-1", True, 0.1), [], []),
            (coordinator.StepResult("round-2", False, 0.1), [], []),
        ]
    )

    def fake_run(*args, **kwargs):
        calls.append(kwargs["name"])
        return next(results)

    monkeypatch.setattr(coordinator, "run_subprocess_with_repairs", fake_run)
    common = {
        "repo": "stranske/Example",
        "output_dir": tmp_path,
        "workflows_steward_root": tmp_path,
        "registry_path": tmp_path / "registry.json",
        "agents": ["codex"],
        "log_dir": tmp_path / "logs",
        "round1_timeout": 1,
        "round2_timeout": 1,
        "max_turns": 1,
        "skip_gate_enabled": False,
    }
    first = coordinator.coordinate_repo(**common)
    assert first["round2"] is None
    assert first["round1"]["succeeded"] is False
    assert calls == ["round-1"]

    second = coordinator.coordinate_repo(**common)
    assert second["round2"]["succeeded"] is False
    assert calls == ["round-1", "round-1", "round-2"]
    assert next(results, None) is None


def test_main_parses_cli_and_delegates_to_run(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_run(args: argparse.Namespace) -> int:
        captured["args"] = args
        return 7

    monkeypatch.setattr(coordinator, "run", fake_run)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "repo_review_coordinator.py",
            "--output-dir",
            "/tmp/out",
            "--registry",
            "config/repo_review_registry.json",
            "--repos",
            "stranske/Example",
            "--agents",
            "codex",
            "--skip-preflight",
            "--skip-gitnexus-preflight",
            "--round1-timeout",
            "11",
            "--round2-timeout",
            "22",
            "--max-turns",
            "3",
            "--repair-attempts",
            "0",
            "--docs-drift-timeout",
            "99",
            "--disable-skip-gate",
            "--skip-auto-archive",
        ],
    )
    assert coordinator.main() == 7
    args = captured["args"]
    assert isinstance(args, argparse.Namespace)
    assert args.output_dir == "/tmp/out"
    assert args.repos == ["stranske/Example"]
    assert args.agents == ["codex"]
    assert args.skip_preflight is True
    assert args.skip_gitnexus_preflight is True
    assert args.round1_timeout == 11
    assert args.round2_timeout == 22
    assert args.max_turns == 3
    assert args.repair_attempts == 0
    assert args.docs_drift_timeout == 99
    assert args.disable_skip_gate is True
    assert args.skip_auto_archive is True


def test_configured_timeouts_and_nonnegative_int_reject_invalid_shapes(tmp_path: Path) -> None:
    bad = tmp_path / "automation.toml"
    bad.write_text("[automation]\ntimeouts = []\n", encoding="utf-8")
    values = coordinator.configured_docs_drift_timeout_values(bad)
    assert values == (
        coordinator.DEFAULT_DOCS_DRIFT_PER_DOC_TIMEOUT,
        coordinator.DEFAULT_DOCS_DRIFT_MIN_TIMEOUT,
        coordinator.DEFAULT_DOCS_DRIFT_BUFFER_SECONDS,
    )
    with pytest.raises(argparse.ArgumentTypeError):
        coordinator.nonnegative_int("-1")
    assert coordinator.nonnegative_int("0") == 0


def test_archive_prior_cycle_uses_suffix_when_same_day_archive_exists(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    output_dir = tmp_path / "out"
    round2 = output_dir / "round2" / "stranske__Example"
    round2.mkdir(parents=True)
    converged = round2 / "converged.json"
    converged.write_text("{}", encoding="utf-8")
    archive_date = datetime.fromtimestamp(converged.stat().st_mtime, tz=UTC).strftime("%Y-%m-%d")
    (output_dir / "archive" / archive_date / "round2").mkdir(parents=True)
    (output_dir / "archive" / f"{archive_date}-01" / "round2").mkdir(parents=True)
    (output_dir / "round1").mkdir()
    (output_dir / "approved-issue-queue.json").write_text("{}", encoding="utf-8")
    summary = coordinator.archive_prior_cycle(output_dir)
    assert summary["archived"] is True
    assert summary["archive_date"] == f"{archive_date}-02"
    assert (output_dir / "archive" / f"{archive_date}-02" / "round2").is_dir()


def test_skip_gate_handles_meta_deadlocked_empty_and_missing_findings(tmp_path: Path) -> None:
    repo = "stranske/Example"
    archive = tmp_path / "archive" / "2026-01-01"
    (archive / "round2" / "stranske__Example").mkdir(parents=True)
    (tmp_path / "archive" / "not-a-dir").write_text("x", encoding="utf-8")
    converged = archive / "round2" / "stranske__Example" / "converged.json"
    cand = _candidate("Keep approved")
    converged.write_text(
        json.dumps(
            {
                "converged_candidates": [cand],
                "meta_candidate": _candidate("Meta follow-up"),
                "deadlocked_candidates": [_candidate("Deadlocked"), "skip-me"],
            }
        ),
        encoding="utf-8",
    )
    assert coordinator.should_skip_cycle(tmp_path, repo, ["codex"])[0] is False
    assert "missing" in coordinator.should_skip_cycle(tmp_path, repo, ["codex"])[1]

    findings = tmp_path / "round1" / "codex" / "stranske__Example" / "findings.json"
    findings.parent.mkdir(parents=True)
    findings.write_text("not-json", encoding="utf-8")
    assert coordinator.round1_fingerprint_from_findings(tmp_path, repo, ["codex"]) is None

    findings.write_text(json.dumps({"candidates": []}), encoding="utf-8")
    skip, reason = coordinator.should_skip_cycle(tmp_path, repo, ["codex"])
    assert skip is False
    assert "0 candidates" in reason

    assert coordinator.prior_converged_for_skip_check(tmp_path, "stranske/Missing") is None


def test_head_drift_repair_evidence_write_failure_is_controlled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = "stranske/Example"
    log_dir = tmp_path / "logs" / "coordinator"
    phase_log = log_dir / "stranske__Example" / "body-writer.log"
    phase_log.parent.mkdir(parents=True)

    def stale(**_kwargs):
        phase_log.write_text("source commit mismatch\n", encoding="utf-8")
        return {
            "repo": repo,
            "round1": {"succeeded": True},
            "round2": {"succeeded": True},
            "body_writer": {"succeeded": False},
            "skip_gate_fired": False,
        }

    monkeypatch.setattr(coordinator, "coordinate_repo", stale)
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda _cmd, **kwargs: coordinator.StepResult(
            name=kwargs["name"], succeeded=True, duration_seconds=0.01
        ),
    )
    real_write = Path.write_text
    repair_write_count = 0

    def flaky_write(self, data, *args, **kwargs):
        nonlocal repair_write_count
        if self.name == "repair.json":
            repair_write_count += 1
            if repair_write_count == 2:
                raise OSError("disk full")
        return real_write(self, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", flaky_write)
    report = coordinator.coordinate_repo_with_restarts(
        repo=repo,
        output_dir=tmp_path,
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "registry.json",
        agents=["codex"],
        log_dir=log_dir,
        round1_timeout=1,
        round2_timeout=1,
        max_turns=1,
        skip_gate_enabled=False,
        repair_attempts=1,
    )
    # Preparation must succeed before the evidence-update write fails.
    assert repair_write_count == 2
    assert report.get("head_drift_restart_error") == "repair evidence update failed: disk full"


def test_run_returns_one_when_preflight_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda _cmd, **kwargs: coordinator.StepResult(
            name=kwargs["name"],
            succeeded=False,
            duration_seconds=0.01,
            notes="preflight boom",
        ),
    )
    args = SimpleNamespace(
        output_dir=str(tmp_path / "out"),
        registry=str(registry_path),
        repos=[],
        agents=["codex"],
        skip_preflight=False,
        skip_gitnexus_preflight=True,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )
    assert coordinator.run(args) == 1
    assert "preflight FAILED" in capsys.readouterr().err


def test_run_archives_prior_cycle_and_summarizes_skip_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "repo_review_feedback.json").write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "repo_review_scorecard.yml").write_text("repos: []\n", encoding="utf-8")
    (tmp_path / "config" / "source_of_truth_docs.yml").write_text("repos: []\n", encoding="utf-8")
    output_dir = tmp_path / "out"
    (output_dir / "round2" / "stranske__Example").mkdir(parents=True)
    (output_dir / "round2" / "stranske__Example" / "converged.json").write_text(
        "{}", encoding="utf-8"
    )

    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", local_path="Example", status="active")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **_: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True, "duration_seconds": 0.01},
            "round2": None,
            "body_writer": None,
            "skip_gate_fired": True,
            "skip_reason": "unchanged fingerprint",
        },
    )
    monkeypatch.setattr(
        coordinator,
        "validate_fleet_provenance",
        lambda **_kwargs: {"ok": True, "checked_at": "test", "repos": []},
    )
    calls = []

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        calls.append((name, cmd))
        if name == "docs-drift-scan":
            _write_docs_drift_output(cmd, scanned=0)
        if name in {"backlog-scan", "notify"}:
            return coordinator.StepResult(
                name=name, succeeded=False, duration_seconds=0.01, notes=f"{name} boom"
            )
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    args = SimpleNamespace(
        output_dir=str(output_dir),
        registry=str(registry_path),
        repos=[],
        agents=["codex"],
        skip_preflight=True,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=False,
        skip_auto_archive=False,
        repair_attempts=0,
        docs_drift_timeout=None,
    )
    assert coordinator.run(args) == 0
    captured = capsys.readouterr()
    assert "queue-builder preview" not in captured.out
    assert [name for name, _ in calls].count("final-evaluator") == 1
    notify_cmd = next(cmd for name, cmd in calls if name == "notify")
    assert notify_cmd[notify_cmd.index("--queue") + 1] == str(
        output_dir / "approved-issue-queue.json"
    )
    assert "auto-archive:" in captured.out
    assert "SKIP gate fired" in captured.out
    assert "backlog-scan FAILED" in captured.err
    assert "notify FAILED" in captured.err


def test_run_fails_closed_when_docs_drift_config_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **_: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True, "duration_seconds": 0.01},
            "round2": {"succeeded": True, "duration_seconds": 0.01},
            "body_writer": {"succeeded": True, "duration_seconds": 0.01},
            "skip_gate_fired": False,
        },
    )
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda _cmd, **kwargs: coordinator.StepResult(
            name=kwargs["name"], succeeded=True, duration_seconds=0.01
        ),
    )
    args = SimpleNamespace(
        output_dir=str(tmp_path / "out"),
        registry=str(registry_path),
        repos=[],
        agents=["codex"],
        skip_preflight=True,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=True,
    )
    assert coordinator.run(args) == 1
    assert "required config not found" in capsys.readouterr().err


def test_run_skips_auto_archive_for_focused_diagnostic_repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry_path = tmp_path / "config" / "repo_review_registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}", encoding="utf-8")
    (tmp_path / "config" / "source_of_truth_docs.yml").write_text("repos: []\n", encoding="utf-8")
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active")],
            [],
        ),
    )
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **_: {
            "repo": "stranske/Example",
            "round1": {"succeeded": True, "duration_seconds": 0.01},
            "round2": {"succeeded": True, "duration_seconds": 0.01},
            "body_writer": {"succeeded": True, "duration_seconds": 0.01},
            "skip_gate_fired": False,
        },
    )

    def fake_run_subprocess(cmd, *, cwd, log_path, name, timeout):
        if name == "docs-drift-scan":
            _write_docs_drift_output(cmd, scanned=0)
        return coordinator.StepResult(name=name, succeeded=True, duration_seconds=0.01)

    monkeypatch.setattr(coordinator, "run_subprocess", fake_run_subprocess)
    args = SimpleNamespace(
        output_dir=str(tmp_path / "out"),
        registry=str(registry_path),
        repos=["stranske/Example"],
        agents=["codex"],
        skip_preflight=True,
        skip_gitnexus_preflight=False,
        round1_timeout=30,
        round2_timeout=30,
        max_turns=3,
        disable_skip_gate=True,
        skip_auto_archive=False,
    )
    assert coordinator.run(args) == 0
    assert "focused diagnostic run" in capsys.readouterr().out


def test_run_product_user_sessions_timeout_uses_process_group_termination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import signal
    import subprocess
    from unittest.mock import MagicMock

    script = tmp_path / "scripts" / "product_user_session.py"
    script.parent.mkdir(parents=True)
    script.write_text("# stub\n", encoding="utf-8")
    config = tmp_path / "config" / "product_user_sessions.json"
    config.parent.mkdir(parents=True)
    config.write_text("{}", encoding="utf-8")
    registry = tmp_path / "config" / "repo_review_registry.json"
    registry.write_text("{}", encoding="utf-8")
    output_dir = tmp_path / "out"
    output_dir.mkdir()

    monkeypatch.setattr(coordinator, "PRODUCT_USER_SESSIONS_TIMEOUT_SECONDS", 1)
    monkeypatch.setattr(coordinator, "PRODUCT_USER_SESSIONS_TERM_GRACE_SECONDS", 2)

    mock_proc = MagicMock()
    mock_proc.pid = 4242
    mock_proc.poll.return_value = None
    mock_proc.wait.side_effect = [
        subprocess.TimeoutExpired(cmd=["python"], timeout=1),
        None,
    ]
    mock_proc.returncode = -15

    popen_calls: list[dict[str, object]] = []
    killpg_calls: list[tuple[int, int]] = []

    def fake_popen(_cmd, **kwargs):
        popen_calls.append(kwargs)
        return mock_proc

    monkeypatch.setattr(coordinator.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(coordinator.os, "getpgid", lambda _pid: 4242)

    def capture_killpg(pgid: int, sig: int) -> None:
        killpg_calls.append((pgid, sig))

    monkeypatch.setattr(coordinator.os, "killpg", capture_killpg)

    args = SimpleNamespace(
        repos=None,
        output_dir=str(output_dir),
        registry=str(registry),
        agents=None,
    )
    result = coordinator.run_product_user_sessions(args)
    assert result is not None
    assert result.succeeded is False
    assert "timed out after 1s" in result.notes
    assert popen_calls and popen_calls[0].get("start_new_session") is True
    assert killpg_calls == [(4242, signal.SIGTERM)]


def test_deliberate_break_coordinator_timeout_without_killpg_fails_regression(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Acceptance for #6536: SIGTERM-only teardown must fail the coordinator regression."""

    import contextlib
    import signal
    import subprocess
    from unittest.mock import MagicMock

    def broken_terminate(proc: subprocess.Popen[bytes], *, term_grace_seconds: int) -> bool:
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=term_grace_seconds)
        return False

    monkeypatch.setattr(coordinator, "_terminate_subprocess_group", broken_terminate)

    script = tmp_path / "scripts" / "product_user_session.py"
    script.parent.mkdir(parents=True)
    script.write_text("# stub\n", encoding="utf-8")
    config = tmp_path / "config" / "product_user_sessions.json"
    config.parent.mkdir(parents=True)
    config.write_text("{}", encoding="utf-8")
    registry = tmp_path / "config" / "repo_review_registry.json"
    registry.write_text("{}", encoding="utf-8")
    output_dir = tmp_path / "out"
    output_dir.mkdir()

    monkeypatch.setattr(coordinator, "PRODUCT_USER_SESSIONS_TIMEOUT_SECONDS", 1)
    monkeypatch.setattr(coordinator, "PRODUCT_USER_SESSIONS_TERM_GRACE_SECONDS", 2)

    mock_proc = MagicMock()
    mock_proc.pid = 4242
    mock_proc.poll.return_value = None
    mock_proc.wait.side_effect = [
        subprocess.TimeoutExpired(cmd=["python"], timeout=1),
        None,
    ]
    mock_proc.returncode = -15

    popen_calls: list[dict[str, object]] = []
    killpg_calls: list[tuple[int, int]] = []

    def fake_popen(_cmd, **kwargs):
        popen_calls.append(kwargs)
        return mock_proc

    monkeypatch.setattr(coordinator.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(coordinator.os, "getpgid", lambda _pid: 4242)

    def capture_killpg(pgid: int, sig: int) -> None:
        killpg_calls.append((pgid, sig))

    monkeypatch.setattr(coordinator.os, "killpg", capture_killpg)

    args = SimpleNamespace(
        repos=None,
        output_dir=str(output_dir),
        registry=str(registry),
        agents=None,
    )
    coordinator.run_product_user_sessions(args)
    with pytest.raises(AssertionError):
        assert killpg_calls == [(4242, signal.SIGTERM)]
