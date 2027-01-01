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


def _scenario_topology_base_and_head_docs(scenario_path: str) -> tuple[dict, dict]:
    """PR-head workflow on disk and merge-base doc the real topology predicate accepts."""
    head_doc = __import__("yaml").load(
        (ROOT / scenario_path).read_bytes(),
        Loader=reporter.WorkflowLoader,
    )
    base_doc = copy.deepcopy(head_doc)
    for key, job in base_doc.get("jobs", {}).items():
        uses = job.get("uses", "")
        if isinstance(uses, str) and uses.startswith("./.github/workflows/"):
            with_values = job.get("with", {})
            if with_values.get("workflows_ref") == "${{ github.sha }}":
                with_values["workflows_ref"] = "main"
        if key == "select-scenarios" and scenario_path in reporter.SCENARIO_PATHS:
            for step in job.get("steps", []):
                if step.get("name") != "Select scenarios":
                    continue
                env = step.get("env", {})
                for name in ("PR_HEAD_SHA", "PR_BASE_SHA"):
                    env.pop(name, None)
                code = step.get("run", "")
                code = code.replace(
                    "from scripts.reusable_ci_scope import SelectionOptions, describe_selection, select_scenarios, scenario_matrix_receipt",
                    "from scripts.reusable_ci_scope import SelectionOptions, describe_selection, select_scenarios",
                )
                observer = (
                    'print("SCENARIO_MATRIX_RECEIPT=" + json.dumps(scenario_matrix_receipt("'
                    + scenario_path
                    + '", changed_files, matrix, selected), sort_keys=True))\n'
                )
                step["run"] = code.replace(observer, "")
    assert reporter.root_topology_equivalent(base_doc, head_doc, scenario_path)
    return base_doc, head_doc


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


def test_collect_records_head_topology_equivalence_for_scenario_workflows():
    scenario_path = ".github/workflows/selftest-reusable-ci.yml"
    base_doc, head_doc = _scenario_topology_base_and_head_docs(scenario_path)

    def transport(endpoint):
        if "/files?" in endpoint:
            return [[{"filename": scenario_path}]]
        if scenario_path in endpoint and "ref=" in endpoint:
            doc = base_doc if BASE in endpoint else head_doc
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

    result = reporter.collect(
        reporter.Evidence(transport), "o/r", 1, HEAD, "pull_request", "opened"
    )
    source = next(item for item in result["workflow_sources"] if item["path"] == scenario_path)
    assert source["head_topology_ref"] == HEAD
    assert source["topology_adjudication"].startswith("only exact helper pin")


def test_collect_head_topology_requires_root_topology_equivalence(monkeypatch):
    scenario_path = ".github/workflows/selftest-reusable-ci.yml"
    base_doc, head_doc = _scenario_topology_base_and_head_docs(scenario_path)

    def transport(endpoint):
        if "/files?" in endpoint:
            return [[{"filename": scenario_path}]]
        if scenario_path in endpoint and "ref=" in endpoint:
            doc = base_doc if BASE in endpoint else head_doc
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

    monkeypatch.setattr(reporter, "root_topology_equivalent", lambda *_args, **_kwargs: False)
    result = reporter.collect(
        reporter.Evidence(transport), "o/r", 1, HEAD, "pull_request", "opened"
    )
    source = next(item for item in result["workflow_sources"] if item["path"] == scenario_path)
    assert "head_topology_ref" not in source
    assert any(
        scenario_path in item and "merge-ref topology needs adjudication" in item
        for item in result["unknown"]
    )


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
    assert langsmith_fleet.resolve_registry_entry(registry, "stranske/Demo", "n") is None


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


# ---------------------------------------------------------------------------
# Workflows#6315 closer repair: remaining ranked gaps
# ---------------------------------------------------------------------------

_NOW = round2.datetime(2026, 12, 28, 12, 0, tzinfo=round2.UTC)  # a Monday


def _capacity_log(tmp_path: Path, text: str) -> Path:
    log = tmp_path / "claude.log"
    log.write_text(text, encoding="utf-8")
    return log


