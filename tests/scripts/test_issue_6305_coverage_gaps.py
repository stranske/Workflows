"""Coverage gaps for Workflows#6305 ranked targets (scripts surfaces)."""

from __future__ import annotations

import copy
import importlib
import json
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import Mock

import pytest
import scripts.check_checks_reported as reporter
from scripts import langsmith_fleet
from scripts.consumer_sync.check_template_drift import PairResult, render_summary
from scripts.runner_lib import acceptance_gate

ROOT = Path(__file__).resolve().parents[2]

_contract = importlib.import_module("tests.scripts.test_check_checks_reported")
HEAD = _contract.HEAD
BASE = _contract.BASE
fixture_transport = _contract.fixture_transport


def _load_ledger(monkeypatch, tmp_path: Path):
    utils_mod = types.ModuleType("utils")
    paths_mod = types.ModuleType("utils.paths")
    paths_mod.proj_path = lambda: tmp_path
    monkeypatch.setitem(sys.modules, "utils", utils_mod)
    monkeypatch.setitem(sys.modules, "utils.paths", paths_mod)
    sys.modules.pop("scripts.ledger_validate", None)
    return importlib.import_module("scripts.ledger_validate")


def test_evidence_workflow_rejects_non_base64_encoding():
    evidence = reporter.Evidence(lambda _: [{"encoding": "utf-8", "content": "x: 1"}])
    with pytest.raises(reporter.UnknownEvidence, match="unsupported content encoding"):
        evidence.workflow("o/r", "gate.yml", BASE)


def test_resolve_registry_entry_skips_non_object_repo_rows():
    registry = {
        "repos": [
            "not-an-object",
            {"repo": "stranske/Demo", "surface": "ai-api", "aliases": ["chat-api"]},
        ]
    }
    assert langsmith_fleet.resolve_registry_entry(registry, "stranske/Demo", "chat-api") is not None


def test_event_applies_branch_positive_filter_excludes_target():
    applies, reason = reporter.event_applies(
        {"on": {"pull_request": {"types": ["opened"], "branches": ["release/*"]}}},
        "pull_request",
        "opened",
        "main",
        ["src/a.py"],
    )
    assert applies is False
    assert "branches excludes" in reason


def test_event_applies_paths_ignore_excludes_all_changed_paths():
    applies, reason = reporter.event_applies(
        {"on": {"pull_request": {"types": ["opened"], "paths-ignore": ["src/**"]}}},
        "pull_request",
        "opened",
        "main",
        ["src/a.py"],
    )
    assert applies is False
    assert "paths-ignore excludes all" in reason


def test_legacy_python_receipt_strips_gh_timestamp_prefix():
    log = _contract.legacy_log_fixture()
    receipt = reporter.legacy_python_receipt(
        log,
        {
            "repository": {"full_name": "stranske/Workflows"},
            "head_sha": HEAD,
            "id": 1,
            "name": "ci",
        },
    )
    assert receipt["inputs"]["force_full"] is False
    assert receipt["legacy_transcript"] is True


def test_root_topology_equivalent_drops_sha_workflows_ref_without_base_pin():
    head = {
        "jobs": {
            "ci": {
                "uses": "./.github/workflows/reusable-10-ci-python.yml",
                "with": {"workflows_ref": "${{ github.sha }}"},
            }
        }
    }
    base = {"jobs": {"ci": {"uses": "./.github/workflows/reusable-10-ci-python.yml", "with": {}}}}
    assert reporter.root_topology_equivalent(base, head, ".github/workflows/pr-00-gate.yml")


def test_scenario_source_matrix_rejects_nonliteral_matrix_expression():
    producer = {
        "steps": [
            {
                "name": "Select scenarios",
                "run": "\n".join(["python - <<'PY'", "matrix = open('x')", "PY"]),
            }
        ]
    }
    with pytest.raises(reporter.UnknownEvidence, match="scenario matrix source is not constant"):
        reporter.scenario_source_matrix(producer)


def test_scenario_source_matrix_requires_matrix_assignment():
    producer = {
        "steps": [
            {"name": "Select scenarios", "run": "\n".join(["python - <<'PY'", "x = 1", "PY"])}
        ]
    }
    with pytest.raises(reporter.UnknownEvidence, match="scenario matrix source is not constant"):
        reporter.scenario_source_matrix(producer)


def test_collect_rejects_run_whose_head_sha_drifts_mid_inventory():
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

    def transport(endpoint):
        if endpoint.endswith(f"/commits/{HEAD}/check-suites?per_page=100"):
            return [{"total_count": 1, "check_suites": [{"id": 1, "head_sha": HEAD}]}]
        if "/actions/runs?" in endpoint and "head_sha=" in endpoint:
            return [{"total_count": 1, "workflow_runs": [stale]}]
        return fixture_transport()(endpoint)

    with pytest.raises(reporter.UnknownEvidence, match="different head"):
        reporter.collect(reporter.Evidence(transport), "o/r", 1, HEAD, "pull_request", "opened")


