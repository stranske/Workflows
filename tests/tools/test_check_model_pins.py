"""Tests for tools/check_model_pins.py."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml
from tools import check_model_pins as cmp

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "model_pins"
CATALOG_FIXTURE = FIXTURES_DIR / "catalog-2026-11-23.json"
TABLE_FIXTURE = FIXTURES_DIR / "model-table-2026-11-23.json"


def _load_issue_format_module() -> Any:
    script_path = REPO_ROOT / ".github" / "scripts" / "issue_format.py"
    spec = importlib.util.spec_from_file_location("issue_format", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["issue_format"] = module
    spec.loader.exec_module(module)
    return module


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _minimal_clean_registry(path: Path) -> Path:
    path.write_text(
        "version: 1\n"
        "subscription_analysis:\n"
        "  claude:\n"
        "    model: claude-haiku-5-5\n"
        "execution_profiles:\n"
        "  codex-implement:\n"
        "    agent: codex\n"
        "    model: gpt-6.2-sol\n"
        "    fallback_model: gpt-6.1-terra\n"
        "    lifecycle: active\n"
        "  codex-5.6-terra-high:\n"
        "    agent: codex\n"
        "    model: gpt-5.6-terra\n"
        "    fallback_model: gpt-5.5\n"
        "    lifecycle: trial\n",
        encoding="utf-8",
    )
    return path


def _minimal_clean_model_registry(
    path: Path,
    *,
    models: list[dict[str, Any]] | None = None,
    selections: list[dict[str, Any]] | None = None,
    openai_ids: list[str] | None = None,
    anthropic_ids: list[str] | None = None,
) -> Path:
    return _write_json(
        path,
        {
            "schema_version": "2.0.0",
            "catalog_baselines": {
                "openai": {
                    "checked_at": "2026-11-23T05:20:00Z",
                    "model_ids": (
                        openai_ids
                        if openai_ids is not None
                        else [
                            "gpt-5.6-terra",
                            "gpt-6-luna",
                            "gpt-6.1-terra",
                            "gpt-6.2-sol",
                            "gpt-6.2-sol-healthcare",
                            "gpt-6.2-astra",
                        ]
                    ),
                },
                "anthropic": {
                    "checked_at": "2026-11-23T05:20:00Z",
                    "model_ids": (
                        anthropic_ids
                        if anthropic_ids is not None
                        else [
                            "claude-haiku-4-5-20251001",
                            "claude-haiku-5-5",
                            "claude-sonnet-5-5",
                            "claude-opus-5-5",
                        ]
                    ),
                },
            },
            "models": models if models is not None else [],
            "selections": (
                selections
                if selections is not None
                else [
                    {
                        "profile": "verifier-balanced",
                        "provider": "openai",
                        "model_id": "gpt-6.2-sol",
                    },
                    {
                        "profile": "verifier-balanced",
                        "provider": "anthropic",
                        "model_id": "claude-sonnet-5-5",
                    },
                ]
            ),
        },
    )


def test_a_codex_fallback_newer_version_fixture(tmp_path: Path) -> None:
    """(a) Codex fallback gpt-5.6-terra with gpt-6.1-terra in catalog reports 1 newer_version."""
    reg_path = _minimal_clean_registry(tmp_path / "registry.yml")
    model_reg_path = _minimal_clean_model_registry(tmp_path / "model_registry.json")
    out_json = tmp_path / "report.json"

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "check_model_pins.py"),
            "--catalog-discovery",
            str(CATALOG_FIXTURE),
            "--table",
            str(TABLE_FIXTURE),
            "--registry",
            str(reg_path),
            "--model-registry",
            str(model_reg_path),
            "--output",
            str(out_json),
            # Fixture run: no repository files beyond the three given above.
            "--root",
            str(tmp_path / "no-sources"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["stale_count"] == 1
    assert len(report["stale"]) == 1
    stale = report["stale"][0]
    assert stale["path"] == "providers.codex.fallback"
    assert stale["model_id"] == "gpt-5.6-terra"
    assert stale["reason"] == "newer_version"
    assert stale["successor"] == "gpt-6.1-terra"
    assert f"pinned models: 1 stale of {report['pins_checked']} pins" in proc.stdout

    # Also exercise the exact acceptance-criterion invocation against live default registry files.
    ac_proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "check_model_pins.py"),
            "--catalog-discovery",
            str(CATALOG_FIXTURE),
            "--table",
            str(TABLE_FIXTURE),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ac_proc.returncode == 0, ac_proc.stderr
    # The live registry is not a fixture: since Workflows#5356 it records gpt-5.6-terra's retirement, which the
    # checker reports in preference to newer_version. Either reason names the same stale pin and successor.
    assert (
        "tests/fixtures/model_pins/model-table-2026-11-23.json:providers.codex.fallback "
        "gpt-5.6-terra -> gpt-6.1-terra ("
    ) in ac_proc.stdout


def test_b_registry_row_with_retires_at_reports_retiring(tmp_path: Path) -> None:
    """(b) A config/model_registry.json row with retires_at reports retiring with upgrade_model."""
    table_path = _write_json(
        tmp_path / "model-table.json",
        {
            "schema": "agent-model-table/v1",
            "providers": {
                "codex": {
                    "models": {"mid": "gpt-6.1-terra"},
                    "fallback": "gpt-5.6-terra",
                }
            },
        },
    )
    reg_path = tmp_path / "registry.yml"
    reg_path.write_text("version: 1\nexecution_profiles: {}\n", encoding="utf-8")
    # Deliberately omit gpt-6.1-terra from catalog_baselines so retirement alone triggers it.
    model_reg_path = _minimal_clean_model_registry(
        tmp_path / "model_registry.json",
        openai_ids=["gpt-5.6-terra"],
        anthropic_ids=[],
        selections=[],
        models=[
            {
                "model_id": "gpt-5.6-terra",
                "provider": "openai",
                "retires_at": "2026-12-23T20:00:00Z",
                "upgrade_model": "gpt-6.1-terra",
            }
        ],
    )
    out_json = tmp_path / "retiring.json"

    rc = cmp.main(
        [
            "--table",
            str(table_path),
            "--registry",
            str(reg_path),
            "--model-registry",
            str(model_reg_path),
            "--output",
            str(out_json),
            "--root",
            str(tmp_path / "no-sources"),
        ]
    )
    assert rc == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["stale_count"] == 1
    stale = report["stale"][0]
    assert stale["model_id"] == "gpt-5.6-terra"
    assert stale["reason"] == "retiring"
    assert stale["retires_at"] == "2026-12-23T20:00:00Z"
    assert stale["successor"] == "gpt-6.1-terra"


def test_c_never_proposes_different_family() -> None:
    """(c) Healthcare variants and other families are never proposed as successors."""
    openai_catalog = {
        "gpt-5.6-terra",
        "gpt-6.1-sol",
        "gpt-6.2-sol",
        "gpt-6.2-sol-healthcare",
        "gpt-6.3-sol-healthcare",
        "gpt-6.2-astra",
    }
    assert cmp.find_newer_same_family("openai", "gpt-6.2-sol", openai_catalog) is None
    assert cmp.find_newer_same_family("openai", "gpt-5.6-terra", openai_catalog) is None

    anthropic_catalog = {
        "claude-sonnet-5-5",
        "claude-sonnet-5-5-20261101",
        "claude-opus-6",
        "claude-haiku-5-5",
    }
    assert cmp.find_newer_same_family("anthropic", "claude-sonnet-5-5", anthropic_catalog) is None
    assert (
        cmp.find_newer_same_family("anthropic", "claude-sonnet-5-5-20261101", anthropic_catalog)
        is None
    )


def test_d_claude_dated_haiku_maps_to_newer_version() -> None:
    """(d) claude-haiku-4-5-20251001 maps to claude-haiku-5-5; date suffix is not a version."""
    catalog = {
        "claude-haiku-4-5-20251001",
        "claude-haiku-4-5-20260101",
        "claude-haiku-5-5",
        "claude-haiku-5-5-20261012",
    }
    assert cmp.find_newer_same_family("anthropic", "claude-haiku-4-5-20251001", catalog) == (
        "claude-haiku-5-5"
    )
    assert cmp.find_newer_same_family("anthropic", "claude-haiku-4-5", catalog) == (
        "claude-haiku-5-5"
    )
    # Same version with a later date suffix must not be considered a newer version.
    same_version_catalog = {"claude-haiku-4-5-20251001", "claude-haiku-4-5-20260101"}
    assert (
        cmp.find_newer_same_family("anthropic", "claude-haiku-4-5-20251001", same_version_catalog)
        is None
    )


def test_e_zero_stale_fixture_and_live_repo_files(tmp_path: Path) -> None:
    """(e) Zero-stale fixture prints `0 stale`; live repo files exit 0 with summary line."""
    clean_table = _write_json(
        tmp_path / "model-table.json",
        {
            "schema": "agent-model-table/v1",
            "providers": {
                "codex": {
                    "models": {
                        "cheap": "gpt-6-luna",
                        "mid": "gpt-6.1-terra",
                        "full": "gpt-6.2-sol",
                        "frontier": "gpt-6.2-astra",
                    },
                    "fallback": "gpt-6.1-terra",
                    "tier_fallbacks": {"mid": "gpt-6.2-sol"},
                },
                "claude": {
                    "models": {
                        "cheap": "claude-haiku-5-5",
                        "mid": "claude-sonnet-5-5",
                        "full": "claude-opus-5-5",
                        "frontier": "claude-opus-5-5",
                    },
                    "fallback": "claude-sonnet-5-5",
                    "effort": {"models": ["claude-sonnet-5-5", "claude-opus-5-5"]},
                },
                "gemini": {
                    "models": {"cheap": "gemini-4-hydrogen-low"},
                    "fallback": "gemini-4-hydrogen-high",
                },
            },
        },
    )
    clean_reg = _minimal_clean_registry(tmp_path / "registry.yml")
    clean_model_reg = _minimal_clean_model_registry(tmp_path / "model_registry.json")
    out_json = tmp_path / "zero.json"

    zero_proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "check_model_pins.py"),
            "--table",
            str(clean_table),
            "--registry",
            str(clean_reg),
            "--model-registry",
            str(clean_model_reg),
            "--output",
            str(out_json),
            # Fixture run: no repository files beyond the three given above.
            "--root",
            str(tmp_path / "no-sources"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert zero_proc.returncode == 0, zero_proc.stderr
    zero_report = json.loads(out_json.read_text(encoding="utf-8"))
    assert zero_report["stale_count"] == 0
    assert zero_report["pins_checked"] > 0
    expected_line = f"pinned models: 0 stale of {zero_report['pins_checked']} pins"
    assert expected_line in zero_proc.stdout
    assert "0 stale" in zero_proc.stdout
    # Ensure trial profile was skipped.
    assert not any("codex-5.6-terra-high" in p["path"] for p in zero_report["pins"])

    # Live repository files.
    live_proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "check_model_pins.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert live_proc.returncode == 0, live_proc.stderr
    match = re.search(r"pinned models: (\d+) stale of (\d+) pins", live_proc.stdout)
    assert match is not None, live_proc.stdout
    assert int(match.group(2)) > 0

    # Verify stdlib YAML parser matches PyYAML on the real registry.yml sections in scope.
    raw_registry = (REPO_ROOT / ".github" / "agents" / "registry.yml").read_text(encoding="utf-8")
    stdlib_parsed = cmp.parse_simple_yaml(raw_registry)
    pyyaml_parsed = yaml.safe_load(raw_registry)
    assert stdlib_parsed["subscription_analysis"] == pyyaml_parsed["subscription_analysis"]
    assert stdlib_parsed["execution_profiles"] == pyyaml_parsed["execution_profiles"]


def test_f_generated_issue_body_passes_agent_issue_format_validator(tmp_path: Path) -> None:
    """(f) --issue-body output passes .github/scripts/issue_format.py validate()."""
    issue_format = _load_issue_format_module()

    # Validate synthetic report covering worker pin, retiring pin, profile pin, and selection.
    report = {
        "schema": cmp.SCHEMA,
        "summary": "pinned models: 3 stale of 10 pins",
        "pins_checked": 10,
        "stale_count": 3,
        "catalog_source": "catalog-discovery.json",
        "pins": [],
        "stale": [
            {
                "file": ".github/agents/model-table.json",
                "path": "providers.codex.fallback",
                "location": ".github/agents/model-table.json:providers.codex.fallback",
                "provider": "openai",
                "kind": "worker_pin",
                "model_id": "gpt-5.6-terra",
                "stale": True,
                "reason": "retiring",
                "retires_at": "2026-12-23T20:00:00Z",
                "successor": "gpt-6.1-terra",
            },
            {
                "file": ".github/agents/registry.yml",
                "path": "subscription_analysis.claude.model",
                "location": ".github/agents/registry.yml:subscription_analysis.claude.model",
                "provider": "anthropic",
                "kind": "profile_pin",
                "model_id": "claude-haiku-4-5",
                "stale": True,
                "reason": "newer_version",
                "successor": "claude-haiku-5-5",
            },
            {
                "file": "config/model_registry.json",
                "path": "selections[0].model_id",
                "location": "config/model_registry.json:selections[0].model_id",
                "provider": "openai",
                "kind": "selection",
                "profile": "verifier-balanced",
                "model_id": "gpt-6.1-sol",
                "stale": True,
                "reason": "newer_version",
                "successor": "gpt-6.2-sol",
            },
        ],
    }
    body = cmp.render_issue_body(report)
    validation = issue_format.validate(body, repo_root=REPO_ROOT)
    assert validation.ok, validation.as_markdown()
    assert validation.missing_required == []
    assert validation.problems == []
    assert validation.advisories == []

    # Selection task must direct running the corpus trial, not editing the selection directly.
    assert "corpus trial" in body
    assert "docs/MODEL_SELECTION_POLICY.md" in body
    assert "scripts/check_model_tables.py --skip-orchestrator" in body
    assert "scripts/agent_model_table.py" in body
    assert "tier_fallbacks" not in body
    assert "0 mismatches" in body
    assert "0 stale" in body

    # Also validate end-to-end CLI --issue-body against live repo files.
    body_file = tmp_path / "issue-body.md"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "check_model_pins.py"),
            "--issue-body",
            str(body_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    live_validation = issue_format.validate(
        body_file.read_text(encoding="utf-8"), repo_root=REPO_ROOT
    )
    assert live_validation.ok, live_validation.as_markdown()


def test_tool_uses_stdlib_only() -> None:
    """Without --fleet-root the tool runs on a bare runner: module-level imports are stdlib.

    Fleet mode alone reads .github/sync-manifest.yml, so `yaml` is the one non-stdlib import
    and it sits inside main(), not at module level (Maint 77 installs PyYAML for that step).
    """
    source = (REPO_ROOT / "tools" / "check_model_pins.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    def names(nodes: list[ast.AST]) -> set[str]:
        found: set[str] = set()
        for node in nodes:
            if isinstance(node, ast.Import):
                found.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module.split(".")[0])
        return found

    module_level = names(list(tree.body))
    everywhere = names(list(ast.walk(tree)))
    assert module_level - sys.stdlib_module_names == set()
    assert everywhere - sys.stdlib_module_names == {"yaml"}


def _pin(model_id: str, provider: str, pathway: str, path: str = "x") -> Any:
    return cmp.PinnedModel(
        file="f.json",
        path=path,
        provider=provider,
        model_id=model_id,
        kind="config_pin",
        pathway=pathway,
    )


def _discovery(provider: str, ids: list[str], status: str = "current") -> dict[str, Any]:
    return {"providers": [{"provider": provider, "status": status, "model_ids": ids}]}


def test_api_pin_the_provider_no_longer_lists_is_stale() -> None:
    """An API key cannot call a model its provider stopped listing; a CLI pin is not judged."""
    registry = {"catalog_baselines": {}, "models": []}
    pins = [
        _pin("gemini-4-argon", "google", "api", "api"),
        _pin("gemini-4-argon", "google", "cli", "cli"),
        _pin("gemini-4-carbon", "google", "api", "listed"),
    ]
    report = cmp.evaluate_pins(pins, registry, _discovery("google", ["gemini-4-carbon"]))
    stale = {item["path"]: item for item in report["stale"]}
    assert set(stale) == {"api"}
    assert stale["api"]["reason"] == "missing_from_catalog"
    assert stale["api"]["pathway"] == "api"
    assert report["pins_by_pathway"] == {"cli": 1, "api": 2}
    assert report["api_catalogs_read"] == ["google"]
    assert report["api_catalogs_not_read"] == []
    assert report["summary"] == "pinned models: 1 stale of 3 pins (2 api, 1 cli); 0 unchecked"


def test_unread_api_catalog_is_reported_not_passed() -> None:
    """Unknown is not listed: an api pin whose catalog was not read this run is named as such."""
    registry = {"catalog_baselines": {}, "models": []}
    report = cmp.evaluate_pins([_pin("gemini-4-argon", "google", "api")], registry, None)
    assert report["stale_count"] == 0
    assert report["pins"][0]["catalog"] == "not read this run"
    assert report["api_catalogs_not_read"] == ["google"]
    assert report["summary"].endswith("api catalog not read this run: google")
    # A skipped provider (lapsed key) is not a read either.
    skipped = {"providers": [{"provider": "google", "status": "skipped", "reason": "no key"}]}
    assert cmp.evaluate_pins([_pin("gemini-4-argon", "google", "api")], registry, skipped)[
        "api_catalogs_not_read"
    ] == ["google"]


def test_dated_snapshot_counts_as_listed() -> None:
    catalog = {"claude-haiku-4-5-20251001", "gpt-6.1-terra"}
    assert cmp.is_listed("anthropic", "claude-haiku-4-5", catalog)
    assert cmp.is_listed("openai", "gpt-6.1-terra", catalog)
    assert not cmp.is_listed("anthropic", "claude-haiku-5-5", catalog)
    # A dated pin needs its own snapshot: a different snapshot of the version is not it.
    assert not cmp.is_listed("anthropic", "claude-haiku-4-5-20250101", catalog)
    assert cmp.is_listed("anthropic", "claude-haiku-4-5-20251001", catalog)
    report = cmp.evaluate_pins(
        [_pin("claude-haiku-4-5-20250101", "anthropic", "api")],
        {"catalog_baselines": {}, "models": []},
        _discovery("anthropic", ["claude-haiku-4-5-20251001"]),
    )
    assert [item["reason"] for item in report["stale"]] == ["missing_from_catalog"]


def test_openai_listing_uses_alias_base_not_family_version() -> None:
    """gpt-4o must not match gpt-4; undated gpt-4o matches its snapshot; mini still upgrades."""
    fresh_gpt4_only = _discovery("openai", ["gpt-4"])
    report = cmp.evaluate_pins(
        [_pin("gpt-4o", "openai", "api")],
        {"catalog_baselines": {}, "models": []},
        fresh_gpt4_only,
    )
    assert report["stale_count"] == 1
    assert report["stale"][0]["reason"] == "missing_from_catalog"
    assert not cmp.is_listed("openai", "gpt-4o", {"gpt-4"})

    snapshot_catalog = {"gpt-4o-2024-08-06", "gpt-4o-2024-11-20"}
    assert cmp.is_listed("openai", "gpt-4o", snapshot_catalog)
    assert not cmp.is_listed("openai", "gpt-4o-2024-08-06", {"gpt-4o-2024-11-20"})

    observed = {"gpt-4o-mini", "gpt-4.1-mini", "gpt-5.4-mini", "gpt-5.2", "gpt-5.5"}
    assert cmp.find_newer_same_family("openai", "gpt-4o-mini", observed) == "gpt-5.4-mini"


def test_gemini_api_ids_follow_their_family() -> None:
    catalog = {"gemini-4-argon", "gemini-4.1-argon", "gemini-5-carbon", "gemini-4-argon-preview"}
    assert cmp.find_newer_same_family("google", "gemini-4-argon", catalog) == "gemini-4.1-argon"
    assert cmp.find_newer_same_family("google", "gemini-4-hydrogen", catalog) is None


def test_text_pins_skip_comments_and_marked_lines() -> None:
    text = (
        "# old default was gpt-5.6-terra\n"
        'MODEL = "gpt-6.1-terra"  # was gpt-5.6-terra\n'
        '    "gpt-6-astra": (0, 153, 2),  # model-pin: not-a-pin\n'
        "  default: gpt-6.1-sol,gpt-6-luna,gpt-6.1-sol\n"
        "  agy: gemini-4-argon-medium\n"
    )
    pins = cmp.collect_text_pins(text, "x.py", "cli")
    assert [(p.path, p.model_id, p.provider) for p in pins] == [
        ("L2", "gpt-6.1-terra", "openai"),
        ("L4", "gpt-6.1-sol", "openai"),
        ("L4", "gpt-6-luna", "openai"),
        ("L5", "gemini-4-argon-medium", "gemini-cli"),
    ]
    assert cmp.collect_text_pins("x: gemini-4-argon\n", "x.yml", "api")[0].provider == "google"


def test_corpus_trial_ref_rejects_detached_head(monkeypatch) -> None:
    monkeypatch.delenv("GITHUB_HEAD_REF", raising=False)
    monkeypatch.delenv("GITHUB_REF_NAME", raising=False)

    def fake_run(cmd, **kwargs):  # noqa: ARG001
        if cmd[:3] == ["git", "rev-parse", "--abbrev-ref"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="HEAD\n")
        return subprocess.CompletedProcess(cmd, 1)

    monkeypatch.setattr(cmp.subprocess, "run", fake_run)
    assert cmp._corpus_trial_ref() == "<branch-or-tag>"


def test_corpus_trial_ref_uses_github_ref_name(monkeypatch) -> None:
    monkeypatch.delenv("GITHUB_HEAD_REF", raising=False)
    monkeypatch.setenv("GITHUB_REF_NAME", "orch/issue-6490")
    assert cmp._corpus_trial_ref() == "orch/issue-6490"


def test_corpus_trial_ref_git_unavailable(monkeypatch) -> None:
    monkeypatch.delenv("GITHUB_HEAD_REF", raising=False)
    monkeypatch.delenv("GITHUB_REF_NAME", raising=False)

    def boom(*_a, **_k):
        raise OSError("git missing")

    monkeypatch.setattr(cmp.subprocess, "run", boom)
    assert cmp._corpus_trial_ref() == "<branch-or-tag>"


def test_selection_corpus_operator_hints_empty_without_selection_items() -> None:
    assert cmp.selection_corpus_operator_hints([{"kind": "file", "successor": "x"}]) == []


def test_selection_corpus_operator_hints_include_dispatch_runbook(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_HEAD_REF", "orch/issue-6490")
    stale = [
        {
            "kind": "selection",
            "provider": "anthropic",
            "successor": "claude-sonnet-5-6",
            "location": "config/model_registry.json:selections[1].model_id",
        }
    ]
    lines = cmp.selection_corpus_operator_hints(stale)
    joined = "\n".join(lines)
    assert "verifier_corpus_trial_status.py" in joined
    assert "dispatch_verifier_corpus_trial.py" in joined
    assert "--ref orch/issue-6490" in joined
    assert "anthropic:claude-sonnet-5-6" in joined
    assert "--print-runbook" in joined


def test_screen_list_incumbent_follows_the_selection_not_its_own_task() -> None:
    """A paired-screen list must name the incumbent; only the selection pin reports it stale."""
    screen = "scripts/model_eval/run_model_eval_cli_screen.py"
    registry = {
        "catalog_baselines": {
            "openai": {"model_ids": ["gpt-6.1-sol", "gpt-6.2-sol", "gpt-6.1-terra"]}
        },
        "models": [],
        "selections": [
            {"profile": "verifier-balanced", "provider": "openai", "model_id": "gpt-6.1-sol"},
            {"profile": "other-profile", "provider": "openai", "model_id": "gpt-5.6-terra"},
        ],
    }
    text = 'DEFAULT_MODELS = "gpt-6.1-sol,gpt-6.2-sol,gpt-5.6-terra"\n'
    pins = cmp.collect_selection_pins(registry, "config/model_registry.json")
    pins += cmp.collect_text_pins(text, screen, "cli")
    pins += cmp.collect_text_pins(text, "scripts/other.py", "cli")
    report = cmp.evaluate_pins(pins, registry)
    stale = sorted((item["file"], item["model_id"]) for item in report["stale"])
    assert stale == [
        ("config/model_registry.json", "gpt-5.6-terra"),
        ("config/model_registry.json", "gpt-6.1-sol"),
        (screen, "gpt-5.6-terra"),
        ("scripts/other.py", "gpt-5.6-terra"),
        ("scripts/other.py", "gpt-6.1-sol"),
    ]
    follower = next(
        p for p in report["pins"] if p["file"] == screen and p["model_id"] == "gpt-6.1-sol"
    )
    assert follower["follows_selection"] is True and follower["stale"] is False
    assert report["pins_checked"] == 8


def test_json_config_pins_keep_providers_without_a_catalog() -> None:
    payload = {
        "capacity_backup": {"provider": "muse-api", "model": "muse-spark-1.3"},
        "chain": [{"provider": "gemini-api", "model": "gemini-4-carbon", "why": "gpt-6.1-sol"}],
    }
    pins = cmp.collect_json_config_pins(payload, "slots.json", "api")
    assert [(p.path, p.provider, p.model_id) for p in pins] == [
        ("capacity_backup.model", "muse-api", "muse-spark-1.3"),
        ("chain[0].model", "google", "gemini-4-carbon"),
    ]
    report = cmp.evaluate_pins(pins, {"catalog_baselines": {}, "models": []})
    assert report["pins_checked"] == 1
    assert report["unchecked"][0]["provider"] == "muse-api"


def test_every_file_naming_a_model_is_a_declared_source() -> None:
    """The completeness gate: a new pin cannot sit outside the check.

    On 2026-12-06 the owner asked why the standard process had not moved every model to its
    current version: it read three files, and the API pins lived elsewhere. Declare a new file
    in JSON_PIN_SOURCES or TEXT_PIN_SOURCES (with its pathway), or in NOT_PIN_SOURCES with the
    reason it names a model without selecting one.
    """
    found = cmp.files_naming_models(REPO_ROOT, cmp.PIN_SCAN_ROOTS)
    pin_sources = set(cmp.JSON_PIN_SOURCES) | set(cmp.TEXT_PIN_SOURCES)
    declared = pin_sources | set(cmp.NOT_PIN_SOURCES)
    assert not pin_sources & set(cmp.NOT_PIN_SOURCES)
    assert sorted(found - declared) == []
    # A declaration that names nothing any more is stale: rename or remove it.
    assert sorted(declared - found) == []
    assert set(cmp.JSON_PIN_SOURCES.values()) | set(cmp.TEXT_PIN_SOURCES.values()) <= set(
        cmp.PATHWAYS
    )
    pins, missing = cmp.collect_source_pins(REPO_ROOT)
    assert missing == []
    assert {p.pathway for p in pins} == {"api", "cli"}


# --- OpenAI ids without a named family, and the fleet repositories' own pins ------------------


def test_openai_ids_without_a_named_family_parse_and_move_within_it() -> None:
    """API code pins gpt-4o-mini and gpt-5.2, which the named-family grammar could not read."""
    mini = cmp.parse_model_id("openai", "gpt-4o-mini")
    assert mini is not None and (mini.family, mini.version) == ("mini", (4,))
    flagship = cmp.parse_model_id("openai", "gpt-5.2")
    assert flagship is not None and (flagship.family, flagship.version) == ("", (5, 2))
    dated = cmp.parse_model_id("openai", "gpt-4.1-mini-2025-04-14")
    assert dated is not None and (dated.family, dated.has_date) == ("mini", True)
    named = cmp.parse_model_id("openai", "gpt-6.1-sol-healthcare")
    assert named is not None and named.family == "sol-healthcare"

    catalog = {"gpt-4o-mini", "gpt-4.1-mini", "gpt-5.4-mini", "gpt-5.2", "gpt-5.5", "gpt-6.2-sol"}
    assert cmp.find_newer_same_family("openai", "gpt-4o-mini", catalog) == "gpt-5.4-mini"
    assert cmp.find_newer_same_family("openai", "gpt-5.2", catalog) == "gpt-5.5"
    assert cmp.find_newer_same_family("openai", "gpt-5.5", catalog) is None

    text = 'MODEL = "gpt-4o-mini"\nOTHER = os.environ.get("X", "gpt-5.2")  # was gpt-4\n'
    found = [(pin.path, pin.model_id) for pin in cmp.collect_text_pins(text, "a.py", "api")]
    assert found == [("L1", "gpt-4o-mini"), ("L2", "gpt-5.2")]


_MANIFEST = {
    "version": 1,
    "workflows": [
        {"source": ".github/workflows/ci.yml", "sync_mode": "create_only"},
        {
            "source": ".github/workflows/pr-00-gate.yml",
            "sync_mode": "create_only",
            "overwrite_repos": ["stranske/A"],
        },
        {"source": ".github/workflows/autofix.yml", "skip_repos": [{"repo": "stranske/A"}]},
        {"source": ".github/workflows/lms-only.yml", "include_repos": ["stranske/B"]},
    ],
    "scripts": [
        {"source": "scripts/langchain/a.py"},
        {"source": "tools/llm/", "is_directory": True},
        {"source": "templates/x.py", "target": "x/renamed.py"},
    ],
    "llm_config": [{"source": "config/llm_slots.json", "sync_mode": "create_only"}],
    "removals": [{"target": "scripts/old.py"}],
    "excluded": [{"path": "README.md", "reason": "repo-specific"}],
}


def test_manifest_synced_paths_follow_sync_mode_and_repo_lists() -> None:
    files, prefixes = cmp.manifest_synced_paths(_MANIFEST, "stranske/A")
    # create_only belongs to the consumer after the first sync, unless the repo is overwritten.
    assert "config/llm_slots.json" not in files
    assert ".github/workflows/ci.yml" not in files
    assert ".github/workflows/pr-00-gate.yml" in files
    # skip_repos and include_repos decide whether the repo receives the file at all.
    assert ".github/workflows/autofix.yml" not in files
    assert ".github/workflows/lms-only.yml" not in files
    assert {"scripts/langchain/a.py", "x/renamed.py"} <= files
    assert "scripts/old.py" not in files and "README.md" not in files
    assert prefixes == ("tools/llm/",)

    files_b, _ = cmp.manifest_synced_paths(_MANIFEST, "stranske/B")
    assert ".github/workflows/lms-only.yml" in files_b
    assert ".github/workflows/autofix.yml" in files_b
    assert ".github/workflows/pr-00-gate.yml" not in files_b


def test_real_manifest_leaves_create_only_slots_to_the_consumer() -> None:
    manifest = yaml.safe_load((REPO_ROOT / ".github" / "sync-manifest.yml").read_text())
    files, _ = cmp.manifest_synced_paths(manifest, "stranske/Counter_Risk")
    assert "config/llm_slots.json" not in files
    assert "scripts/langchain/verifier_config.py" in files


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _fleet_fixture(root: Path) -> dict[str, Any]:
    repo = root / "Alpha"
    _write(repo / "app" / "llm.py", 'DEFAULT = "gpt-4o-mini"\nCLAUDE = "claude-sonnet-5-5"\n')
    _write(repo / "app" / "prices.py", 'PRICES = {"gpt-4o-mini": 0.1}\n')
    _write(repo / "app" / "new_feature.py", 'MODEL = "claude-haiku-4-5"\n')
    _write(repo / "scripts" / "langchain" / "a.py", 'M = "gpt-4o-mini"\n')  # synced
    _write(repo / "records" / "run.json", '{"model": "gpt-4o-mini"}\n')
    _write(repo / "tests" / "test_llm.py", 'M = "gpt-4o-mini"\n')
    _write(repo / "web" / "chat.test.ts", 'const m = "gpt-4o-mini";\n')
    return {
        "schema": cmp.FLEET_SCHEMA,
        "repos": {
            "stranske/Alpha": {
                "pin_sources": {"app/llm.py": "api", "app/gone.py": "api"},
                "not_pin_sources": {"app/prices.py": "price table"},
                "not_pin_prefixes": {"records/": "records of past runs"},
            },
            "stranske/Beta": {"pin_sources": {"x.py": "api"}},
        },
    }


_FLEET_REGISTRY: dict[str, Any] = {"catalog_baselines": {}, "models": []}
_FLEET_DISCOVERY: dict[str, Any] = {
    "providers": [
        {"provider": "openai", "status": "current", "model_ids": ["gpt-4o-mini", "gpt-5.4-mini"]},
        {
            "provider": "anthropic",
            "status": "current",
            "model_ids": ["claude-sonnet-5-5", "claude-haiku-4-5", "claude-haiku-5-5"],
        },
    ]
}


def test_fleet_pins_are_checked_and_every_unknown_is_reported(tmp_path: Path) -> None:
    config = _fleet_fixture(tmp_path)
    fleet = cmp.evaluate_fleet(tmp_path, config, _MANIFEST, _FLEET_REGISTRY, _FLEET_DISCOVERY)

    alpha = fleet["repos"]["stranske/Alpha"]
    assert alpha["read"] is True
    assert [(i["location"], i["successor"]) for i in alpha["stale"]] == [
        ("app/llm.py:L1", "gpt-5.4-mini")
    ]
    assert alpha["pins_checked"] == 2
    # A declared source that is gone, an undeclared file naming a model, and a repo that was
    # not cloned are each a declaration gap; synced, test, record and listing files are not.
    assert fleet["declaration_gaps"] == [
        {"repo": "stranske/Alpha", "kind": "missing_source", "path": "app/gone.py"},
        {"repo": "stranske/Alpha", "kind": "unclassified", "path": "app/new_feature.py"},
        {"repo": "stranske/Beta", "kind": "not_read", "path": ""},
    ]
    assert fleet["repos"]["stranske/Beta"]["read"] is False
    assert fleet["repos_not_read"] == ["stranske/Beta"]
    assert fleet["summary"] == ("fleet: 1 stale of 2 pins in 1 of 2 repos read; 3 declaration gaps")


def test_fleet_json_literals_beside_a_structured_pin_are_checked(tmp_path: Path) -> None:
    """One pin with a provider must not hide the other model ids in the same JSON file (#6725)."""
    slots = {
        "slots": [{"provider": "openai", "model": "gpt-5.4-mini", "why": "was gpt-4o-mini"}],
        "default": {"model": "gpt-4o-mini"},
        "fallbacks": ["gpt-5.4-mini", "claude-haiku-4-5"],
        "limits": {"gpt-4o-mini": 5},
        "notes": {"model": "gpt-4o-mini"},  # an object is not prose
        "prices": {"gpt-4o-mini": "model-pin: not-a-pin (listing)"},
        "backup": {"provider": "github-models", "model": "gpt-4o-mini"},
    }
    _write(tmp_path / "Alpha" / "config" / "llm_slots.json", json.dumps(slots))
    config = {
        "schema": cmp.FLEET_SCHEMA,
        "repos": {"stranske/Alpha": {"pin_sources": {"config/llm_slots.json": "api"}}},
    }
    fleet = cmp.evaluate_fleet(tmp_path, config, {}, _FLEET_REGISTRY, _FLEET_DISCOVERY)
    alpha = fleet["repos"]["stranske/Alpha"]
    # Maint 77 closes the repository's issue only at zero stale pins.
    assert alpha["stale_count"] == 4
    assert sorted((item["location"], item["successor"]) for item in alpha["stale"]) == [
        ("config/llm_slots.json:default.model", "gpt-5.4-mini"),
        ("config/llm_slots.json:fallbacks[1]", "claude-haiku-5-5"),
        ("config/llm_slots.json:limits.gpt-4o-mini", "gpt-5.4-mini"),
        ("config/llm_slots.json:notes.model", "gpt-5.4-mini"),
    ]
    # The structured pin is counted once; the one with no catalog here stays unchecked.
    assert alpha["pins_checked"] == 6
    assert [item["provider"] for item in alpha["unchecked"]] == ["github-models"]


def test_fleet_json_that_does_not_parse_is_read_as_text(tmp_path: Path) -> None:
    _write(tmp_path / "bad.json", '{"model": "gpt-4o-mini",\n')
    pins, missing = cmp.collect_fleet_pins(tmp_path, {"bad.json": "api"})
    assert missing == []
    assert [(pin.path, pin.model_id) for pin in pins] == [("L1", "gpt-4o-mini")]


def test_drained_fleet_prints_zero_and_closes_nothing_it_did_not_read(tmp_path: Path) -> None:
    """At zero the summary says 0, and an unread repo is never reported as having 0 stale."""
    repo = tmp_path / "Alpha"
    _write(repo / "app" / "llm.py", 'DEFAULT = "gpt-5.4-mini"\n')
    config = {
        "schema": cmp.FLEET_SCHEMA,
        "repos": {"stranske/Alpha": {"pin_sources": {"app/llm.py": "api"}}},
    }
    fleet = cmp.evaluate_fleet(tmp_path, config, {}, _FLEET_REGISTRY, _FLEET_DISCOVERY)
    assert fleet["summary"] == "fleet: 0 stale of 1 pins in 1 of 1 repos read; 0 declaration gaps"
    assert fleet["declaration_gaps"] == []
    assert fleet["repos"]["stranske/Alpha"]["stale_count"] == 0


def test_fleet_config_is_valid_and_names_every_registered_consumer() -> None:
    config = cmp.load_fleet_config(REPO_ROOT / "config" / "fleet_model_pins.json")
    spec = importlib.util.spec_from_file_location(
        "list_registered_consumer_repos",
        REPO_ROOT / "scripts" / "list_registered_consumer_repos.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    consumers = set(
        module.extract_repos(
            REPO_ROOT / ".github" / "workflows" / "maint-68-sync-consumer-repos.yml"
        )
    )
    covered = set(config["repos"]) | set(config["not_covered_here"])
    assert not set(config["repos"]) & set(config["not_covered_here"])
    assert consumers, "the consumer registry read no repositories"
    assert sorted(consumers - covered) == []


def test_fleet_config_rejects_entries_that_would_hide_a_pin(tmp_path: Path) -> None:
    base = {"schema": cmp.FLEET_SCHEMA}
    bad = [
        {"repos": {"stranske/A": {"pin_sources": {"a.py": "rest"}}}},
        {"repos": {"stranske/A": {"not_pin_sources": {"a.py": " "}}}},
        {
            "repos": {
                "stranske/A": {"pin_sources": {"a.py": "api"}, "not_pin_sources": {"a.py": "x"}}
            }
        },
        {"repos": {}},
    ]
    for index, payload in enumerate(bad):
        path = _write_json(tmp_path / f"bad-{index}.json", {**base, **payload})
        try:
            cmp.load_fleet_config(path)
        except ValueError:
            continue
        raise AssertionError(f"accepted bad fleet config {payload}")


def test_fleet_issue_bodies_pass_the_issue_format_validator(tmp_path: Path) -> None:
    issue_format = _load_issue_format_module()
    config = _fleet_fixture(tmp_path)
    fleet = cmp.evaluate_fleet(tmp_path, config, _MANIFEST, _FLEET_REGISTRY, _FLEET_DISCOVERY)
    body = cmp.render_fleet_issue_body(
        "stranske/Alpha", fleet["repos"]["stranske/Alpha"], config["repos"]["stranske/Alpha"]
    )
    report = issue_format.validate(body)
    assert report.ok, report
    assert body.startswith(cmp.FLEET_ISSUE_MARKER)
    assert "- [ ] Update `app/llm.py:L1` from `gpt-4o-mini` to `gpt-5.4-mini`" in body
    assert "`app/prices.py`" in body  # listing files the agent may need to extend

    workflows_report = {"stale": [], "stale_count": 0, "pins_checked": 0, "fleet": fleet}
    workflows_body = cmp.render_issue_body(workflows_report)
    assert issue_format.validate(workflows_body).ok
    assert "`app/new_feature.py` names a model but is not declared" in workflows_body
    assert "stranske/Beta was not read this run" in workflows_body


def test_cli_fleet_mode_writes_bodies_and_counts_gaps_as_issue_items(tmp_path: Path) -> None:
    config = _fleet_fixture(tmp_path / "fleet")
    config_path = _write_json(tmp_path / "fleet_model_pins.json", config)
    manifest_path = tmp_path / "sync-manifest.yml"
    manifest_path.write_text(yaml.safe_dump(_MANIFEST), encoding="utf-8")
    discovery_path = _write_json(tmp_path / "discovery.json", _FLEET_DISCOVERY)
    out_json = tmp_path / "report.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "check_model_pins.py"),
            "--catalog-discovery",
            str(discovery_path),
            "--table",
            str(TABLE_FIXTURE),
            "--registry",
            str(_minimal_clean_registry(tmp_path / "registry.yml")),
            "--model-registry",
            str(_minimal_clean_model_registry(tmp_path / "model_registry.json")),
            "--root",
            str(tmp_path / "no-sources"),
            "--fleet-root",
            str(tmp_path / "fleet"),
            "--fleet-config",
            str(config_path),
            "--sync-manifest",
            str(manifest_path),
            "--fleet-issue-dir",
            str(tmp_path / "fleet-issues"),
            "--output",
            str(out_json),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["issue_items"] == report["stale_count"] + 3
    assert sorted(p.name for p in (tmp_path / "fleet-issues").iterdir()) == ["stranske__Alpha.md"]
    assert "FLEET STALE stranske/Alpha app/llm.py:L1 gpt-4o-mini -> gpt-5.4-mini" in proc.stdout
    assert "FLEET GAP stranske/Beta not_read" in proc.stdout
    assert "fleet: 1 stale of 2 pins in 1 of 2 repos read; 3 declaration gaps" in proc.stdout