def test_langsmith_validate_registry_accepts_empty_alias_list() -> None:
    registry = copy.deepcopy(
        langsmith_fleet.load_registry(ROOT / "config/langsmith_fleet_registry.json")
    )
    entry = next(item for item in registry["repos"] if item.get("aliases"))
    entry["aliases"] = []
    langsmith_fleet.validate_registry(registry)
    entry["aliases"] = None
    langsmith_fleet.validate_registry(registry)


def test_event_applies_continues_when_branches_ignore_does_not_exclude() -> None:
    workflow = {"on": {"pull_request": {"types": ["opened"], "branches-ignore": ["release/*"]}}}
    applies, reason = reporter.event_applies(
        workflow, "pull_request", "opened", "main", ["README.md"]
    )
    assert applies is True
    assert "filters apply" in reason


def test_legacy_python_receipt_ignores_untimestamped_log_lines() -> None:
    log = "not a timestamped line\n2026-01-01T00:00:00Z [command]/usr/bin/git log -1 --format=%H"
    with pytest.raises(reporter.UnknownEvidence, match="checkout/producer transcript ambiguous"):
        reporter.legacy_python_receipt(log, {})


def test_root_topology_equivalent_keeps_non_sha_pins_and_unmatched_env() -> None:
    path = sorted(reporter.SCENARIO_PATHS)[0]
    base = {
        "jobs": {
            "call": {"uses": "./.github/workflows/x.yml", "with": {"workflows_ref": "main"}},
            "select-scenarios": {
                "steps": [
                    {"name": "Other step"},
                    {"name": "Select scenarios", "env": {"PR_HEAD_SHA": "custom"}, "run": ""},
                ]
            },
        }
    }
    assert reporter.root_topology_equivalent(base, copy.deepcopy(base), path) is True
    head = copy.deepcopy(base)
    head["jobs"]["call"]["with"]["workflows_ref"] = "other"
    assert reporter.root_topology_equivalent(base, head, path) is False


def test_scenario_source_matrix_rejects_non_list_concatenation() -> None:
    producer = {
        "steps": [
            {
                "name": "Select scenarios",
                "run": "python - <<'PY'\nmatrix = 'a' + 'b'\nPY",
            }
        ]
    }
    with pytest.raises(reporter.UnknownEvidence, match="not constant"):
        reporter.scenario_source_matrix(producer)


def test_collect_ignores_unrelated_ruleset_rule_types():
    def with_rules(endpoint):
        if "/rules/branches/" in endpoint:
            return [[{"type": "deletion", "parameters": {}}]]
        return fixture_transport()(endpoint)

    result = reporter.collect(
        reporter.Evidence(with_rules), "o/r", 1, HEAD, "pull_request", "opened"
    )
    assert not any("unsupported rule topology" in item for item in result["unknown"])


def test_collect_gate_publishers_skip_non_gate_and_older_runs():
    captured: list[str] = []
    base = fixture_transport()

    def run(run_id, path, number):
        return {
            "id": run_id,
            "workflow_id": 4 if "gate" in path else 9,
            "event": "pull_request",
            "head_sha": HEAD,
            "path": path,
            "run_number": number,
            "run_attempt": 1,
            "check_suite_id": run_id,
        }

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
                    "total_count": 3,
                    "workflow_runs": [
                        run(502, ".github/workflows/pr-00-gate.yml", 2),
                        run(501, ".github/workflows/pr-00-gate.yml", 1),
                        run(503, ".github/workflows/ci.yml", 5),
                    ],
                }
            ]
        if "/actions/runs/" in endpoint and "/jobs?" in endpoint:
            return [{"total_count": 0, "jobs": []}]
        if "/actions/runs?" in endpoint and "pull_request_target" in endpoint:
            return [{"total_count": 0, "workflow_runs": []}]
        return base(endpoint)

    reporter.collect(reporter.Evidence(transport), "o/r", 1, HEAD, "pull_request_target", "opened")
    assert any("actions/runs/502/jobs" in endpoint for endpoint in captured)
    assert not any("actions/runs/501/jobs" in endpoint for endpoint in captured)
    assert not any("actions/runs/503/jobs" in endpoint for endpoint in captured)


