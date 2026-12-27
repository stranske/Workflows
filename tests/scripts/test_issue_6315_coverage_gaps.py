"""Coverage gaps for Workflows#6315 ranked targets."""

from __future__ import annotations

import base64
import copy
import importlib
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import scripts.check_checks_reported as reporter
import scripts.repo_review_coordinator as coordinator
import scripts.repo_review_round2_runner as round2
from scripts import langsmith_fleet
from scripts.runner_lib import acceptance_gate

ROOT = Path(__file__).resolve().parents[2]

_check_contract = importlib.import_module("tests.scripts.test_check_checks_reported")
HEAD = _check_contract.HEAD
BASE = _check_contract.BASE
fixture_transport = _check_contract.fixture_transport

_round2_tests = importlib.import_module("tests.scripts.repo_review.test_repo_review_round2_runner")
_write_round1_findings = _round2_tests._write_round1_findings
_write_round1_provenance = _round2_tests._write_round1_provenance
_round2_cache_inputs = _round2_tests._round2_cache_inputs
_run_args = _round2_tests._run_args


def _load_ledger(monkeypatch, tmp_path: Path):
    utils_mod = types.ModuleType("utils")
    paths_mod = types.ModuleType("utils.paths")
    paths_mod.proj_path = lambda: tmp_path
    monkeypatch.setitem(sys.modules, "utils", utils_mod)
    monkeypatch.setitem(sys.modules, "utils.paths", paths_mod)
    sys.modules.pop("scripts.ledger_validate", None)
    return importlib.import_module("scripts.ledger_validate")


def test_collect_rejects_latest_run_inventory_with_mismatched_head_sha(monkeypatch):
    bad_run = {
        "id": 101,
        "workflow_id": 1,
        "head_sha": "f" * 40,
        "event": "pull_request",
        "path": ".github/workflows/gate.yml",
        "run_number": 1,
        "run_attempt": 1,
        "check_suite_id": 1,
    }

    monkeypatch.setattr(
        reporter, "complete_workflow_runs", lambda *_args, **_kwargs: ([bad_run], [])
    )
    with pytest.raises(reporter.UnknownEvidence, match="different head"):
        reporter.collect(
            reporter.Evidence(fixture_transport()), "o/r", 1, HEAD, "pull_request", "opened"
        )


def test_collect_flags_ruleset_workflow_requirements():
    rules = [{"type": "workflows", "parameters": {}}]

    def with_rules(endpoint):
        if "/rules/branches/" in endpoint:
            return [rules]
        return fixture_transport()(endpoint)

    result = reporter.collect(
        reporter.Evidence(with_rules), "o/r", 1, HEAD, "pull_request", "opened"
    )
    assert any("unsupported rule topology" in item for item in result["unknown"])


def test_collect_records_head_topology_equivalence_for_scenario_workflows(monkeypatch):
    scenario_path = ".github/workflows/selftest-reusable-ci.yml"
    trusted = __import__("yaml").load(
        (ROOT / scenario_path).read_bytes(),
        Loader=reporter.WorkflowLoader,
    )
    head_doc = copy.deepcopy(trusted)

    def transport(endpoint):
        if "/files?" in endpoint:
            return [[{"filename": scenario_path}]]
        if scenario_path in endpoint and "ref=" in endpoint:
            doc = trusted if BASE in endpoint else head_doc
            payload = __import__("yaml").dump(doc)
            return [
                {
                    "encoding": "base64",
                    "content": base64.b64encode(payload.encode()).decode(),
                }
            ]
        if "/contents/.github/workflows?" in endpoint:
            return [[{"path": scenario_path, "sha": "d" * 40}]]
        return fixture_transport()(endpoint)

    monkeypatch.setattr(reporter, "root_topology_equivalent", lambda base, head, path: True)
    result = reporter.collect(
        reporter.Evidence(transport), "o/r", 1, HEAD, "pull_request", "opened"
    )
    source = next(item for item in result["workflow_sources"] if item["path"] == scenario_path)
    assert source["head_topology_ref"] == HEAD
    assert source["topology_adjudication"].startswith("only exact helper pin")