def test_collect_keeps_newer_run_for_same_workflow_identity():
    older = {
        "id": 1,
        "workflow_id": 9,
        "event": "pull_request",
        "head_sha": HEAD,
        "run_number": 1,
        "run_attempt": 1,
        "path": ".github/workflows/gate.yml",
        "check_suite_id": 11,
    }
    newer = {**older, "id": 2, "run_number": 2, "run_attempt": 2, "check_suite_id": 12}
    captured: list[str] = []

    def transport(endpoint):
        captured.append(endpoint)
        if endpoint.endswith(f"/commits/{HEAD}/check-suites?per_page=100"):
            return [{"total_count": 0, "check_suites": []}]
        if "/actions/runs?" in endpoint and "head_sha=" in endpoint:
            return [{"total_count": 2, "workflow_runs": [older, newer]}]
        if endpoint.endswith("/actions/runs/2/jobs?filter=latest&per_page=100"):
            return [{"total_count": 0, "jobs": []}]
        return fixture_transport()(endpoint)

    result = reporter.collect(
        reporter.Evidence(transport), "o/r", 1, HEAD, "pull_request", "opened"
    )
    assert result["verdict"] in {"PASS", "UNKNOWN", "FAIL"}
    assert any("actions/runs/2/jobs" in endpoint for endpoint in captured)


def test_collect_merges_ruleset_required_status_checks(monkeypatch):
    base_transport = fixture_transport()

    def transport(endpoint):
        if "/rules/branches/" in endpoint:
            return [
                [
                    {
                        "type": "required_status_checks",
                        "parameters": {
                            "required_status_checks": [{"context": "Gate / custom", "app_id": 1}]
                        },
                    }
                ]
            ]
        return base_transport(endpoint)

    result = reporter.collect(
        reporter.Evidence(transport), "o/r", 1, HEAD, "pull_request", "opened"
    )
    contexts = {row["context"] for row in result["required_checks"]}
    assert "Gate / custom" in contexts


def test_allow_missing_commit_when_shallow_in_github_actions(tmp_path, monkeypatch):
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("LEDGER_VALIDATE_STRICT", raising=False)
    monkeypatch.delenv("LEDGER_VALIDATE_ALLOW_SHALLOW", raising=False)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setattr(ledger_validate, "_is_shallow_repo", lambda: True)
    assert ledger_validate._allow_missing_commit() is True


def test_fetch_commit_adds_authenticated_github_repository_url(tmp_path, monkeypatch):
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    monkeypatch.setattr(ledger_validate, "_commit_exists_locally", lambda _sha: False)
    calls: list[list[str]] = []

    def record(command, **kwargs):
        calls.append(command)
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(ledger_validate.subprocess, "check_call", record)
    assert ledger_validate._fetch_commit("abc1234") is False
    assert any("x-access-token:secret@" in " ".join(call) for call in calls)


def test_with_auth_token_leaves_embedded_credentials_untouched(tmp_path, monkeypatch):
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    url = "https://token:old@github.com/owner/repo.git"
    assert ledger_validate._with_auth_token(url, "new") == url


def test_git_show_files_accepts_text_output(tmp_path, monkeypatch):
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    monkeypatch.setattr(
        ledger_validate.subprocess,
        "check_output",
        lambda *a, **k: "README.md\n\n",
    )
    assert ledger_validate._git_show_files("abc1234") == ["README.md"]


def test_prefetch_returns_when_every_commit_is_local(tmp_path, monkeypatch):
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    ledger = tmp_path / ".agents/issue-1-ledger.yml"
    ledger.parent.mkdir()
    ledger.write_text(
        "version: 1\nissue: 1\nbase: main\nbranch: feat\n"
        "tasks:\n  - id: t1\n    title: T\n    status: todo\n    commit: abc1234\n",
        encoding="utf-8",
    )
    fetch = Mock()
    monkeypatch.setattr(
        ledger_validate, "_bulk_check_commits", lambda shas: dict.fromkeys(shas, True)
    )
    monkeypatch.setattr(ledger_validate, "_fetch_commit", fetch)
    ledger_validate._prefetch_commits([ledger])
    fetch.assert_not_called()