def test_ledger_pull_request_head_repo_url_without_event_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    assert ledger_validate._pull_request_head_repo_url() is None


def test_ledger_prefetch_commits_returns_early_without_commit_shas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    ledger = tmp_path / "ledger.yml"
    ledger.write_text("tasks:\n  - id: t1\n    commit: ''\n", encoding="utf-8")
    bulk = Mock()
    monkeypatch.setattr(ledger_validate, "_bulk_check_commits", bulk)
    ledger_validate._prefetch_commits([ledger])
    bulk.assert_not_called()


def test_ledger_validate_falls_back_to_direct_script_imports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "scripts.belt_ledger_completion", None)
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    monkeypatch.delitem(sys.modules, "belt_ledger_completion", raising=False)
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    assert ledger_validate.duplicate_artifact_errors.__module__ == "belt_ledger_completion"
    sys.modules.pop("scripts.ledger_validate", None)


def test_prepare_phase_retry_copies_uncopied_related_log_without_failed_log(
    tmp_path: Path,
) -> None:
    repo = "stranske/Example"
    safe = repo.replace("/", "__")
    log_dir = tmp_path / "logs" / "round1"
    log_dir.mkdir(parents=True)
    related = log_dir / f"codex-{safe}.log"
    related.write_text("peer log", encoding="utf-8")
    repair = coordinator.prepare_phase_retry(
        phase="round-1",
        repo=repo,
        output_dir=tmp_path,
        failed_log=tmp_path / "missing.log",
        repair_number=1,
    )
    assert [Path(p).name for p in repair["preserved"]] == [related.name]


def test_prepare_phase_retry_unknown_phase_and_body_writer_without_baseline(
    tmp_path: Path,
) -> None:
    repo = "stranske/Example"
    failed = tmp_path / "failed.log"
    failed.write_text("boom", encoding="utf-8")
    repair = coordinator.prepare_phase_retry(
        phase="docs-drift",
        repo=repo,
        output_dir=tmp_path,
        failed_log=failed,
        repair_number=1,
    )
    assert repair["quarantined"] == []
    repair = coordinator.prepare_phase_retry(
        phase="body-writer",
        repo=repo,
        output_dir=tmp_path,
        failed_log=tmp_path / "absent.log",
        repair_number=2,
    )
    converged = tmp_path / "round2" / "stranske__Example" / "converged.json"
    assert not converged.exists()
    assert not any("pre-body-writer" in p for p in repair["preserved"])
    feedback = converged.with_name("body-writer-repair-feedback.txt")
    assert feedback.read_text(encoding="utf-8").endswith("insufficient.\n\n")


def test_run_subprocess_with_repairs_with_negative_budget_runs_nothing(tmp_path: Path) -> None:
    result, attempts, repairs = coordinator.run_subprocess_with_repairs(
        ["true"],
        cwd=tmp_path,
        log_path=tmp_path / "log.txt",
        name="round-1",
        timeout=1,
        repo="stranske/Example",
        output_dir=tmp_path,
        repair_attempts=-1,
    )
    assert result.succeeded is False
    assert attempts == [] and repairs == []


def test_coordinate_repo_with_restarts_negative_budget_returns_empty(tmp_path: Path) -> None:
    report = coordinator.coordinate_repo_with_restarts(
        repo="stranske/Example",
        output_dir=tmp_path,
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "registry.json",
        agents=["codex"],
        log_dir=tmp_path / "logs",
        round1_timeout=1,
        round2_timeout=1,
        max_turns=1,
        skip_gate_enabled=False,
        repair_attempts=-1,
    )
    assert report == {}