def test_collect_loads_gate_publishers_for_non_pr_event_when_gate_required():
    captured: list[str] = []
    base = fixture_transport()

    def transport(endpoint):
        captured.append(endpoint)
        if endpoint.endswith("/branches/main") and "/rules/branches/" not in endpoint:
            return [{"protected": True}]
        if endpoint.endswith("/protection"):
            return [
                {
                    "required_status_checks": {
                        "contexts": [],
                        "checks": [{"context": "Gate / gate", "app_id": 15368}],
                    }
                }
            ]
        if "/rules/branches/" in endpoint:
            return [[]]
        if "event=pull_request&" in endpoint or endpoint.endswith("event=pull_request"):
            return [
                {
                    "total_count": 1,
                    "workflow_runs": [
                        {
                            "id": 502,
                            "workflow_id": 4,
                            "event": "pull_request",
                            "head_sha": HEAD,
                            "path": ".github/workflows/pr-00-gate.yml",
                            "run_number": 2,
                            "run_attempt": 1,
                            "check_suite_id": 10,
                        }
                    ],
                }
            ]
        if "/actions/runs/502/jobs?" in endpoint:
            return [{"total_count": 0, "jobs": []}]
        if "/actions/runs?" in endpoint and "pull_request_target" in endpoint:
            return [{"total_count": 0, "workflow_runs": []}]
        return base(endpoint)

    reporter.collect(
        reporter.Evidence(transport),
        "o/r",
        1,
        HEAD,
        "pull_request_target",
        "opened",
    )
    assert any("event=pull_request" in endpoint for endpoint in captured)
    assert any("actions/runs/502/jobs" in endpoint for endpoint in captured)


def test_validate_docs_drift_output_reports_json_parse_errors(tmp_path: Path) -> None:
    path = tmp_path / "scan.json"
    path.write_text("{not-json", encoding="utf-8")
    valid, message = coordinator.validate_docs_drift_output(path, expected_doc_count=1)
    assert valid is False
    assert "cannot parse" in message


def test_should_skip_cycle_without_prior_converged(tmp_path: Path) -> None:
    skip, reason = coordinator.should_skip_cycle(tmp_path, "stranske/Example", ["codex"])
    assert skip is False
    assert "no prior cycle" in reason


def test_prepare_phase_retry_copies_failed_log_for_round_one(tmp_path: Path) -> None:
    repo = "stranske/Example"
    safe = repo.replace("/", "__")
    failed_log = tmp_path / "logs" / "round1" / f"runner-{safe}.log"
    failed_log.parent.mkdir(parents=True)
    failed_log.write_text("round1 failure", encoding="utf-8")
    repair = coordinator.prepare_phase_retry(
        phase="round-1",
        repo=repo,
        output_dir=tmp_path,
        failed_log=failed_log,
        repair_number=1,
    )
    assert any(failed_log.name in path for path in repair["preserved"])


def test_prepare_phase_retry_skips_non_file_related_logs(tmp_path: Path) -> None:
    repo = "stranske/Example"
    safe = repo.replace("/", "__")
    log_dir = tmp_path / "logs" / "round1"
    log_dir.mkdir(parents=True)
    failed = log_dir / f"failed-{safe}.log"
    failed.write_text("failed", encoding="utf-8")
    (log_dir / f"runner-{safe}.log.1").mkdir()
    repair = coordinator.prepare_phase_retry(
        phase="round-1",
        repo=repo,
        output_dir=tmp_path,
        failed_log=failed,
        repair_number=1,
    )
    assert any("failed-" in path for path in repair["preserved"])


def test_current_repo_head_reports_empty_rev_parse_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        coordinator.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="  ", stderr=""),
    )
    head, error = coordinator.current_repo_head(tmp_path)
    assert head is None
    assert "git rev-parse failed" in str(error)


