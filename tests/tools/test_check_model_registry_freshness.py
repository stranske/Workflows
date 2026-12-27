"""Tests for tools/check_model_registry_freshness.py."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest
from tools import check_model_registry_freshness as gate

TODAY = dt.date(2026, 7, 10)


def _registry(**over):
    base = {
        "schema_version": "2.0.0",
        "as_of": "2026-07-10",
        "review_by": "2026-07-24",
        "sources": [
            {
                "source_id": "models-1",
                "checked_at": "2026-07-10",
                "url": "https://example.test/models",
            }
        ],
        "models": [
            {
                "model_id": "model-current",
                "provider": "openai",
                "lifecycle": "current",
                "source_ids": ["models-1"],
                "pricing": {"as_of": "2026-07-10"},
            },
            {
                "model_id": "model-blocked",
                "provider": "openai",
                "lifecycle": "current",
                "blocked": True,
                "source_ids": ["models-1"],
                "pricing": {"as_of": "2026-07-10"},
            },
        ],
        "selections": [
            {
                "profile": "verifier-balanced",
                "provider": "openai",
                "model_id": "model-current",
                "status": "provisional",
                "review_by": "2026-07-24",
                "evidence_ids": ["catalog-1"],
            }
        ],
        "evidence": [
            {
                "evidence_id": "catalog-1",
                "kind": "provider-catalog-review",
                "status": "catalog-only",
                "source_ids": ["models-1"],
            }
        ],
    }
    base.update(over)
    return base


def _slots(model: str | None = None):
    slot = {
        "name": "slot1",
        "provider": "openai",
        "profile": "verifier-balanced",
    }
    if model:
        slot["model"] = model
    return {"slots": [slot]}


def _policy():
    return {"policy_id": "test-policy", "profiles": {"verifier-balanced": {}}}


def _kinds(findings):
    return sorted(finding["kind"] for finding in findings)


def test_fresh_provisional_decision_has_no_findings():
    assert gate.evaluate(_registry(), _slots(), today=TODAY, policy=_policy()) == []


def test_review_overdue_is_reported():
    findings = gate.evaluate(
        _registry(review_by="2026-07-01"), _slots(), today=TODAY, policy=_policy()
    )
    assert "review_overdue" in _kinds(findings)


def test_provisional_selection_must_be_resolved_by_review_date():
    registry = _registry()
    registry["selections"][0]["review_by"] = "2026-07-01"
    findings = gate.evaluate(registry, _slots(), today=TODAY, policy=_policy())
    assert "provisional_overdue" in _kinds(findings)


def test_unknown_and_blocked_selections_are_reported():
    unknown = _registry()
    unknown["selections"][0]["model_id"] = "missing"
    blocked = _registry()
    blocked["selections"][0]["model_id"] = "model-blocked"

    assert "unknown_selection" in _kinds(
        gate.evaluate(unknown, _slots(), today=TODAY, policy=_policy())
    )
    assert "blocked_selection" in _kinds(
        gate.evaluate(blocked, _slots(), today=TODAY, policy=_policy())
    )


def test_approved_selection_requires_passed_workload_benchmark():
    registry = _registry()
    registry["selections"][0]["status"] = "approved"
    findings = gate.evaluate(registry, _slots(), today=TODAY, policy=_policy())
    assert "unproved_approval" in _kinds(findings)

    registry["evidence"].append(
        {
            "evidence_id": "bench-1",
            "schema": "workflows-model-benchmark-evidence/v1",
            "kind": "workload-benchmark",
            "status": "passed",
            "measured_at": "2026-07-10",
            "policy_id": "test-policy",
            "profile": "verifier-balanced",
            "corpus_version": "corpus-v1",
            "prompt_version": "prompt-v1",
            "model_id": "model-current",
            "gate_results": {"all": True},
        }
    )
    registry["selections"][0]["evidence_ids"].append("bench-1")
    findings = gate.evaluate(registry, _slots(), today=TODAY, policy=_policy())
    assert "unproved_approval" not in _kinds(findings)


def test_explicit_old_pin_is_flagged_against_reviewed_selection():
    registry = _registry()
    registry["models"].append(
        {"model_id": "model-old", "provider": "openai", "lifecycle": "compatibility"}
    )
    findings = gate.evaluate(registry, _slots("model-old"), today=TODAY, policy=_policy())
    assert "selection_override" in _kinds(findings)


def test_explicit_pin_without_profile_is_advisory():
    registry = _registry()
    registry["models"].append(
        {"model_id": "model-old", "provider": "openai", "lifecycle": "compatibility"}
    )
    findings = gate.evaluate(
        registry,
        {"slots": [{"name": "slot1", "provider": "openai", "model": "model-old"}]},
        today=TODAY,
        policy=_policy(),
    )
    assert "selection_override" not in _kinds(findings)


def test_unknown_legacy_pin_is_advisory():
    findings = gate.evaluate(
        _registry(),
        {"slots": [{"name": "slot1", "provider": "openai", "model": "absent"}]},
        today=TODAY,
        policy=_policy(),
    )
    assert not {"unknown_pin", "selection_override"} & set(_kinds(findings))


def test_blocked_legacy_pin_is_advisory():
    findings = gate.evaluate(
        _registry(),
        {"slots": [{"name": "slot1", "provider": "openai", "model": "model-blocked"}]},
        today=TODAY,
        policy=_policy(),
    )
    assert not {"blocked_pin", "selection_override"} & set(_kinds(findings))


def test_non_string_selection_evidence_ids_are_rejected():
    registry = _registry()
    registry["evidence"].append(
        {
            "evidence_id": "7",
            "kind": "provider-catalog-review",
            "status": "catalog-only",
            "source_ids": ["models-1"],
        }
    )
    registry["selections"][0]["evidence_ids"] = [7]

    findings = gate.evaluate(registry, _slots(), today=TODAY, policy=_policy())

    assert "missing_evidence" in _kinds(findings)


def test_legacy_pin_requires_default_selection():
    registry = _registry()
    registry["selections"] = []
    findings = gate.evaluate(
        registry,
        {"slots": [{"name": "slot1", "provider": "openai", "model": "absent"}]},
        today=TODAY,
        policy=_policy(),
    )
    assert _kinds(findings) == ["missing_selection"]


def test_consumer_slot_for_a_retired_selection_is_advisory_not_blocking():
    # Consumers keep a create-only config/llm_slots.json; after the GitHub Models
    # selection was retired (2026-10-31) their leftover slot must not fail the gate.
    registry = _registry()
    retired = dict(registry["selections"][0])
    retired.update(provider="github-models", superseded_at="2026-10-31", superseded_by="retired")
    registry.setdefault("selection_history", []).append(retired)
    slots = {
        "slots": [
            {"name": "slot3", "provider": "github-models", "profile": retired["profile"]},
            {"name": "slot4", "provider": "github-models", "model": "openai/gpt-5"},
        ]
    }
    findings = gate.evaluate(registry, slots, today=TODAY, policy=_policy())
    assert _kinds(findings) == ["retired_slot", "retired_slot"]
    blocking, advisory = gate.partition_findings(findings)
    assert blocking == []
    assert len(advisory) == 2


def test_retired_slot_does_not_hide_missing_selection_for_another_profile():
    registry = _registry()
    registry["selection_history"] = [
        {
            "profile": "verifier-balanced",
            "provider": "github-models",
            "superseded_by": "retired",
        }
    ]
    slots = {
        "slots": [
            {"name": "slot3", "provider": "github-models", "profile": "verifier-balanced"},
            {"name": "slot4", "provider": "github-models", "profile": "other-profile"},
        ]
    }

    blocking, advisory = gate.partition_findings(
        gate.evaluate(registry, slots, today=TODAY, policy=_policy())
    )

    assert _kinds(blocking) == ["missing_selection"]
    assert "slot4" in blocking[0]["detail"]
    assert _kinds(advisory) == ["retired_slot"]
    assert "slot3" in advisory[0]["detail"]


@pytest.mark.parametrize("config_dir", ["config", "templates/consumer-repo/config"])
@pytest.mark.parametrize(
    "stale_selection",
    [
        {"profile": "verifier-balanced"},
        {"model": "openai/gpt-5"},
        {"profile": "verifier-balanced", "model": "openai/gpt-5"},
    ],
    ids=["profile", "legacy-pin", "profile-and-pin"],
)
def test_real_registry_accepts_stale_consumer_slots_in_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], config_dir: str, stale_selection: dict
):
    """Registry sync must stay nonblocking when create-only slots keep the retired judge."""
    config_root = Path(__file__).resolve().parents[2] / config_dir
    slots = json.loads((config_root / "llm_slots.json").read_text(encoding="utf-8"))
    slots["slots"].append({"name": "slot3", "provider": "github-models", **stale_selection})
    # Old consumers need not have received the capacity-backup block either.
    slots.pop("capacity_backup")
    slots_path = tmp_path / "llm_slots.json"
    slots_path.write_text(json.dumps(slots), encoding="utf-8")

    result = gate.main(
        [
            "--registry",
            str(config_root / "model_registry.json"),
            "--slots",
            str(slots_path),
            "--policy",
            str(config_root / "model_selection_policy.json"),
            "--today",
            "2026-11-07",
            "--json",
        ]
    )

    assert result == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert report["blocking"] == []
    retired = [finding for finding in report["advisory"] if finding["kind"] == "retired_slot"]
    assert len(retired) == 1
    assert "slot3" in retired[0]["detail"]
    assert "missing_selection" not in _kinds(report["findings"])


def test_current_unblocked_legacy_pin_is_compatible_with_default_selection():
    registry = _registry()
    registry["models"].append(
        {
            "model_id": "model-frontier",
            "provider": "openai",
            "lifecycle": "current",
            "source_ids": ["models-1"],
            "pricing": {"as_of": "2026-07-10"},
        }
    )
    findings = gate.evaluate(
        registry,
        {"slots": [{"name": "slot1", "provider": "openai", "model": "model-frontier"}]},
        today=TODAY,
        policy=_policy(),
    )
    assert "selection_override" not in _kinds(findings)


def test_slot_requires_profile_selection():
    findings = gate.evaluate(
        _registry(),
        {"slots": [{"name": "slot2", "provider": "anthropic", "profile": "missing"}]},
        today=TODAY,
        policy=_policy(),
    )
    assert "missing_selection" in _kinds(findings)


@pytest.mark.parametrize(
    ("kind", "mutate"),
    [
        ("missing_source", lambda value: value.update(sources=[])),
        (
            "missing_pricing_date",
            lambda value: value["models"][0].pop("pricing"),
        ),
        (
            "invalid_selection_status",
            lambda value: value["selections"][0].update(status="reviewed"),
        ),
        (
            "unknown_profile",
            lambda value: value["selections"][0].update(profile="unknown"),
        ),
        (
            "inactive_selection",
            lambda value: value["models"][0].update(lifecycle="compatibility"),
        ),
        (
            "missing_evidence",
            lambda value: value["selections"][0].update(evidence_ids=[]),
        ),
        (
            "duplicate_selection",
            lambda value: value["selections"].append(dict(value["selections"][0])),
        ),
    ],
)
def test_selection_and_fact_gate_branches(kind, mutate):
    registry = _registry()
    mutate(registry)
    assert kind in _kinds(gate.evaluate(registry, _slots(), today=TODAY, policy=_policy()))


@pytest.mark.parametrize(
    ("kind", "slots"),
    [
        ("unknown_pin", _slots("absent")),
        ("blocked_pin", _slots("model-blocked")),
        ("missing_profile", {"slots": [{"name": "slot1", "provider": "openai"}]}),
    ],
)
def test_slot_pin_and_profile_gate_branches(kind, slots):
    assert kind in _kinds(gate.evaluate(_registry(), slots, today=TODAY, policy=_policy()))


def test_real_repo_files_are_fresh():
    root = Path(__file__).resolve().parents[2]
    registry = json.loads((root / "config" / "model_registry.json").read_text())
    slots = json.loads((root / "config" / "llm_slots.json").read_text())
    policy = json.loads((root / "config" / "model_selection_policy.json").read_text())
    assert gate.evaluate(registry, slots, today=TODAY, policy=policy) == []


def test_main_exit_codes(tmp_path: Path):
    registry_path = tmp_path / "registry.json"
    slots_path = tmp_path / "slots.json"
    policy_path = tmp_path / "policy.json"
    registry_path.write_text(json.dumps(_registry()), encoding="utf-8")
    slots_path.write_text(json.dumps(_slots()), encoding="utf-8")
    policy_path.write_text(json.dumps(_policy()), encoding="utf-8")
    common = [
        "--registry",
        str(registry_path),
        "--slots",
        str(slots_path),
        "--policy",
        str(policy_path),
        "--today",
        "2026-07-10",
    ]
    assert gate.main(common) == 0
    # An overdue review is advisory: it must NOT fail the default gate (so it
    # cannot block unrelated fleet-wide work)...
    registry_path.write_text(json.dumps(_registry(review_by="2026-07-01")), encoding="utf-8")
    assert gate.main(common) == 0
    # ...but --strict still fails on it, for callers gating a model-config change.
    assert gate.main([*common, "--strict"]) == 1
    # A structural finding (selection references an absent model) always blocks.
    structural = _registry()
    structural["selections"][0]["model_id"] = "missing"
    registry_path.write_text(json.dumps(structural), encoding="utf-8")
    assert gate.main(common) == 1
    assert gate.main([*common[:-1], "not-a-date"]) == 2


def test_direct_script_execution_uses_shared_default_profile():
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "tools/check_model_registry_freshness.py", "--json"],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_review_date_falls_back_to_as_of():
    findings = []
    result = gate._review_date({"as_of": "2026-07-10"}, max_age_days=14, findings=findings)
    assert result == dt.date(2026, 7, 24)
    assert findings == []


def test_review_date_falls_back_to_last_updated():
    findings = []
    result = gate._review_date({"last_updated": "2026-07-10"}, max_age_days=14, findings=findings)
    assert result == dt.date(2026, 7, 24)
    assert findings == []


def test_review_date_missing_both_review_by_and_as_of():
    findings = []
    result = gate._review_date({}, max_age_days=14, findings=findings)
    assert result is None
    assert len(findings) == 1
    assert findings[0]["kind"] == "review_overdue"
    assert "neither review_by nor as_of" in findings[0]["detail"]


def test_review_date_unparseable_date():
    findings = []
    result = gate._review_date({"review_by": "not-a-date"}, max_age_days=14, findings=findings)
    assert result is None
    assert len(findings) == 1
    assert findings[0]["kind"] == "review_overdue"
    assert "unparseable" in findings[0]["detail"]


def test_models_not_a_list():
    findings = gate.evaluate(
        {"models": "not-a-list", "selections": [], "sources": [], "evidence": []},
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_registry" in kinds


def test_duplicate_model_in_registry():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "model-1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                },
                {
                    "model_id": "model-1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                },
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "duplicate_model" in kinds


def test_current_model_without_source_ids():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "model-1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": [],
                    "pricing": {"as_of": "2026-07-10"},
                },
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "missing_source" in kinds


def test_current_model_with_invalid_source_ids():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "model-1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["invalid-source"],
                    "pricing": {"as_of": "2026-07-10"},
                },
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "missing_source" in kinds


def test_current_model_missing_pricing_date():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "model-1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {},
                },
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "missing_pricing_date" in kinds


def test_model_entry_not_a_dict():
    findings = gate.evaluate(
        {
            "models": ["not-a-dict"],
            "sources": [],
            "selections": [],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_model" in kinds


def test_model_missing_provider_or_model_id():
    findings = gate.evaluate(
        {
            "models": [{"provider": ""}],
            "sources": [],
            "selections": [],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_model" in kinds


def test_selections_not_a_list():
    findings = gate.evaluate(
        {"models": [], "selections": "not-a-list", "sources": [], "evidence": []},
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_registry" in kinds


def test_selection_entry_not_a_dict():
    findings = gate.evaluate(
        {
            "models": [],
            "selections": ["not-a-dict"],
            "sources": [],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_selection" in kinds


def test_selection_missing_profile_provider_or_model_id():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [{"profile": "", "provider": "openai", "model_id": "m1"}],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_selection" in kinds


def test_duplicate_selection():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [
                {
                    "profile": "p1",
                    "provider": "openai",
                    "model_id": "m1",
                    "status": "approved",
                    "evidence_ids": ["e1"],
                },
                {
                    "profile": "p1",
                    "provider": "openai",
                    "model_id": "m1",
                    "status": "approved",
                    "evidence_ids": ["e1"],
                },
            ],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": ["s1"]}],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "duplicate_selection" in kinds


def test_selection_references_unknown_profile():
    policy = {"profiles": {"known-profile": {}}}
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [
                {
                    "profile": "unknown-profile",
                    "provider": "openai",
                    "model_id": "m1",
                    "status": "approved",
                    "evidence_ids": ["e1"],
                }
            ],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": ["s1"]}],
        },
        {"slots": []},
        today=TODAY,
        policy=policy,
    )
    kinds = _kinds(findings)
    assert "unknown_profile" in kinds


def test_selection_references_absent_model():
    findings = gate.evaluate(
        {
            "models": [],
            "sources": [],
            "selections": [
                {
                    "profile": "p1",
                    "provider": "openai",
                    "model_id": "m1",
                    "status": "approved",
                    "evidence_ids": [],
                }
            ],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "unknown_selection" in kinds


def test_selection_uses_blocked_model():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "blocked": True,
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [
                {
                    "profile": "p1",
                    "provider": "openai",
                    "model_id": "m1",
                    "status": "approved",
                    "evidence_ids": ["e1"],
                }
            ],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": ["s1"]}],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "blocked_selection" in kinds


def test_selection_uses_inactive_model():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider": "openai",
                    "lifecycle": "legacy",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [
                {
                    "profile": "p1",
                    "provider": "openai",
                    "model_id": "m1",
                    "status": "approved",
                    "evidence_ids": ["e1"],
                }
            ],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": ["s1"]}],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "inactive_selection" in kinds


def test_selection_invalid_status():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [
                {
                    "profile": "p1",
                    "provider": "openai",
                    "model_id": "m1",
                    "status": "invalid-status",
                    "evidence_ids": ["e1"],
                }
            ],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": ["s1"]}],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_selection_status" in kinds


def test_selection_missing_evidence_ids():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [
                {"profile": "p1", "provider": "openai", "model_id": "m1", "status": "approved"}
            ],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "missing_evidence" in kinds


def test_selection_references_absent_evidence():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [
                {
                    "profile": "p1",
                    "provider": "openai",
                    "model_id": "m1",
                    "status": "approved",
                    "evidence_ids": ["absent-evidence"],
                }
            ],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "missing_evidence" in kinds


def test_evidence_references_absent_sources():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "m1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": ["absent-source"]}],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "missing_source" in kinds


def test_no_sources_in_registry():
    findings = gate.evaluate(
        {
            "models": [],
            "sources": [],
            "selections": [],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "missing_source" in kinds


def test_normalize_provider_anthropic_aliases():
    assert gate._normalize_provider("claude") == "anthropic"
    assert gate._normalize_provider("CLAUDE") == "anthropic"
    assert gate._normalize_provider("anthropic") == "anthropic"


def test_normalize_provider_openai_aliases():
    assert gate._normalize_provider("openai") == "openai"
    assert gate._normalize_provider("azure-openai") == "openai"


def test_normalize_provider_github_aliases():
    assert gate._normalize_provider("github") == "github-models"
    assert gate._normalize_provider("github-models") == "github-models"
    assert gate._normalize_provider("github_models") == "github-models"


def test_normalize_provider_unknown():
    assert gate._normalize_provider("unknown") == "unknown"
    assert gate._normalize_provider("") == ""


_EMPTY_REGISTRY_FINDINGS = [
    {
        "kind": "review_overdue",
        "detail": "registry has neither review_by nor as_of; freshness cannot be proved.",
    },
    {"kind": "missing_source", "detail": "registry has no dated model sources."},
]


def test_evidence_source_ids_not_a_list():
    findings = gate.evaluate(
        {
            "models": [],
            "sources": [],
            "selections": [],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": "not-a-list"}],
        },
        {"slots": []},
        today=TODAY,
    )
    # A string source_ids must be ignored, not iterated character by character into
    # spurious "absent sources: ['n', 'o', ...]" findings. Only the empty-registry
    # findings remain.
    assert findings == _EMPTY_REGISTRY_FINDINGS


def test_evidence_source_ids_list_still_checked_against_sources():
    findings = gate.evaluate(
        {
            "models": [],
            "sources": [],
            "selections": [],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": ["gone"]}],
        },
        {"slots": []},
        today=TODAY,
    )
    assert findings == _EMPTY_REGISTRY_FINDINGS + [
        {"kind": "missing_source", "detail": "evidence e1 references absent sources: ['gone']."}
    ]


def test_policy_profiles_not_a_dict():
    # "dict" is a substring of "not-a-dict": without coercing the malformed profiles
    # to {}, the membership test would silently accept the unknown profile.
    policy = {"profiles": "not-a-dict"}
    findings = gate.evaluate(
        {
            "models": [],
            "sources": [],
            "selections": [{"profile": "dict", "provider": "openai", "model_id": "gpt-x"}],
            "evidence": [],
        },
        {"slots": []},
        today=TODAY,
        policy=policy,
    )
    unknown = [finding for finding in findings if finding["kind"] == "unknown_profile"]
    assert unknown == [
        {"kind": "unknown_profile", "detail": "selection references unknown profile 'dict'."}
    ]
    assert findings[:2] == _EMPTY_REGISTRY_FINDINGS
    assert _kinds(findings) == sorted(
        [
            "review_overdue",
            "missing_source",
            "unknown_profile",
            "unknown_selection",
            "invalid_selection_status",
            "missing_evidence",
            "selection_review_overdue",
        ]
    )


def test_policy_profiles_not_a_dict_without_selections_adds_nothing():
    findings = gate.evaluate(
        {"models": [], "sources": [], "selections": [], "evidence": []},
        {"slots": []},
        today=TODAY,
        policy={"profiles": "not-a-dict"},
    )
    assert findings == _EMPTY_REGISTRY_FINDINGS


def test_slots_not_a_list():
    findings = gate.evaluate(
        {"models": [], "sources": [], "selections": [], "evidence": []},
        {"slots": "not-a-list"},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_slots" in kinds


def test_slot_entry_not_a_dict():
    findings = gate.evaluate(
        {"models": [], "sources": [], "selections": [], "evidence": []},
        {"slots": ["not-a-dict"]},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_slot" in kinds


def test_slot_missing_provider():
    findings = gate.evaluate(
        {"models": [], "sources": [], "selections": [], "evidence": []},
        {"slots": [{"name": "slot1", "provider": ""}]},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "invalid_slot" in kinds


def test_slot_pins_different_model_than_selection():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "model-1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [
                {
                    "profile": "p1",
                    "provider": "openai",
                    "model_id": "model-1",
                    "status": "approved",
                    "evidence_ids": ["e1"],
                }
            ],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": ["s1"]}],
        },
        {"slots": [{"name": "slot1", "provider": "openai", "model": "model-2", "profile": "p1"}]},
        today=TODAY,
    )
    kinds = _kinds(findings)
    assert "selection_override" in kinds


def test_load_json_raises_on_non_object_json(tmp_path):
    path = tmp_path / "test.json"
    path.write_text("[1, 2, 3]")
    with pytest.raises(ValueError, match="must contain a JSON object"):
        gate._load_json(path)


def test_slot_pins_same_model_as_selection():
    findings = gate.evaluate(
        {
            "models": [
                {
                    "model_id": "model-1",
                    "provider": "openai",
                    "lifecycle": "current",
                    "source_ids": ["s1"],
                    "pricing": {"as_of": "2026-07-10"},
                }
            ],
            "sources": [
                {"source_id": "s1", "checked_at": "2026-07-10", "url": "https://example.test"}
            ],
            "selections": [
                {
                    "profile": "p1",
                    "provider": "openai",
                    "model_id": "model-1",
                    "status": "approved",
                    "evidence_ids": ["e1"],
                }
            ],
            "evidence": [{"evidence_id": "e1", "kind": "test", "source_ids": ["s1"]}],
        },
        {"slots": [{"name": "slot1", "provider": "openai", "model": "model-1", "profile": "p1"}]},
        today=TODAY,
    )
    kinds = _kinds(findings)
    # When slot pins the same model as selection, no selection_override finding
    assert "selection_override" not in kinds


def test_direct_run_puts_repository_root_on_sys_path(monkeypatch):
    """Direct execution (tools/ on sys.path, not the root) inserts the repository root."""
    import runpy

    script = Path(gate.__file__).resolve()
    tools_dir = str(script.parent)
    root = str(script.parent.parent)
    monkeypatch.setattr(
        sys,
        "path",
        [tools_dir, *[entry for entry in sys.path if entry not in {root, tools_dir}]],
    )

    namespace = runpy.run_path(str(script), run_name="direct_run_probe")

    assert sys.path[0] == root
    assert sys.path.count(root) == 1
    assert namespace["_REPO_ROOT"] == script.parent.parent
    assert namespace["DEFAULT_SELECTION_PROFILE"] == gate.DEFAULT_SELECTION_PROFILE


def test_import_with_root_already_on_sys_path_does_not_duplicate_it(monkeypatch):
    import runpy

    script = Path(gate.__file__).resolve()
    root = str(script.parent.parent)
    monkeypatch.setattr(sys, "path", [root, *[entry for entry in sys.path if entry != root]])

    runpy.run_path(str(script), run_name="direct_run_probe")

    assert sys.path.count(root) == 1