def test_prepare_head_drift_restart_without_repo_log_dir(tmp_path: Path) -> None:
    repair = coordinator.prepare_head_drift_restart(
        repo="stranske/Example",
        output_dir=tmp_path,
        log_dir=tmp_path / "logs",
        restart_number=1,
        failed_phase="round-2",
    )
    assert repair["preserved"] == []


def test_current_repo_head_returns_stripped_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        coordinator.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n", stderr=""),
    )
    assert coordinator.current_repo_head(tmp_path) == ("a" * 40, None)


def test_coordinate_repo_proceeds_to_round2_when_skip_gate_does_not_fire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    names: list[str] = []

    def succeed(*_args, **kwargs):
        names.append(kwargs["name"])
        return coordinator.StepResult(kwargs["name"], True, 0.01)

    monkeypatch.setattr(
        coordinator, "run_subprocess_with_repairs", lambda *a, **k: (succeed(*a, **k), [], [])
    )
    monkeypatch.setattr(coordinator, "should_skip_cycle", lambda *_args: (False, "changed"))
    report = coordinator.coordinate_repo(
        repo="stranske/Example",
        output_dir=tmp_path / "review",
        workflows_steward_root=tmp_path,
        registry_path=tmp_path / "registry.json",
        agents=["codex", "claude"],
        log_dir=tmp_path / "review" / "logs",
        round1_timeout=1,
        round2_timeout=1,
        max_turns=1,
        skip_gate_enabled=True,
        repair_attempts=0,
    )
    assert report["skip_gate_fired"] is False
    assert "round-2" in names


def test_coordinator_run_auto_archive_reports_nothing_when_not_archived(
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
    archive = Mock(return_value={"archived": False})
    monkeypatch.setattr(coordinator, "archive_prior_cycle", archive)
    monkeypatch.setattr(coordinator, "coordinate_repo_with_restarts", lambda **_kwargs: {})
    monkeypatch.setattr(
        coordinator,
        "run_subprocess",
        lambda *_args, **kwargs: coordinator.StepResult(kwargs["name"], True, 0.01),
    )
    args = SimpleNamespace(
        output_dir=str(tmp_path / "out"),
        registry=str(registry_path),
        repos=[],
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
    archive.assert_called_once()
    assert "auto-archive" not in capsys.readouterr().out


def test_reusable_turn_output_reports_unreadable_cached_output(tmp_path: Path) -> None:
    output = tmp_path / "turn.json"
    manifest_path = round2.round2_input_manifest_path(output)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps({"output_sha256": "abc"}), encoding="utf-8")
    reusable, error = round2.reusable_turn_output(out_path=output, expected_manifest={})
    assert not reusable
    assert "cannot read cached turn output" in error


def test_validate_reviewed_source_commit_accepts_matching_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        round2.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="a" * 40, stderr=""),
    )
    findings = tmp_path / "findings.json"
    findings.write_text("{}", encoding="utf-8")
    findings.with_name("findings.provenance.json").write_text(
        json.dumps({"source_commit": "a" * 40}), encoding="utf-8"
    )
    assert round2.validate_reviewed_source_commit(tmp_path, {"codex": findings}) == ""


def test_review_codex_binary_does_not_duplicate_bundled_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundled = tmp_path / "codex"
    bundled.write_text("", encoding="utf-8")
    monkeypatch.setattr(round2, "_BUNDLED_CODEX", bundled)
    monkeypatch.setattr(round2.shutil, "which", lambda _name: str(bundled))
    probes: list[list[str]] = []

    def probe(cmd, **_kwargs):
        probes.append(cmd)
        return SimpleNamespace(returncode=0, stdout="codex-cli 0.100.0", stderr="")

    monkeypatch.setattr(round2.subprocess, "run", probe)
    binary, error = round2._review_codex_binary("gpt-6.3-astra")
    assert binary is None and "requires codex-cli" in error
    assert probes == [[str(bundled), "--version"]]