def test_validate_fleet_provenance_rejects_non_terminal_semantic_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = "stranske/Example"
    config = SimpleNamespace(repo=repo, local_path="Example")
    monkeypatch.setattr(coordinator, "current_repo_head", lambda _path: ("a" * 40, None))
    state_mod = importlib.import_module("scripts.repo_review_state")
    state = state_mod.load_state(tmp_path, repo)
    state_mod.transition(state, status="round1-complete")
    state_mod.save_state(tmp_path, state)
    (tmp_path / "round2" / "stranske__Example" / "converged.json").parent.mkdir(
        parents=True, exist_ok=True
    )
    (tmp_path / "round2" / "stranske__Example" / "converged.json").write_text("{}\n")
    monkeypatch.setattr(coordinator, "validate_converged_set", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(coordinator, "validate_findings", lambda *_args, **_kwargs: [])
    audit = coordinator.validate_fleet_provenance(
        output_dir=tmp_path,
        repo_configs=[config],
        agents=["codex"],
        workspace_root=tmp_path,
    )
    assert any("semantic review state" in err for err in audit["repos"][0]["errors"])


def test_coordinator_run_skips_auto_archive_for_focused_repo_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry_path = tmp_path / "config" / "registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        coordinator,
        "load_registry",
        lambda _path: (
            tmp_path,
            [],
            [SimpleNamespace(repo="stranske/Example", status="active", local_path="Example")],
            [],
        ),
    )
    monkeypatch.setattr(coordinator, "archive_prior_cycle", lambda *_args: {"archived": False})
    monkeypatch.setattr(
        coordinator,
        "coordinate_repo_with_restarts",
        lambda **_kwargs: {"ok": True},
    )
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda *_args, **kwargs: coordinator.StepResult(kwargs["name"], True, 0.01),
    )
    args = SimpleNamespace(
        output_dir=str(tmp_path / "out"),
        registry=str(registry_path),
        repos=["stranske/Example"],
        agents=["codex"],
        skip_preflight=True,
        skip_gitnexus_preflight=True,
        round1_timeout=1,
        round2_timeout=1,
        max_turns=1,
        repair_attempts=0,
        docs_drift_timeout=1,
        disable_skip_gate=True,
        skip_auto_archive=False,
        skip_docs_drift=True,
        workspace_root=str(tmp_path),
        workflows_steward_root=str(tmp_path),
        docs_config=str(tmp_path / "docs.yml"),
    )
    coordinator.run(args)
    assert "focused diagnostic run" in capsys.readouterr().out


def test_coordinate_repo_snapshots_converged_before_body_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = "stranske/Example"
    output_dir = tmp_path / "review"
    repo_dir = output_dir / "round2" / "stranske__Example"
    repo_dir.mkdir(parents=True)
    converged = repo_dir / "converged.json"
    converged.write_text('{"ready": true}\n', encoding="utf-8")
    baseline = repo_dir / "converged.pre-body-writer.json"

    def succeed(*_args, **kwargs):
        return coordinator.StepResult(kwargs["name"], True, 0.01)

    monkeypatch.setattr(
        coordinator, "run_subprocess_with_repairs", lambda *a, **k: (succeed(*a, **k), [], [])
    )
    coordinator.coordinate_repo(
        repo=repo,
        output_dir=output_dir,
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "registry.json",
        agents=["codex", "claude"],
        log_dir=output_dir / "logs",
        round1_timeout=1,
        round2_timeout=1,
        max_turns=1,
        skip_gate_enabled=False,
        repair_attempts=0,
    )
    assert baseline.is_file()
    assert baseline.read_text(encoding="utf-8") == converged.read_text(encoding="utf-8")


def test_bulk_check_commits_on_empty_input_returns_empty_dict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    batch = Mock()
    monkeypatch.setattr(ledger_validate, "_git_cat_file_batch_check", batch)
    assert ledger_validate._bulk_check_commits([]) == {}
    batch.assert_not_called()


def test_with_auth_token_leaves_non_http_urls_unmodified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    assert ledger_validate._with_auth_token("git@github.com:owner/repo.git", "tok") == (
        "git@github.com:owner/repo.git"
    )


def test_git_show_files_splits_nul_delimited_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    monkeypatch.setattr(
        ledger_validate.subprocess,
        "check_output",
        lambda *a, **k: b"README.md\x00docs/a.md\x00",
    )
    assert ledger_validate._git_show_files("abc") == ["README.md", "docs/a.md"]


