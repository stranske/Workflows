"""The shared agent model table: resolution rules and the in-repo half of the drift check."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from scripts import agent_model_table as amt
from scripts import check_model_tables as cmt

ROOT = Path(__file__).resolve().parents[2]

TABLE_PATH = ROOT / ".github" / "agents" / "model-table.json"


@pytest.fixture()
def table() -> dict:
    return amt.load_table(TABLE_PATH)


def test_repo_agrees_with_its_own_table() -> None:
    problems, compared = cmt.run(ROOT, skip_orchestrator=True)
    assert problems == []
    assert "NOT compared" in compared


def test_drained_check_prints_zero_mismatches(capsys: pytest.CaptureFixture[str]) -> None:
    # The fully-drained output must be reachable: an identical copy prints 0, not silence.
    assert cmt.main(["--orchestrator-table", str(TABLE_PATH)]) == 0
    out = capsys.readouterr().out
    assert "model tables agree: 0 mismatches" in out


def test_copy_drift_is_counted_per_leaf(table: dict, tmp_path: Path, capsys) -> None:
    drifted = copy.deepcopy(table)
    drifted["providers"]["claude"]["models"]["full"] = "claude-opus-4-8"
    drifted["work_kinds"]["routine"]["effort"] = "high"
    path = tmp_path / "copy.json"
    path.write_text(json.dumps(drifted), encoding="utf-8")
    assert cmt.main(["--orchestrator-table", str(path)]) == 1
    out = capsys.readouterr().out
    assert "model tables agree: 2 mismatches" in out
    assert "providers.claude.models.full" in out


def test_unreadable_copy_is_not_zero(tmp_path: Path, capsys) -> None:
    assert cmt.main(["--orchestrator-table", str(tmp_path / "missing.json")]) == 2
    out = capsys.readouterr().out
    assert "CANNOT COMPARE" in out
    assert "0 mismatches" not in out


def test_registry_drift_is_counted(table: dict) -> None:
    registry = {
        "execution_profiles": {
            "codex-routine": {
                "agent": "codex",
                "lifecycle": "active",
                "model": "gpt-6.1-sol",
                "reasoning_effort": "medium",
                "fallback_model": "gpt-5.5",
            },
            "codex-unmapped": {"agent": "codex", "lifecycle": "active"},
        },
        "subscription_analysis": {
            "claude": {"model": table["providers"]["claude"]["models"]["cheap"]}
        },
    }
    problems = cmt.check_registry(table, registry)
    assert any("codex-routine.model" in p for p in problems)
    assert any("codex-routine.fallback_model" in p for p in problems)
    assert any("codex-unmapped" in p for p in problems)
    assert len(problems) == 3


# Codex catalog (~/.codex/models_cache.json, read 2026-12-06): these ids carry upgrade.model
# and retire 2026-12-23T20:00Z (stranske/Workflows#5356).
CATALOG_RETIRING = {"gpt-5.6-terra": "gpt-6.1-terra", "gpt-5.6-sol": "gpt-6.2-sol"}


@pytest.mark.parametrize(
    "kind", ["extract", "routine", "coordinate", "implement", "hard", "hardest"]
)
def test_every_codex_kind_keeps_a_distinct_fallback(table: dict, kind: str) -> None:
    # #5356: a shared fallback equal to the mid-tier model left fast/routine one candidate.
    got = amt.resolve(table, "codex", "hosted", work_kind=kind)
    assert got["fallback_model"], f"codex {kind} resolves no fallback distinct from {got['model']}"
    assert got["fallback_model"] != got["model"]


def test_no_profile_resolves_a_retiring_model(table: dict) -> None:
    resolved = {
        (agent, surface, kind): amt.resolve(table, agent, surface, work_kind=kind)
        for agent, provider in table["providers"].items()
        for surface in provider["surfaces"]
        for kind in table["work_kinds"]
    }
    retiring = [
        (key, field, value)
        for key, got in resolved.items()
        for field in ("model", "fallback_model")
        if (value := got[field]) in CATALOG_RETIRING
    ]
    assert retiring == []


def test_tier_fallback_overrides_the_provider_fallback(table: dict) -> None:
    edited = copy.deepcopy(table)
    edited["providers"]["codex"]["tier_fallbacks"] = {"cheap": "gpt-6.2-astra"}
    got = amt.resolve(edited, "codex", "hosted", work_kind="extract")
    assert got["fallback_model"] == "gpt-6.2-astra"
    edited["providers"]["codex"]["tier_fallbacks"] = {"nonsense": "x"}
    assert any("tier_fallbacks.nonsense" in p for p in cmt.check_table(edited))


def test_registry_fallback_follows_the_resolver_precedence(table: dict) -> None:
    # resolve() puts a hosted surface fallback ahead of the tier fallback, so the registry
    # check must expect the same candidate or the check and the runner disagree.
    surfaced = copy.deepcopy(table)
    surfaced["providers"]["codex"]["surface_fallbacks"] = {"hosted": "gpt-6-luna"}
    want = amt.resolve(surfaced, "codex", "hosted", work_kind="routine")

    def registry(fallback: str) -> dict:
        return {
            "execution_profiles": {
                "codex-routine": {
                    "agent": "codex",
                    "lifecycle": "active",
                    "model": want["model"],
                    "reasoning_effort": want["reasoning_effort"],
                    "fallback_model": fallback,
                }
            },
            "subscription_analysis": {
                "claude": {"model": surfaced["providers"]["claude"]["models"]["cheap"]}
            },
        }

    assert want["fallback_model"] == "gpt-6-luna"
    assert cmt.check_registry(surfaced, registry("gpt-6-luna")) == []
    stale = cmt.check_registry(surfaced, registry("gpt-6.2-sol"))
    assert [p for p in stale if "codex-routine.fallback_model" in p] == stale
    assert len(stale) == 1


def test_mid_tier_falls_back_to_its_own_model_and_others_to_the_provider(table: dict) -> None:
    codex = table["providers"]["codex"]
    # The mid tier's model is the provider fallback, so without tier_fallbacks it would
    # resolve no fallback at all (resolve() blanks a fallback equal to the model).
    assert codex["models"]["mid"] == codex["fallback"]
    routine = amt.resolve(table, "codex", "hosted", execution_profile="codex-routine")
    assert routine["tier"] == "mid"
    assert routine["fallback_model"] == codex["tier_fallbacks"]["mid"]
    assert routine["fallback_model"] not in ("", routine["model"])
    implement = amt.resolve(table, "codex", "hosted", work_kind="implement")
    assert implement["tier"] != "mid"
    assert implement["fallback_model"] == codex["fallback"]


@pytest.mark.parametrize(
    ("kwargs", "kind", "source"),
    [
        ({"work_kind": "hard"}, "hard", "work_kind input"),
        ({"execution_profile": "codex-extract"}, "extract", "execution profile codex-extract"),
        (
            {"execution_profile": "codex-default", "mode": "autofix"},
            "routine",
            "runner mode autofix",
        ),
        ({"mode": "keepalive"}, "implement", "runner mode keepalive"),
        ({}, "implement", "table default"),
    ],
)
def test_work_kind_order(table: dict, kwargs: dict, kind: str, source: str) -> None:
    assert amt.resolve_work_kind(table, **kwargs) == (kind, source)


def test_execution_profile_maps_to_kind_when_present(table: dict) -> None:
    edited = copy.deepcopy(table)
    edited["execution_profile_work_kinds"]["codex-custom-profile"] = "coordinate"
    kind, source = amt.resolve_work_kind(edited, execution_profile="codex-custom-profile")
    assert kind == "coordinate"
    assert "execution profile codex-custom-profile" in source


def test_execution_profile_without_mapped_kind_falls_through_to_mode(table: dict) -> None:
    edited = copy.deepcopy(table)
    edited["execution_profile_work_kinds"]["codex-unmapped"] = ""
    kind, source = amt.resolve_work_kind(edited, execution_profile="codex-unmapped", mode="autofix")
    assert kind == "routine"
    assert "runner mode autofix" in source


def test_resolve_work_kind_rejects_unknown_explicit_kind(table: dict) -> None:
    with pytest.raises(amt.TableError, match="unknown work kind"):
        amt.resolve_work_kind(table, work_kind="not-a-kind")


def test_main_resolve_without_github_output_prints_stdout_only(
    table: dict, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    table_path = tmp_path / "table.json"
    table_path.write_text(json.dumps(table), encoding="utf-8")
    github_output = tmp_path / "outputs.txt"
    assert (
        amt._main(
            [
                "resolve",
                "--agent",
                "codex",
                "--surface",
                "hosted",
                "--table",
                str(table_path),
            ]
        )
        == 0
    )
    assert "work_kind=" in capsys.readouterr().out
    assert not github_output.exists()


def test_hosted_claude_keepalive_is_pinned_with_effort(table: dict) -> None:
    got = amt.resolve(table, "claude", "hosted", mode="keepalive")
    assert got["model"] == table["providers"]["claude"]["models"]["full"]
    assert got["reasoning_effort"] == "high"
    assert got["fallback_model"] == table["providers"]["claude"]["fallback"]


def test_effort_only_where_the_model_takes_it(table: dict) -> None:
    assert amt.resolve(table, "claude", "hosted", work_kind="extract")["reasoning_effort"] == ""
    assert amt.resolve(table, "cursor", "hosted", work_kind="implement")["reasoning_effort"] == ""
    assert amt.resolve(table, "codex", "hosted", work_kind="extract")["reasoning_effort"] == "low"


def test_surface_specific_ids(table: dict) -> None:
    # The mechanism, on a copy: no provider carries a surface override today.
    surfaced = copy.deepcopy(table)
    surfaced["providers"]["gemini"]["surface_models"] = {
        "hosted": {tier: f"hosted-{tier}" for tier in surfaced["tiers"]}
    }
    hosted = amt.resolve(surfaced, "gemini", "hosted", work_kind="implement")["model"]
    local = amt.resolve(surfaced, "gemini", "local", work_kind="implement")["model"]
    assert hosted == "hosted-full"
    assert local == surfaced["providers"]["gemini"]["models"]["full"]


def test_gemini_runs_one_id_set_on_both_surfaces(table: dict) -> None:
    """Hosted gemini runs agy, the local CLI (2026-11-11), so both surfaces take agy's ids."""
    gemini = table["providers"]["gemini"]
    assert "surface_models" not in gemini and "surface_fallbacks" not in gemini
    for kind in table["work_kinds"]:
        hosted = amt.resolve(table, "gemini", "hosted", work_kind=kind)
        local = amt.resolve(table, "gemini", "local", work_kind=kind)
        assert {**hosted, "surface": "local"} == local, kind