def test_invoke_codex_reports_help_probe_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(round2, "_review_codex_binary", lambda _model: ("codex", ""))

    def boom(*_args, **_kwargs):
        raise OSError("no exec")

    monkeypatch.setattr(round2.subprocess, "run", boom)
    ok, info = round2.invoke_codex("p", cwd=tmp_path, log_file=tmp_path / "log", timeout=1)
    assert ok is False
    assert "could not inspect codex exec capabilities" in info


def test_resolve_claude_binary_skips_unversioned_and_empty_bundles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "Library" / "Application Support" / "Claude" / "claude-code"
    (root / "beta").mkdir(parents=True)
    (root / "2.1.5").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CODE_EXECPATH", raising=False)
    monkeypatch.setattr(round2.shutil, "which", lambda _name: "/fallback/claude")
    assert round2._resolve_claude_binary() == "/fallback/claude"


def test_read_claude_oauth_token_swallows_read_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def unreadable(**_kwargs):
        raise OSError("denied")

    monkeypatch.setattr(
        round2,
        "CLAUDE_OAUTH_TOKEN_FILE",
        SimpleNamespace(is_file=lambda: True, read_text=unreadable),
    )
    assert round2._read_claude_oauth_token() is None


def test_build_claude_env_omits_token_when_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(round2, "_read_claude_oauth_token", lambda: None)
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "inherited")
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in round2._build_claude_env()


def test_claude_capacity_reset_at_rejects_missing_unmarked_and_invalid_logs(
    tmp_path: Path,
) -> None:
    assert round2.claude_capacity_reset_at(tmp_path / "absent.log", now=_NOW) is None
    plain = _capacity_log(tmp_path, "authentication failed; resets 5pm")
    assert round2.claude_capacity_reset_at(plain, now=_NOW) is None
    no_reset = _capacity_log(tmp_path, "You've hit your session limit; try again later")
    assert round2.claude_capacity_reset_at(no_reset, now=_NOW) is None
    bad_minute = _capacity_log(tmp_path, "You've hit your session limit · resets 5:99am (UTC)")
    assert round2.claude_capacity_reset_at(bad_minute, now=_NOW) is None
    bad_zone = _capacity_log(tmp_path, "You've hit your session limit · resets 5pm (Bogus/Zone)")
    assert round2.claude_capacity_reset_at(bad_zone, now=_NOW) is None
    past_year = _capacity_log(
        tmp_path, "You've hit your session limit · resets 2020-01-01 at 9am (UTC)"
    )
    assert round2.claude_capacity_reset_at(past_year, now=_NOW) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("resets monday at 9am (UTC)", round2.datetime(2027, 1, 4, 9, 0, tzinfo=round2.UTC)),
        ("resets feb 29 at 9am (UTC)", round2.datetime(2028, 2, 29, 9, 0, tzinfo=round2.UTC)),
        ("resets jan 1 at 9am (UTC)", round2.datetime(2027, 1, 1, 9, 0, tzinfo=round2.UTC)),
        ("resets 9am (UTC)", round2.datetime(2026, 12, 29, 9, 0, tzinfo=round2.UTC)),
        ("resets 11:58am (UTC)", _NOW),
    ],
)
def test_claude_capacity_reset_at_rolls_forward_to_next_reset(
    tmp_path: Path, text: str, expected
) -> None:
    log = _capacity_log(tmp_path, f"You've hit your session limit · {text}")
    assert round2.claude_capacity_reset_at(log, now=_NOW) == expected


def test_claude_capacity_reset_at_accepts_naive_now(tmp_path: Path) -> None:
    log = _capacity_log(tmp_path, "You've hit your session limit · resets 1pm (UTC)")
    reset = round2.claude_capacity_reset_at(log, now=_NOW.replace(tzinfo=None))
    assert reset == round2.datetime(2026, 12, 28, 13, 0, tzinfo=round2.UTC)


def test_defer_for_claude_capacity_reports_unwritable_rejection_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = _capacity_log(tmp_path, "limit")
    round2.capacity_wait_path(log).mkdir()
    monkeypatch.setattr(round2, "provider_capacity_wait_max_seconds", lambda: 0)
    deferred, note = round2.defer_for_claude_capacity(
        log,
        _NOW + round2.timedelta(hours=5),
        now=_NOW.replace(tzinfo=None),
    )
    assert deferred is False
    assert "cannot record rejected Claude capacity deferral" in note