def test_make_gate_venv_raises_when_interpreter_missing(monkeypatch, tmp_path):
    class HollowBuilder:
        def __init__(self, *, with_pip: bool, clear: bool):
            self.with_pip = with_pip

        def create(self, root):
            Path(root).joinpath("bin").mkdir(parents=True)

    monkeypatch.setattr(acceptance_gate.venv, "EnvBuilder", HollowBuilder)
    with pytest.raises(OSError, match="virtualenv has no interpreter"):
        acceptance_gate.make_gate_venv()


def test_acceptance_gate_main_runs_commands_in_process_without_prepare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "ok.py").write_text("def test_ok():\n    assert True\n")
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps(
            {
                "markdown": "## Acceptance Criteria\n- [ ] `pytest ok.py` passes\n",
            }
        )
    )
    output = tmp_path / "out.json"
    appendix = tmp_path / "appendix.txt"
    appendix.write_text("keep me", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "acceptance_gate.py",
            "--plan",
            str(plan),
            "--cwd",
            str(tmp_path),
            "--output",
            str(output),
            "--appendix",
            str(appendix),
        ],
    )
    acceptance_gate.main()
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["results"][0]["exit_code"] == 0
    assert appendix.read_text(encoding="utf-8") == "keep me"


def test_resolve_registry_entry_skips_malformed_alias_lists() -> None:
    registry = {
        "repos": [
            {
                "repo": "stranske/Demo",
                "surface": "api",
                "aliases": "not-a-list",
            }
        ]
    }
    assert langsmith_fleet.resolve_registry_entry(registry, "stranske/Demo", "api") is not None
    assert langsmith_fleet.resolve_registry_entry(registry, "stranske/Demo", "alias") is None


def test_validate_registry_rejects_empty_alias_strings() -> None:
    registry = copy.deepcopy(
        langsmith_fleet.load_registry(ROOT / "config/langsmith_fleet_registry.json")
    )
    entry = next(item for item in registry["repos"] if item.get("aliases"))
    entry["aliases"] = ["", "dup"]
    with pytest.raises(ValueError, match="must be a non-empty string"):
        langsmith_fleet.validate_registry(registry)


def test_validate_registry_rejects_duplicate_alias_surface_keys() -> None:
    registry = copy.deepcopy(
        langsmith_fleet.load_registry(ROOT / "config/langsmith_fleet_registry.json")
    )
    entry = next(item for item in registry["repos"] if item.get("aliases"))
    entry["aliases"] = ["alias-6315-dup", "alias-6315-dup"]
    with pytest.raises(ValueError, match="duplicate repo/surface mapping"):
        langsmith_fleet.validate_registry(registry)


def test_validate_registry_rejects_duplicate_normalized_aliases_in_one_entry() -> None:
    registry = copy.deepcopy(
        langsmith_fleet.load_registry(ROOT / "config/langsmith_fleet_registry.json")
    )
    entry = next(item for item in registry["repos"] if item.get("aliases"))
    entry["aliases"] = [" alias-6315 ", "alias-6315"]
    with pytest.raises(ValueError, match="duplicate repo/surface mapping"):
        langsmith_fleet.validate_registry(registry)


def test_validate_registry_rejects_non_list_aliases_when_key_present() -> None:
    registry = copy.deepcopy(
        langsmith_fleet.load_registry(ROOT / "config/langsmith_fleet_registry.json")
    )
    entry = next(item for item in registry["repos"] if item.get("aliases"))
    entry["aliases"] = "not-a-list"
    with pytest.raises(ValueError, match="must be a list when present"):
        langsmith_fleet.validate_registry(registry)


def test_round2_input_manifest_rejects_non_object_provenance(tmp_path: Path) -> None:
    repo = "stranske/Example"
    findings = tmp_path / "findings.json"
    findings.write_text("{}", encoding="utf-8")
    findings.with_name("findings.provenance.json").write_text("[]", encoding="utf-8")
    manifest, error = round2.round2_input_manifest(
        repo=repo, turn=1, agent="codex", round1_paths={"codex": findings}
    )
    assert manifest is None
    assert "must be an object" in error


