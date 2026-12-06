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
    assert (
        "tests/fixtures/model_pins/model-table-2026-11-23.json:providers.codex.fallback "
        "gpt-5.6-terra -> gpt-6.1-terra (newer_version)"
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
    """tools/check_model_pins.py must import only Python standard library modules."""
    source = (REPO_ROOT / "tools" / "check_model_pins.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
    non_stdlib = imports - sys.stdlib_module_names
    assert non_stdlib == set(), f"Non-stdlib imports found: {sorted(non_stdlib)}"


# Tests for criterion: retirement metadata validation

def test_same_family_valid_upgrade_model(tmp_path: Path) -> None:
    """Valid upgrade_model with same family is preserved even if not in catalog."""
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
    # Catalog has only gpt-5.6-terra, not gpt-6.1-terra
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
                "upgrade_model": "gpt-6.1-terra",  # same family, valid
            }
        ],
    )
    out_json = tmp_path / "report.json"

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
        ]
    )
    assert rc == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["stale_count"] == 1
    stale = report["stale"][0]
    assert stale["model_id"] == "gpt-5.6-terra"
    assert stale["reason"] == "retiring"
    assert stale["retires_at"] == "2026-12-23T20:00:00Z"
    # Valid upgrade_model is preserved even though gpt-6.1-terra is not in catalog
    assert stale["successor"] == "gpt-6.1-terra"


def test_conflicting_family_invalid_upgrade_model_falls_back(tmp_path: Path) -> None:
    """Cross-family upgrade_model is invalid; falls back to same-family candidate."""
    table_path = _write_json(
        tmp_path / "model-table.json",
        {
            "schema": "agent-model-table/v1",
            "providers": {
                "codex": {
                    "models": {"mid": "gpt-6.2-sol"},
                    "fallback": "gpt-5.6-terra",
                }
            },
        },
    )
    reg_path = tmp_path / "registry.yml"
    reg_path.write_text("version: 1\nexecution_profiles: {}\n", encoding="utf-8")
    # Catalog has both gpt-5.6-terra and gpt-6.2-sol
    model_reg_path = _minimal_clean_model_registry(
        tmp_path / "model_registry.json",
        openai_ids=["gpt-5.6-terra", "gpt-6.1-terra", "gpt-6.2-sol"],
        anthropic_ids=[],
        selections=[],
        models=[
            {
                "model_id": "gpt-5.6-terra",
                "provider": "openai",
                "retires_at": "2026-12-23T20:00:00Z",
                "upgrade_model": "gpt-6.2-sol",  # different family (sol vs terra), invalid
            }
        ],
    )
    out_json = tmp_path / "report.json"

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
        ]
    )
    assert rc == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["stale_count"] == 1
    stale = report["stale"][0]
    assert stale["model_id"] == "gpt-5.6-terra"
    assert stale["reason"] == "retiring"
    # Falls back to same-family candidate gpt-6.1-terra (terra family)
    assert stale["successor"] == "gpt-6.1-terra"


def test_conflicting_provider_invalid_upgrade_model_falls_back(tmp_path: Path) -> None:
    """Cross-provider upgrade_model is invalid; falls back to same-family candidate."""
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
    model_reg_path = _minimal_clean_model_registry(
        tmp_path / "model_registry.json",
        openai_ids=["gpt-5.6-terra", "gpt-6.1-terra"],
        anthropic_ids=[],
        selections=[],
        models=[
            {
                "model_id": "gpt-5.6-terra",
                "provider": "openai",
                "retires_at": "2026-12-23T20:00:00Z",
                "upgrade_model": "claude-haiku-5-5",  # different provider, invalid
            }
        ],
    )
    out_json = tmp_path / "report.json"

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
        ]
    )
    assert rc == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["stale_count"] == 1
    stale = report["stale"][0]
    assert stale["model_id"] == "gpt-5.6-terra"
    assert stale["reason"] == "retiring"
    # Falls back to same-family candidate
    assert stale["successor"] == "gpt-6.1-terra"