def test_done_task_warn_skips_subject_lookup_when_commit_unreachable(tmp_path, monkeypatch, capsys):
    ledger_validate = _load_ledger(monkeypatch, tmp_path)
    monkeypatch.setattr(ledger_validate, "_allow_missing_commit", lambda: True)
    ledger = tmp_path / ".agents/issue-9-ledger.yml"
    ledger.parent.mkdir()
    ledger.write_text(
        "\n".join(
            [
                "version: 1",
                "issue: 9",
                "base: main",
                "branch: feat",
                "tasks:",
                "  - id: done-task",
                "    title: Done",
                "    status: done",
                "    commit: " + "a" * 40,
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        ledger_validate,
        "_commit_files",
        lambda _sha: [".agents/issue-9-ledger.yml"],
    )
    monkeypatch.setattr(
        ledger_validate,
        "_commit_subject",
        lambda _sha: (_ for _ in ()).throw(ledger_validate.LedgerError("missing")),
    )
    assert ledger_validate.validate_ledger(ledger) == []
    assert "Skipping commit validation" in capsys.readouterr().err


def test_make_gate_venv_falls_back_when_pip_cannot_be_bundled(monkeypatch, tmp_path):
    calls: list[bool] = []

    class Builder:
        def __init__(self, *, with_pip: bool, clear: bool):
            calls.append(with_pip)
            if with_pip:
                raise OSError("ensurepip unavailable")

        def create(self, root):
            root = Path(root)
            (root / "bin").mkdir(parents=True)
            (root / "bin" / "python").write_bytes(b"")

    monkeypatch.setattr(acceptance_gate.venv, "EnvBuilder", Builder)
    python, pip = acceptance_gate.make_gate_venv()
    assert calls == [True, False]
    assert python.name == "python"
    assert "--python" in pip


def test_prepare_uses_npm_install_without_lockfile(tmp_path, monkeypatch):
    monkeypatch.setattr(
        acceptance_gate,
        "make_gate_venv",
        lambda: (Path(sys.executable), f"{sys.executable} -m pip"),
    )
    run_calls: list[acceptance_gate.Command] = []

    def fake_run(commands, cwd):
        run_calls.extend(commands)
        return [acceptance_gate.Result(-1, commands[0].command, 0, "")]

    monkeypatch.setattr(acceptance_gate, "run", fake_run)
    acceptance_gate.prepare([acceptance_gate.Command(0, "npm test")], tmp_path)
    assert any(cmd.command == "npm install" for cmd in run_calls)


def test_main_extract_emits_command_json(monkeypatch, capsys):
    markdown = "## Acceptance Criteria\n- [ ] `pytest tests/test_x.py` passes\n"
    monkeypatch.setattr(sys, "argv", ["acceptance_gate.py", "--extract"])
    monkeypatch.setattr("sys.stdin", types.SimpleNamespace(read=lambda: markdown))
    acceptance_gate.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload[0]["command"] == "pytest tests/test_x.py"


def test_extract_skips_duplicate_checkbox_commands():
    markdown = (
        "## Acceptance Criteria\n"
        "- [ ] `pytest tests/test_dup.py` then `pytest tests/test_dup.py` again\n"
    )
    commands = acceptance_gate.extract_commands(markdown)
    assert commands == [acceptance_gate.Command(0, "pytest tests/test_dup.py")]


def test_resolve_registry_entry_matches_declared_alias():
    registry = {
        "repos": [
            {
                "repo": "stranske/Demo",
                "surface": "planner-runtime",
                "aliases": ["legacy-planner"],
            }
        ]
    }
    direct = langsmith_fleet.resolve_registry_entry(registry, "stranske/Demo", "planner-runtime")
    alias = langsmith_fleet.resolve_registry_entry(registry, "stranske/Demo", "legacy-planner")
    assert direct is alias
    assert langsmith_fleet.resolve_registry_entry(registry, "stranske/Demo", "   ") is None


def test_validate_registry_rejects_aliases_that_repeat_canonical_surface():
    registry = copy.deepcopy(
        langsmith_fleet.load_registry(ROOT / "config/langsmith_fleet_registry.json")
    )
    entry = next(item for item in registry["repos"] if item.get("aliases"))
    entry["aliases"] = [*entry["aliases"], entry["surface"]]
    with pytest.raises(ValueError, match="cannot repeat the canonical surface"):
        langsmith_fleet.validate_registry(registry)


def test_main_summary_markdown_includes_unmatched_surfaces(monkeypatch, tmp_path, capsys):
    records, _ = langsmith_fleet.load_ndjson(ROOT / "tests/fixtures/langsmith_fleet/valid.ndjson")
    trip = next(row for row in records if row["repo"] == "stranske/trip-planner")
    unknown = {**trip, "surface": "planner-gap-6305"}
    records_path = tmp_path / "records.ndjson"
    records_path.write_text(
        "\n".join(json.dumps(row) for row in [*records, unknown]) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "langsmith_fleet.py",
            str(records_path),
            "--registry",
            str(ROOT / "config/langsmith_fleet_registry.json"),
            "--summary",
            "--format",
            "markdown",
            "--show-unmatched-surfaces",
        ],
    )
    langsmith_fleet.main()
    assert "Unmatched fleet artifact surfaces" in capsys.readouterr().out


def test_render_summary_includes_reason_lines_for_drift_and_allowlisted_pairs():
    summary = render_summary(
        [
            PairResult("drift.yml", "template/drift.yml", "drift", "a", "b", "needs sync"),
            PairResult(
                "allowed.yml",
                "template/allowed.yml",
                "allowlisted",
                "a",
                "b",
                "documented-only",
            ),
        ]
    )
    assert "- reason: needs sync" in summary
    assert "- reason: documented-only" in summary