def test_round2_input_manifest_reports_prior_turn_read_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, output_dir, agents = _round2_cache_inputs(tmp_path, monkeypatch)
    prior = round2.round2_turn_path(output_dir, repo, 1, "codex")
    prior.parent.mkdir(parents=True, exist_ok=True)
    prior.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        round2,
        "_sha256_file",
        lambda path: (_ for _ in ()).throw(OSError("gone")) if path == prior else "x",
    )
    manifest, error = round2.round2_input_manifest(
        repo=repo,
        turn=2,
        agent="codex",
        round1_paths=agents,
        prior_turn_paths=[prior],
    )
    assert manifest is None
    assert "cannot read prior turn input" in error


def test_reusable_turn_output_requires_output_sha256_and_matching_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "turn.json"
    output.write_text("{}", encoding="utf-8")
    manifest_path = round2.round2_input_manifest_path(output)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps({}), encoding="utf-8")
    reusable, error = round2.reusable_turn_output(out_path=output, expected_manifest={})
    assert not reusable
    assert error == "input manifest is missing output_sha256"

    manifest_path.write_text(json.dumps({"output_sha256": "dead"}), encoding="utf-8")
    reusable, error = round2.reusable_turn_output(out_path=output, expected_manifest={})
    assert not reusable
    assert "does not match its input manifest receipt" in error


def test_verify_turn_input_binding_surfaces_manifest_build_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, output_dir, agents = _round2_cache_inputs(tmp_path, monkeypatch)
    out_path = round2.round2_turn_path(output_dir, repo, 1, "codex")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        round2,
        "round2_input_manifest",
        lambda **_kwargs: (None, "manifest unavailable"),
    )
    errors = round2.verify_turn_input_binding(
        repo=repo,
        turn=1,
        agent="codex",
        out_path=out_path,
        round1_paths=agents,
    )
    assert errors == ["manifest unavailable"]


def test_preserve_stale_turn_output_reports_move_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_path = tmp_path / "turn-1" / "codex.json"
    out_path.parent.mkdir(parents=True)
    out_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        round2.Path,
        "replace",
        lambda self, _target: (_ for _ in ()).throw(OSError("denied")),
    )
    message = round2.preserve_stale_turn_output(
        output_dir=tmp_path, repo="stranske/Example", out_path=out_path
    )
    assert "cannot preserve stale turn artifacts" in message


def test_discover_round1_agents_ignores_missing_roots_and_non_directories(
    tmp_path: Path,
) -> None:
    assert round2.discover_round1_agents(tmp_path, "stranske/Example") == {}
    round1 = tmp_path / "round1"
    round1.mkdir()
    (round1 / "codex").mkdir()
    (round1 / "notes.txt").write_text("x", encoding="utf-8")
    assert round2.discover_round1_agents(tmp_path, "stranske/Example") == {}


def test_validate_reviewed_source_commit_surfaces_subprocess_and_provenance_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args, **_kwargs):
        raise OSError("git unavailable")

    monkeypatch.setattr(round2.subprocess, "run", boom)
    assert "cannot resolve reviewed repo HEAD" in round2.validate_reviewed_source_commit(
        tmp_path, {}
    )

    monkeypatch.setattr(
        round2.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="a" * 40, stderr=""),
    )
    findings = tmp_path / "findings.json"
    findings.write_text("{}", encoding="utf-8")
    findings.with_name("findings.provenance.json").write_text("not-json", encoding="utf-8")
    agents = {"codex": findings}
    assert "cannot read codex round-1 provenance" in round2.validate_reviewed_source_commit(
        tmp_path, agents
    )
    findings.with_name("findings.provenance.json").write_text("[]", encoding="utf-8")
    assert "does not match reviewed repo HEAD" in round2.validate_reviewed_source_commit(
        tmp_path, agents
    )