def test_invoke_claude_returns_rejected_capacity_deferral(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(round2, "_resolve_claude_binary", lambda: "claude")
    monkeypatch.setattr(round2, "_build_claude_env", lambda: {})
    monkeypatch.setattr(
        round2, "run_with_heartbeat", lambda *_a, **_k: SimpleNamespace(succeeded=False)
    )
    monkeypatch.setattr(round2, "claude_capacity_reset_at", lambda _log: _NOW)
    monkeypatch.setattr(round2, "defer_for_claude_capacity", lambda *_args: (False, "over budget"))
    ok, info = round2.invoke_claude(
        "p", cwd=tmp_path, additional_dirs=[], log_file=tmp_path / "log", timeout=1
    )
    assert (ok, info) == (False, "over budget")


def _scripted_turn(tmp_path, monkeypatch, *, manifests, preserve=None, retries=0, write=None):
    """Run ``run_one_turn`` with scripted per-call manifests for both agents."""
    repo, output_dir, agents = _round2_cache_inputs(tmp_path, monkeypatch)
    counts: dict[str, int] = {}

    def manifest(**kwargs):
        agent = kwargs["agent"]
        counts[agent] = counts.get(agent, 0) + 1
        return manifests(agent, counts[agent])

    preserved: dict[str, int] = {}

    def preserve_stub(**kwargs):
        label = kwargs["out_path"].stem
        preserved[label] = preserved.get(label, 0) + 1
        return preserve(label, preserved[label]) if preserve else ""

    def invoke(_label, _prompt, **kwargs):
        kwargs["progress_files"][0].write_text("{}\n", encoding="utf-8")
        return True, "ok"

    monkeypatch.setattr(round2, "round2_input_manifest", manifest)
    monkeypatch.setattr(round2, "preserve_stale_turn_output", preserve_stub)
    monkeypatch.setattr(round2, "build_prompt", lambda **_kwargs: "prompt")
    monkeypatch.setattr(round2, "invoke_agent", invoke)
    monkeypatch.setattr(round2.time, "sleep", lambda _s: None)
    if write is not None:
        monkeypatch.setattr(round2, "write_turn_input_manifest", write)
    results = round2.run_one_turn(
        repo=repo,
        turn=1,
        output_dir=output_dir,
        repo_path=tmp_path / "repo",
        workspace_root=tmp_path,
        agents=agents,
        additional_dirs=[tmp_path],
        timeout=1,
        retries=retries,
        dry_run=False,
        log_dir=tmp_path / "logs",
    )
    return results, preserved


def test_run_one_turn_preserves_then_stops_when_manifest_vanishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results, preserved = _scripted_turn(
        tmp_path,
        monkeypatch,
        manifests=lambda agent, n: ({"agent": agent}, "") if n == 1 else (None, "vanished"),
        preserve=lambda _label, n: "" if n == 1 else "denied",
        retries=1,
    )
    assert all(r.error == "denied" for r in results.values())
    assert preserved == {"codex": 2, "claude": 2}


def test_run_one_turn_stops_when_changed_inputs_cannot_be_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results, _ = _scripted_turn(
        tmp_path,
        monkeypatch,
        manifests=lambda agent, n: ({"agent": agent, "v": min(n, 2)}, ""),
        preserve=lambda _label, _n: "denied",
        retries=1,
    )
    assert all(r.error == "denied" and r.spawned for r in results.values())


def test_run_one_turn_reports_manifest_write_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_write(**_kwargs):
        raise OSError("read-only")

    results, _ = _scripted_turn(
        tmp_path,
        monkeypatch,
        manifests=lambda agent, _n: ({"agent": agent}, ""),
        write=fail_write,
    )
    assert all("cannot write round-2 input manifest" in r.error for r in results.values())


def test_run_one_turn_binding_fails_when_shared_manifest_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results, preserved = _scripted_turn(
        tmp_path,
        monkeypatch,
        manifests=lambda agent, n: ({"agent": agent}, "") if n <= 2 else (None, "gone"),
        preserve=lambda _label, _n: "denied",
    )
    for result in results.values():
        assert not result.succeeded
        assert result.error == "pair input binding: gone; denied"
    assert preserved == {"codex": 1, "claude": 1}


def test_run_one_turn_returns_preserve_error_for_stale_cached_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, output_dir, agents = _round2_cache_inputs(tmp_path, monkeypatch)
    for label in agents:
        out = round2.round2_turn_path(output_dir, repo, 1, label)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(round2, "preserve_stale_turn_output", lambda **_kwargs: "denied")
    monkeypatch.setattr(
        round2, "invoke_agent", lambda *_a, **_k: pytest.fail("must not spawn after failure")
    )
    results = round2.run_one_turn(
        repo=repo,
        turn=1,
        output_dir=output_dir,
        repo_path=tmp_path / "repo",
        workspace_root=tmp_path,
        agents=agents,
        additional_dirs=[tmp_path],
        timeout=1,
        retries=0,
        dry_run=False,
        log_dir=tmp_path / "logs",
    )
    assert all(r.error == "denied" and not r.spawned for r in results.values())


def test_run_one_turn_dry_run_binding_failure_keeps_cached_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, output_dir, agents = _round2_cache_inputs(tmp_path, monkeypatch)
    _round2_tests._write_attested_turn_cache(repo=repo, output_dir=output_dir, agents=agents)
    real_manifest = round2.round2_input_manifest
    calls = {"n": 0}

    def manifest(**kwargs):
        calls["n"] += 1
        return (None, "vanished") if calls["n"] == 4 else real_manifest(**kwargs)

    monkeypatch.setattr(round2, "round2_input_manifest", manifest)
    monkeypatch.setattr(
        round2, "preserve_stale_turn_output", lambda **_k: pytest.fail("dry-run must not move")
    )
    results = round2.run_one_turn(
        repo=repo,
        turn=1,
        output_dir=output_dir,
        repo_path=tmp_path / "repo",
        workspace_root=tmp_path,
        agents=agents,
        additional_dirs=[tmp_path],
        timeout=1,
        retries=0,
        dry_run=True,
        log_dir=tmp_path / "logs",
    )
    assert all(r.error == "pair input binding: vanished" for r in results.values())
    assert all(r.output_path.is_file() for r in results.values())


def test_validate_or_die_accepts_valid_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(round2, "validate_turn_output", lambda *_a, **_k: [])
    assert round2.validate_or_die({}, Path("turn.json"), "stranske/Example") is None
    monkeypatch.setattr(round2, "validate_turn_output", lambda *_a, **_k: ["bad"])
    with pytest.raises(SystemExit, match="failed schema validation"):
        round2.validate_or_die({}, Path("turn.json"), "stranske/Example")


def test_index_round1_candidates_skips_non_dict_entries(tmp_path: Path) -> None:
    path = tmp_path / "findings.json"
    path.write_text(json.dumps({"candidates": ["junk", {"title": "real"}]}), encoding="utf-8")
    index = round2.index_round1_candidates({"codex": path})
    assert index == {round2.CandidateKey("codex", 2): {"title": "real"}}


def test_compute_convergence_and_meta_keep_latest_turn_when_older_follows() -> None:
    key = round2.CandidateKey("codex", 1)
    history = [
        {"from_agent": "claude", "turn": 2, "mark": "agree-keep"},
        {"from_agent": "claude", "turn": 1, "mark": "disagree-drop", "reason": "old"},
    ]
    resolutions = round2.compute_convergence([key], {key: history}, {"codex", "claude"})
    assert resolutions[key].status == "converged-keep"

    latest = round2.meta_proposals(
        [
            {"agent": "codex", "turn": 2, "meta_candidate_proposal": {"title": "new"}},
            {"agent": "codex", "turn": 1, "meta_candidate_proposal": {"title": "old"}},
        ]
    )
    assert latest["codex"]["title"] == "new"


def test_converge_meta_deadlocks_when_a_supporting_set_is_empty() -> None:
    meta = {
        "codex": {"proposed": True, "supporting_candidate_indexes": []},
        "claude": {
            "proposed": True,
            "supporting_candidate_indexes": [{"agent": "codex", "candidate_index": 1}],
        },
    }
    assert round2.converge_meta(meta, {"codex", "claude"}) == (None, "deadlocked")


def test_meta_to_candidate_skips_non_dict_supporting_refs() -> None:
    meta = {
        "title": "Pattern",
        "supporting_candidate_indexes": [
            "junk",
            {"agent": "codex", "candidate_index": 1},
        ],
    }
    index = {round2.CandidateKey("codex", 1): {"design_refs": ["docs/a.md"]}}
    candidate = round2.meta_to_candidate(meta, "codex", index)
    assert candidate["design_refs"] == ["docs/a.md"]


def test_collect_no_new_work_justifications_skips_unreadable_findings(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"no_new_work_justification": " done "}), encoding="utf-8")
    out = round2._collect_no_new_work_justifications(
        {"codex": tmp_path / "missing.json", "claude": good}
    )
    assert out == [{"agent": "claude", "justification": "done", "candidate_count": 0}]