def test_local_only_agents_refuse_hosted(table: dict) -> None:
    with pytest.raises(amt.TableError):
        amt.resolve(table, "vibe", "hosted")
    assert "aider" not in table["providers"]  # removed from the fleet 2026-11-11


def test_unknown_kind_refuses(table: dict) -> None:
    with pytest.raises(amt.TableError):
        amt.resolve(table, "codex", "hosted", work_kind="everything")


def test_every_hosted_runner_reads_the_table() -> None:
    for agent, rel in cmt.HOSTED_RUNNERS.items():
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert ".workflows-lib/scripts/agent_model_table.py" in text, rel
        assert f"--agent {agent} --surface hosted" in text, rel
        assert "Pinned model:" in text, rel


def test_load_table_surfaces_read_and_schema_errors(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    with pytest.raises(amt.TableError, match="cannot read"):
        amt.load_table(missing)

    bad_schema = tmp_path / "bad.json"
    bad_schema.write_text(json.dumps({"schema": "wrong"}), encoding="utf-8")
    with pytest.raises(amt.TableError, match="need agent-model-table"):
        amt.load_table(bad_schema)


def test_resolve_unknown_agent_refuses(table: dict) -> None:
    with pytest.raises(amt.TableError, match="not in the model table"):
        amt.resolve(table, "no-such-agent", "hosted")


def test_main_writes_resolution_and_github_output(table: dict, tmp_path: Path, capsys) -> None:
    table_path = tmp_path / "table.json"
    table_path.write_text(json.dumps(table), encoding="utf-8")
    github_output = tmp_path / "outputs.txt"
    exit_code = amt._main(
        [
            "resolve",
            "--agent",
            "codex",
            "--surface",
            "hosted",
            "--work-kind",
            "routine",
            "--table",
            str(table_path),
            "--github-output",
            str(github_output),
        ]
    )
    assert exit_code == 0
    stdout = capsys.readouterr().out
    assert "work_kind=routine" in stdout
    lines = github_output.read_text(encoding="utf-8").splitlines()
    assert stdout.strip().splitlines() == lines

    assert amt._main(["resolve", "--agent", "no-agent", "--table", str(table_path)]) == 2
    assert "model table:" in capsys.readouterr().err


def test_embedded_orchestrator_copy_is_read_from_its_module(tmp_path: Path, capsys) -> None:
    text = TABLE_PATH.read_text(encoding="utf-8")
    module = tmp_path / "model_table.py"
    module.write_text(
        'BEGIN_MARK = \'TABLE_JSON = r"""\'\n'
        "# BEGIN AGENT MODEL TABLE\n"
        f'TABLE_JSON = r"""{text}"""  # END AGENT MODEL TABLE\n',
        encoding="utf-8",
    )
    assert cmt.main(["--orchestrator-table", str(module)]) == 0
    assert "model tables agree: 0 mismatches" in capsys.readouterr().out
    module.write_text("TABLE = {}\n", encoding="utf-8")
    assert cmt.main(["--orchestrator-table", str(module)]) == 2
    assert "CANNOT COMPARE" in capsys.readouterr().out