def test_fallback_no_valid_upgrade_model_no_candidate(tmp_path: Path) -> None:
    """When upgrade_model is invalid and no same-family candidate exists, successor is None."""
    table_path = _write_json(
        tmp_path / "model-table.json",
        {
            "schema": "agent-model-table/v1",
            "providers": {
                "codex": {
                    "models": {"mid": "gpt-6.2-astra"},
                    "fallback": "gpt-6.2-astra",
                }
            },
        },
    )
    reg_path = tmp_path / "registry.yml"
    reg_path.write_text("version: 1\nexecution_profiles: {}\n", encoding="utf-8")
    model_reg_path = _write_json(
        tmp_path / "model_registry.json",
        {
            "schema_version": "2.0.0",
            "catalog_baselines": {
                "openai": {
                    "checked_at": "2026-11-23T05:20:00Z",
                    "model_ids": ["gpt-6.2-astra"],
                },
                "anthropic": {
                    "checked_at": "2026-11-23T05:20:00Z",
                    "model_ids": [],
                },
            },
            "models": [
                {
                    "model_id": "gpt-6.2-astra",
                    "provider": "openai",
                    "retires_at": "2026-12-23T20:00:00Z",
                    "upgrade_model": "claude-sonnet-5-5",  # different provider, invalid
                }
            ],
            "selections": [],
        },
    )
    out_json = tmp_path / "report.json"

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
        ]
    )
    assert rc == 0
    report = json.loads(out_json.read_text(encoding="utf-8"))
    # Both table and model registry have gpt-6.2-astra
    assert report["stale_count"] == 2
    stale_items = report["stale"]
    # Find the one from the model registry (selections would be here if any)
    # Both should have no successor
    for stale in stale_items:
        assert stale["model_id"] == "gpt-6.2-astra"
        assert stale["reason"] == "retiring"
        # No valid upgrade_model, no same-family candidate
        assert stale["successor"] is None


def test_json_output_with_stale_pins(tmp_path: Path) -> None:
    """--json flag produces valid JSON stdout with stale pins."""
    table_path = _write_json(
        tmp_path / "model-table.json",
        {
            "schema": "agent-model-table/v1",
            "providers": {
                "codex": {
                    "models": {"mid": "gpt-6.2-sol"},
                    "fallback": "gpt-5.6-terra",
                }
            },
        },
    )
    reg_path = tmp_path / "registry.yml"
    reg_path.write_text("version: 1\nexecution_profiles: {}\n", encoding="utf-8")
    model_reg_path = _minimal_clean_model_registry(tmp_path / "model_registry.json")
    out_json = tmp_path / "report.json"

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "check_model_pins.py"),
            "--table",
            str(table_path),
            "--registry",
            str(reg_path),
            "--model-registry",
            str(model_reg_path),
            "--json",
            "--output",
            str(out_json),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    # stdout should be valid JSON
    stdout_json = json.loads(proc.stdout)
    assert stdout_json["stale_count"] > 0
    assert "summary" in stdout_json
    # output file should also be valid JSON
    file_json = json.loads(out_json.read_text(encoding="utf-8"))
    assert file_json == stdout_json


def test_json_output_with_zero_stale(tmp_path: Path) -> None:
    """--json flag produces valid JSON stdout with zero stale pins."""
    clean_table = _write_json(
        tmp_path / "model-table.json",
        {
            "schema": "agent-model-table/v1",
            "providers": {
                "codex": {
                    "models": {
                        "cheap": "gpt-6-luna",
                        "mid": "gpt-6.2-sol",
                        "full": "gpt-6.2-sol",
                    },
                    "fallback": "gpt-6.2-sol",
                },
            },
        },
    )
    clean_reg = _minimal_clean_registry(tmp_path / "registry.yml")
    clean_model_reg = _minimal_clean_model_registry(tmp_path / "model_registry.json")
    out_json = tmp_path / "report.json"

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools" / "check_model_pins.py"),
            "--table",
            str(clean_table),
            "--registry",
            str(clean_reg),
            "--model-registry",
            str(clean_model_reg),
            "--json",
            "--output",
            str(out_json),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    # stdout should be valid JSON
    stdout_json = json.loads(proc.stdout)
    assert stdout_json["stale_count"] == 0
    assert stdout_json["pins_checked"] > 0
    assert "summary" in stdout_json
    # output file should also be valid JSON
    file_json = json.loads(out_json.read_text(encoding="utf-8"))
    assert file_json == stdout_json