def test_synthesize_converged_untitled_merge_is_not_folded(tmp_path: Path) -> None:
    repo = "stranske/Example"
    findings = tmp_path / "codex" / "findings.json"
    _write_round1_findings(
        findings, agent="codex", repo=repo, candidates=[{"title": "A"}, {"title": "B"}]
    )
    resolutions = {
        round2.CandidateKey("codex", i): round2.CandidateResolution(
            key=round2.CandidateKey("codex", i),
            status="converged-merge",
            merge_proposal={"title": ""},
        )
        for i in (1, 2)
    }
    result = round2.synthesize_converged(
        repo=repo,
        output_dir=tmp_path,
        round1_paths={"codex": findings},
        turn_outputs=[],
        turns_completed=1,
        final_resolutions=resolutions,
        meta_proposal=None,
        meta_status="absent",
        deadlocked_reason_max_turns_exhausted=False,
    )
    merged = [c["origin"]["merged_from"] for c in result["converged_candidates"]]
    assert merged == [
        [{"agent": "codex", "round1_index": 1}],
        [{"agent": "codex", "round1_index": 2}],
    ]


def _run_with_turn_results(tmp_path, monkeypatch, *, succeeded, turn_outputs=None):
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
                label,
                1,
                round2.round2_turn_path(output_dir, repo, 1, label),
                succeeded,
                True,
                error="" if succeeded else "fail",
            )
            for label in agents
        },
    )
    if turn_outputs is not None:
        monkeypatch.setattr(round2, "load_turn", lambda path: turn_outputs[path.stem])
        monkeypatch.setattr(round2, "validate_or_die", lambda *_args, **_kwargs: None)
        monkeypatch.setattr(round2, "validate_converged_set", lambda *_a, **_k: ["stop"])
    return round2.run(_run_args(repo, output_dir, tmp_path / "registry.json", dry_run=False))


def test_run_aborts_live_run_after_failed_turn_with_exit_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run_with_turn_results(tmp_path, monkeypatch, succeeded=False) == 2


def test_run_reports_pending_candidates_after_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    turn_outputs = {
        label: {
            "agent": label,
            "turn": 1,
            "marks": (
                [{"source_agent": "codex", "candidate_index": 1, "mark": "disagree-drop"}]
                if label == "claude"
                else []
            ),
        }
        for label in ("codex", "claude")
    }
    _run_with_turn_results(tmp_path, monkeypatch, succeeded=True, turn_outputs=turn_outputs)
    assert "after turn 1, 2 pending, meta_status=absent" in capsys.readouterr().out