def test_run_aborts_dry_run_after_failed_turn_with_exit_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, output_dir, agents = _round2_cache_inputs(tmp_path, monkeypatch)
    (tmp_path / "reviewed").mkdir()
    monkeypatch.setattr(
        round2,
        "load_registry",
        lambda _path: (tmp_path, [], [SimpleNamespace(repo=repo, local_path="reviewed")], []),
    )
    monkeypatch.setattr(round2, "resolve_negotiation_agents", lambda *_args: agents)
    monkeypatch.setattr(round2, "validate_reviewed_source_commit", lambda *_args: "")
    monkeypatch.setattr(
        round2,
        "run_one_turn",
        lambda **_kwargs: {
            label: round2.AgentTurnResult(
                label, 1, Path(f"{label}.json"), False, True, error="fail"
            )
            for label in agents
        },
    )
    assert round2.run(_run_args(repo, output_dir, tmp_path / "registry.json", dry_run=True)) == 2


def test_run_returns_three_when_converged_validation_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, output_dir, agents = _round2_cache_inputs(tmp_path, monkeypatch)
    (tmp_path / "reviewed").mkdir()
    monkeypatch.setattr(
        round2,
        "load_registry",
        lambda _path: (tmp_path, [], [SimpleNamespace(repo=repo, local_path="reviewed")], []),
    )
    monkeypatch.setattr(round2, "resolve_negotiation_agents", lambda *_args: agents)
    monkeypatch.setattr(round2, "validate_reviewed_source_commit", lambda *_args: "")
    turn_outputs = {
        "codex": {
            "agent": "codex",
            "turn": 1,
            "marks": [
                {"source_agent": "codex", "candidate_index": 1, "mark": "agree-keep"},
                {"source_agent": "claude", "candidate_index": 1, "mark": "agree-keep"},
            ],
        },
        "claude": {
            "agent": "claude",
            "turn": 1,
            "marks": [
                {"source_agent": "codex", "candidate_index": 1, "mark": "agree-keep"},
                {"source_agent": "claude", "candidate_index": 1, "mark": "agree-keep"},
            ],
        },
    }
    monkeypatch.setattr(
        round2,
        "run_one_turn",
        lambda **_kwargs: {
            label: round2.AgentTurnResult(
                label, 1, round2.round2_turn_path(output_dir, repo, 1, label), True, True
            )
            for label in agents
        },
    )
    monkeypatch.setattr(round2, "load_turn", lambda path: turn_outputs[path.stem])
    monkeypatch.setattr(round2, "validate_or_die", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(round2, "validate_converged_set", lambda *_args, **_kwargs: ["broken"])

    assert round2.run(_run_args(repo, output_dir, tmp_path / "registry.json")) == 3


def test_run_marks_deadlocked_meta_in_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, output_dir, agents = _round2_cache_inputs(tmp_path, monkeypatch)
    for label, path in agents.items():
        _write_round1_findings(path, agent=label, repo=repo, candidates=[])
    (tmp_path / "reviewed").mkdir()
    transitions: list[str] = []
    monkeypatch.setattr(
        round2,
        "load_registry",
        lambda _path: (tmp_path, [], [SimpleNamespace(repo=repo, local_path="reviewed")], []),
    )
    monkeypatch.setattr(round2, "resolve_negotiation_agents", lambda *_args: agents)
    monkeypatch.setattr(round2, "validate_reviewed_source_commit", lambda *_args: "")
    monkeypatch.setattr(round2, "validate_converged_set", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        round2,
        "synthesize_converged",
        lambda **_kwargs: {
            "converged_candidates": [],
            "deadlocked_candidates": [],
            "dropped_candidates": [],
            "deadlocked_meta": {"title": "stuck"},
            "meta_candidate": None,
        },
    )
    monkeypatch.setattr(round2, "load_state", lambda *_args: SimpleNamespace())
    monkeypatch.setattr(round2, "begin_attempt", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(round2, "finish_attempt", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(round2, "record_round2_converged", lambda *_args: None)
    monkeypatch.setattr(
        round2, "transition", lambda *_args, **kwargs: transitions.append(kwargs["status"])
    )
    monkeypatch.setattr(round2, "save_state", lambda *_args: None)
    assert round2.run(_run_args(repo, output_dir, tmp_path / "registry.json", dry_run=False)) == 0
    assert transitions == ["round2-deadlocked"]
